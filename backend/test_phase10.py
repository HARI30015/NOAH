"""Phase 10 — public beta regression checks (2026-12-27).

Run: .venv/bin/python test_phase10.py
Local only: throwaway SQLite DB in /tmp, never the live DATABASE_URL,
no push, no Render. Exit 0 only when every check passes.

Covers the beta work of Phase 10:
  G1  both pages parse as HTML with no mismatched tags.
  G2  every inline <script> parses (node --check; the module script
      in index.html is checked as ESM).
  G3  the landing page serves a real Public beta section the nav
      points at, naming the daily fair-use limits.
  G4  chat.html serves the beta feedback box (kind + text + send).
  G5  feedback needs a login; empty / too-long / bad-kind / secret
      feedback is refused and never stored.
  G6  feedback saves and reads back for its own user only.
  G7  beta daily caps: chats cap at the env-set limit with an honest
      429 naming the limit; a rejected (empty) chat never counts.
  G8  task runs cap the same way; another user is unaffected.
  G9  yesterday's usage does not count against today.

The caps are small here on purpose (3 chats, 2 runs a day) via
NOAH_BETA_CHAT_DAILY_CAP / NOAH_BETA_TASK_RUN_DAILY_CAP; the real
defaults are 100 chats and 50 task runs a day.
"""

import json
import os
import re
import sqlite3
import subprocess
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(os.path.dirname(BACKEND_DIR), "frontend")
TMP = "/tmp"
LOCAL_DB = os.path.join(TMP, "noah-phase10.db")
PORT = 18752
BASE = f"http://127.0.0.1:{PORT}"

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail and not ok else ""))


def http(method, url, body=None, headers=None):
    data = None
    hdrs = dict(headers or {})
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status, dict(resp.headers), resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read().decode("utf-8", "replace")


def wait_up(base, proc, timeout=25):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        try:
            status, _, _ = http("GET", base + "/health")
            if status == 200:
                return True
        except Exception:
            pass
        time.sleep(0.3)
    return False


# --- G1 + G2: static checks on the two pages ------------------------------
class _StrictParser(HTMLParser):
    VOID = {"meta", "link", "img", "br", "hr", "input", "source"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []
        self.errors = []

    def handle_starttag(self, tag, attrs):
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        if tag in self.VOID:
            return
        if not self.stack:
            self.errors.append(f"closing </{tag}> with nothing open")
        elif self.stack[-1] != tag:
            self.errors.append(f"closing </{tag}> but <{self.stack[-1]}> is open")
        else:
            self.stack.pop()


def _scripts(path):
    """(kind, source) for each inline <script> in the file."""
    text = open(path, encoding="utf-8").read()
    out = []
    for m in re.finditer(
        r'<script(?:\s+type="([^"]+)")?[^>]*>(.*?)</script>',
        text, re.S,
    ):
        kind, src = m.group(1) or "classic", m.group(2)
        # An importmap is JSON, not JavaScript — nothing to parse.
        if kind in ("importmap", "application/json"):
            continue
        if src.strip():
            out.append((kind, src))
    return out


for _page in ("chat.html", "index.html"):
    _path = os.path.join(FRONTEND_DIR, _page)
    _text = open(_path, encoding="utf-8").read()
    _p = _StrictParser()
    _p.feed(_text)
    _p.close()
    check(f"G1 {_page} parses, tags balanced",
          not _p.errors and not _p.stack,
          "; ".join(_p.errors) or f"unclosed: {_p.stack}")
    for _kind, _src in _scripts(_path):
        _suffix = ".mjs" if _kind == "module" else ".js"
        _tmp = os.path.join(TMP, f"noah-phase10-check{_suffix}")
        with open(_tmp, "w", encoding="utf-8") as f:
            f.write(_src)
        _r = subprocess.run(["node", "--check", _tmp],
                            capture_output=True, text=True, timeout=30)
        check(f"G2 {_page} inline {_kind} script parses",
              _r.returncode == 0, _r.stderr.strip()[-200:])

# --- Local server: G3–G9 ---------------------------------------------------
if os.path.exists(LOCAL_DB):
    os.remove(LOCAL_DB)
env = {k: v for k, v in os.environ.items()
       if k not in ("NOAH_DISABLE_RATE_LIMIT", "DATABASE_URL",
                    "GEMINI_API_KEY", "NOAH_JWT_SECRET")}
env["NOAH_DB"] = LOCAL_DB
env["NOAH_BETA_CHAT_DAILY_CAP"] = "3"
env["NOAH_BRAIN_OFF"] = "1"  # tests never download/load the brain model
env["NOAH_BETA_TASK_RUN_DAILY_CAP"] = "2"
server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
     "--port", str(PORT)],
    cwd=BACKEND_DIR, env=env,
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
try:
    if not wait_up(BASE, server):
        check("local server up", False, "uvicorn did not answer /health")
        raise SystemExit(1)

    status, _, body = http("GET", BASE + "/")
    check("G3 landing page has a real Public beta section + nav link",
          status == 200
          and 'id="beta"' in body
          and 'href="#beta"' in body
          and "Public beta" in body
          and "100 chats" in body
          and "50 task runs" in body,
          f"{status}, len={len(body)}")

    status, _, body = http("GET", BASE + "/chat.html")
    check("G4 chat page has the beta feedback box",
          status == 200
          and 'id="feedbackBox"' in body
          and 'id="feedbackText"' in body
          and 'id="feedbackKind"' in body
          and "sendFeedback" in body
          and "Beta feedback" in body,
          f"{status}, len={len(body)}")

    def signup(email):
        s, _, b = http("POST", BASE + "/auth/signup",
                       {"email": email, "password": "hunter2-hunter2"})
        tok = json.loads(b).get("token") if s == 200 else None
        return s, tok

    s_a, tok_a = signup("beta-a@test.local")
    check("signup user A works", s_a == 200 and bool(tok_a), f"{s_a}")
    s_b, tok_b = signup("beta-b@test.local")
    check("signup user B works", s_b == 200 and bool(tok_b), f"{s_b}")
    HA = {"Authorization": "Bearer " + (tok_a or "")}
    HB = {"Authorization": "Bearer " + (tok_b or "")}

    # G5: feedback validation — auth, shape, kind, secrets.
    s, _, _ = http("POST", BASE + "/feedback",
                   {"message": "no token here", "kind": "bug"})
    check("G5 feedback without a login is 401", s == 401, f"{s}")
    s, _, _ = http("GET", BASE + "/feedback")
    check("G5 feedback list without a login is 401", s == 401, f"{s}")
    s, _, b = http("POST", BASE + "/feedback",
                   {"message": "   ", "kind": "bug"}, headers=HA)
    check("G5 empty feedback is 400", s == 400, f"{s} {b[:100]}")
    s, _, b = http("POST", BASE + "/feedback",
                   {"message": "x" * 2001, "kind": "bug"}, headers=HA)
    check("G5 too-long feedback is 422", s == 422, f"{s} {b[:100]}")
    s, _, b = http("POST", BASE + "/feedback",
                   {"message": "looks fine", "kind": "shout"}, headers=HA)
    check("G5 bad feedback kind is 400", s == 400, f"{s} {b[:100]}")
    s, _, b = http("POST", BASE + "/feedback",
                   {"message": "my password is hunter2 please fix",
                    "kind": "bug"}, headers=HA)
    check("G5 a secret in feedback is refused 400",
          s == 400 and "password" in b.lower(), f"{s} {b[:100]}")
    s, _, b = http("GET", BASE + "/feedback", headers=HA)
    check("G5 refused feedback was never stored",
          s == 200 and json.loads(b) == [], f"{s} {b[:100]}")

    # G6: save + read back, own user only.
    s, _, b = http("POST", BASE + "/feedback",
                   {"message": "the plan button did nothing", "kind": "bug"},
                   headers=HA)
    fid = json.loads(b).get("id") if s == 200 else None
    check("G6 feedback saves with an id",
          s == 200 and json.loads(b).get("ok") is True and fid,
          f"{s} {b[:100]}")
    s, _, b = http("GET", BASE + "/feedback", headers=HA)
    items = json.loads(b) if s == 200 else []
    check("G6 own feedback reads back with kind + message",
          s == 200 and len(items) == 1
          and items[0]["kind"] == "bug"
          and items[0]["message"] == "the plan button did nothing",
          f"{s} {b[:120]}")
    s, _, b = http("GET", BASE + "/feedback", headers=HB)
    check("G6 another user sees none of it",
          s == 200 and json.loads(b) == [], f"{s} {b[:100]}")

    # G7: chat daily cap (3 here). A rejected empty chat must not count.
    s, _, _ = http("POST", BASE + "/chat", {"message": "   "}, headers=HA)
    check("G7 empty chat is still 400 (rejected, never counted)",
          s == 400, f"{s}")
    ok_chats = 0
    for i in (1, 2, 3):
        s, _, _ = http("POST", BASE + "/chat",
                       {"message": f"hello beta {i}"}, headers=HA)
        ok_chats += (s == 200)
    check("G7 three chats inside the cap all succeed",
          ok_chats == 3, f"{ok_chats}/3")
    s, _, b = http("POST", BASE + "/chat",
                   {"message": "hello beta 4"}, headers=HA)
    check("G7 fourth chat is 429 naming the daily limit",
          s == 429 and "Daily beta limit" in b and "3 chats" in b,
          f"{s} {b[:160]}")

    # G8: task-run daily cap (2 here); another user is unaffected.
    plan = [{"tool": "github_list_repos", "args": {"username": "torvalds"}}]
    ok_runs = 0
    for _ in range(2):
        s, _, _ = http("POST", BASE + "/tasks/run",
                       {"instruction": "list torvalds repos", "plan": plan},
                       headers=HA)
        ok_runs += (s == 200)
    check("G8 two task runs inside the cap succeed",
          ok_runs == 2, f"{ok_runs}/2")
    s, _, b = http("POST", BASE + "/tasks/run",
                   {"instruction": "list torvalds repos", "plan": plan},
                   headers=HA)
    check("G8 third task run is 429 naming the daily limit",
          s == 429 and "Daily beta limit" in b and "2 task runs" in b,
          f"{s} {b[:160]}")
    s, _, _ = http("POST", BASE + "/chat",
                   {"message": "hello from B"}, headers=HB)
    check("G8 user B is unaffected by user A's cap", s == 200, f"{s}")

    # G9: yesterday's usage does not count against today.
    conn = sqlite3.connect(LOCAL_DB)
    conn.execute("UPDATE daily_usage SET day = date('now', '-1 day')")
    conn.commit()
    conn.close()
    s, _, _ = http("POST", BASE + "/chat",
                   {"message": "hello beta again"}, headers=HA)
    check("G9 after backdating, a chat succeeds again", s == 200, f"{s}")
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()

failed = [n for n, ok, _ in CHECKS if not ok]
print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} Phase 10 checks passed")
if failed:
    print("FAILED:", ", ".join(failed))
sys.exit(1 if failed else 0)
