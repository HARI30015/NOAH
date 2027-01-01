"""Phase 9 — frontend regression checks (2026-12-26).

Run: .venv/bin/python test_phase9.py
Local only: throwaway SQLite DB in /tmp, never the live DATABASE_URL,
no push, no Render. Exit 0 only when every check passes.

Covers the frontend work of Phase 9 (chat.html + index.html):
  F1  both pages parse as HTML with no mismatched tags.
  F2  every inline <script> parses (node --check; the module script
      in index.html is checked as ESM).
  F3  the landing page serves the real Capabilities / Method / About
      sections the nav points at (no more dead #anchors).
  F4  chat.html serves the Phase 9 surface: memories panel, per-step
      approval checkboxes (data-step-index), forget-everything.
  F5  memories API the panel uses: save + list, forget one named key,
      forget-all-facts removes every free fact at once (the API
      deletes by key, so the panel must say so), forget-all empties
      everything; a secret is refused 400 and never stored.
  F6  per-step approval contract the plan UI relies on: approved_steps
      approves only the ticked steps, unticked write steps are refused,
      and approved=false + approved_steps=[0] really runs step 0
      (it fails cleanly here only because no GitHub is connected —
      the point is it was attempted, not refused).
  F7  /tasks/history returns the steps + verdicts the log detail
      renders; /chat and /memories answer 401 to a bad token (the
      frontend logs the user out on 401, it must have a 401 to catch).
  F8  verifier verdicts for run_code (in-process, deterministic): a
      sandbox launch failure is "failed — the code never ran", a code
      error is still "done with the error named", a clean run is done
      with its output.

The live-browser pass (real Firefox driving chat.html: sign up, save
a memory in chat, tick one approval step and run) is
test_phase9_browser.py — it needs the Playwright browsers, so it
runs separately from this file.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from html.parser import HTMLParser

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
FRONTEND_DIR = os.path.join(os.path.dirname(BACKEND_DIR), "frontend")
TMP = "/tmp"
LOCAL_DB = os.path.join(TMP, "noah-phase9.db")
PORT = 18751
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


# --- F1 + F2: static checks on the two pages ------------------------------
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
    import re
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
    check(f"F1 {_page} parses, tags balanced",
          not _p.errors and not _p.stack,
          "; ".join(_p.errors) or f"unclosed: {_p.stack}")
    for _kind, _src in _scripts(_path):
        _suffix = ".mjs" if _kind == "module" else ".js"
        _tmp = os.path.join(TMP, f"noah-phase9-check{_suffix}")
        with open(_tmp, "w", encoding="utf-8") as f:
            f.write(_src)
        _r = subprocess.run(["node", "--check", _tmp],
                            capture_output=True, text=True, timeout=30)
        check(f"F2 {_page} inline {_kind} script parses",
              _r.returncode == 0, _r.stderr.strip()[-200:])

# --- Local server: F3–F7 ---------------------------------------------------
if os.path.exists(LOCAL_DB):
    os.remove(LOCAL_DB)
env = {k: v for k, v in os.environ.items()
       if k not in ("NOAH_DISABLE_RATE_LIMIT", "DATABASE_URL",
                    "GEMINI_API_KEY", "NOAH_JWT_SECRET")}
env["NOAH_DB"] = LOCAL_DB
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
    check("F3 landing page has Capabilities/Method/About sections",
          status == 200
          and 'id="capabilities"' in body
          and 'id="method"' in body
          and 'id="about"' in body
          and 'href="#capabilities"' in body
          and 'href="#method"' in body
          and 'href="#about"' in body,
          f"{status}, len={len(body)}")

    status, _, body = http("GET", BASE + "/chat.html")
    check("F4 chat page has memories panel + per-step approval surface",
          status == 200
          and 'id="memBox"' in body
          and 'id="memOut"' in body
          and "data-step-index" in body
          and "Forget everything" in body
          and "approved: false" in body
          and '<textarea id="taskInput"' in body,
          f"{status}, len={len(body)}")

    status, _, body = http("POST", BASE + "/auth/signup",
                           {"email": "phase9@test.local", "password": "hunter2-hunter2"})
    tok = json.loads(body).get("token") if status == 200 else None
    check("signup works", status == 200 and bool(tok), f"{status} {body[:120]}")
    H = {"Authorization": "Bearer " + (tok or "")}

    # F5: memories CRUD the panel uses.
    status, _, body = http("POST", BASE + "/memories",
                           {"key": "name", "value": "Hari"}, headers=H)
    check("F5 save a named memory", status == 200
          and json.loads(body).get("value") == "Hari", f"{status} {body[:120]}")
    for _fact in ("my favourite repo is neon-bay", "i study at vardhaman"):
        status, _, body = http("POST", BASE + "/memories",
                               {"fact": _fact}, headers=H)
        check(f"F5 save fact {(_fact[:20])}", status == 200, f"{status} {body[:120]}")
    status, _, body = http("GET", BASE + "/memories", headers=H)
    _mems = json.loads(body) if status == 200 else []
    check("F5 list shows name + both facts",
          status == 200 and len(_mems) == 3
          and {"name", "fact"} <= {m["key"] for m in _mems}
          and sum(1 for m in _mems if m["key"] == "fact") == 2,
          f"{status} {body[:200]}")
    status, _, body = http("POST", BASE + "/memories",
                           {"key": "name", "value": "ghp_abcdefghij1234567890"},
                           headers=H)
    check("F5 secret value refused 400, never stored",
          status == 400, f"{status} {body[:120]}")
    status, _, body = http("DELETE", BASE + "/memories/name", headers=H)
    check("F5 forget the named key", status == 200
          and json.loads(body).get("deleted") is True, f"{status} {body[:120]}")
    status, _, body = http("GET", BASE + "/memories", headers=H)
    _mems = json.loads(body) if status == 200 else []
    check("F5 named key gone, facts still there",
          all(m["key"] == "fact" for m in _mems) and len(_mems) == 2,
          f"{status} {body[:200]}")
    status, _, body = http("DELETE", BASE + "/memories/fact", headers=H)
    check("F5 forget-all-facts deletes every fact at once",
          status == 200 and json.loads(body).get("deleted") is True,
          f"{status} {body[:120]}")
    status, _, body = http("GET", BASE + "/memories", headers=H)
    check("F5 memories empty after fact delete",
          status == 200 and json.loads(body) == [], f"{status} {body[:120]}")

    # F6: per-step approval contract. /tasks/plan honestly returns an
    # empty plan for a write when GitHub is unconnected (covered by
    # eval/bench); the run gate is what the checkboxes rely on, so the
    # plan here is the step /tasks/plan returns once connected — the
    # server re-derives permission + needs_approval from the tool
    # itself, so a hand-sent step is a fair probe of the gate.
    status, _, body = http("POST", BASE + "/tasks/plan",
                           {"instruction": "create an issue in NOAH titled test"},
                           headers=H)
    _plan = json.loads(body).get("steps", []) if status == 200 else []
    check("F6 plan is empty + honest note when GitHub unconnected",
          status == 200 and _plan == []
          and "not connected" in json.loads(body).get("note", "").lower(),
          f"{status} {body[:200]}")
    _plan = [{"tool": "github_create_issue",
              "args": {"owner": "HARI30015", "repo": "NOAH", "title": "test"},
              "description": "Create issue 'test' in HARI30015/NOAH",
              "permission": "WRITE", "needs_approval": True}]
    status, _, body = http("POST", BASE + "/tasks/run",
                           {"instruction": "create an issue in NOAH titled test",
                            "plan": _plan, "approved_steps": [], "approved": False},
                           headers=H)
    _steps = json.loads(body).get("steps", []) if status == 200 else []
    check("F6 unticked write step is refused, not run",
          status == 200 and len(_steps) == 1
          and _steps[0].get("verdict") == "refused"
          and _steps[0].get("ran") is False,
          f"{status} {body[:200]}")
    status, _, body = http("POST", BASE + "/tasks/run",
                           {"instruction": "create an issue in NOAH titled test",
                            "plan": _plan, "approved_steps": [0], "approved": False},
                           headers=H)
    _steps = json.loads(body).get("steps", []) if status == 200 else []
    check("F6 ticked step is attempted (fails cleanly: no GitHub connected)",
          status == 200 and len(_steps) == 1
          and _steps[0].get("ran") is True
          and _steps[0].get("verdict") in ("failed", "unclear")
          and "connect github first" in (_steps[0].get("reason") or "").lower(),
          f"{status} {body[:300]}")

    # F7: history shape + 401s the frontend must catch.
    status, _, body = http("GET", BASE + "/tasks/history", headers=H)
    _hist = json.loads(body) if status == 200 else []
    check("F7 history returns steps + verdicts for the log detail",
          status == 200 and len(_hist) >= 2
          and all("steps" in h and "verdicts" in h for h in _hist),
          f"{status} {body[:200]}")
    status, _, _ = http("GET", BASE + "/memories",
                        headers={"Authorization": "Bearer bad-token"})
    check("F7 bad token on /memories is 401", status == 401, str(status))
    status, _, _ = http("POST", BASE + "/chat", {"message": "hi"},
                        headers={"Authorization": "Bearer bad-token"})
    check("F7 bad token on /chat is 401", status == 401, str(status))
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()

# --- F8: verifier verdicts for run_code, in-process (deterministic) -------
os.environ["NOAH_DB"] = os.path.join(TMP, "noah-phase9-unit.db")
os.environ.pop("DATABASE_URL", None)
os.environ.pop("GEMINI_API_KEY", None)
sys.path.insert(0, BACKEND_DIR)
import main as _main  # noqa: E402  (needs the env above)

_step = _main.TaskStep(tool="run_code",
                       args={"language": "python", "code": "print(5)"})
_v, _r = _main._verify_step(_step, True, {
    "exit_code": 1, "timed_out": False, "stdout": "",
    "stderr": "bwrap: Creating new namespace failed: Resource temporarily unavailable",
    "sandbox_error": "bwrap: Creating new namespace failed: Resource temporarily unavailable",
}, None)
check("F8 sandbox launch failure is failed, code never ran",
      _v == "failed" and "never ran" in _r, f"{_v}: {_r}")
_v, _r = _main._verify_step(_step, True, {
    "exit_code": 1, "timed_out": False, "stdout": "",
    "stderr": "Traceback (most recent call last):\nNameError: name 'x' is not defined\n",
}, None)
check("F8 a code error is still done-with-error-named (unchanged)",
      _v == "done" and "exited with an error" in _r, f"{_v}: {_r}")
_v, _r = _main._verify_step(_step, True, {
    "exit_code": 0, "timed_out": False, "stdout": "5\n", "stderr": "",
}, None)
check("F8 a clean run is done with its output",
      _v == "done" and "Output: 5" in _r, f"{_v}: {_r}")

failed = [n for n, ok, _ in CHECKS if not ok]
print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} Phase 9 checks passed")
if failed:
    print("FAILED:", ", ".join(failed))
sys.exit(1 if failed else 0)
