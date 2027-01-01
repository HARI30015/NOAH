"""Phase 8 — reliability/security regression checks (2026-12-25).

Run: .venv/bin/python test_phase8.py
Local only: throwaway SQLite DBs in /tmp, a dead-host DATABASE_URL for
the production-mode probes, never the live DATABASE_URL, no push, no
Render. Exit 0 only when every check passes.

Covers:
  S1  prod mode (DATABASE_URL set, no NOAH_JWT_SECRET) never uses the
      public dev-default JWT secret; a token forged with it is refused.
  S2  CORS allowlist: production origin + localhost + file:// ("null")
      allowed; any other origin refused.
  S3  password check is constant-time and still right/wrong-correct.
  S4  bodies over 256 KB get 413; over-long model fields get 422.
  S5  /health with a dead database names only the error class — no
      host, user or password text leaks into the public response.
  S6  a token whose "sub" is not a user id gets 401, not 500.
  R1  authed GET history/me endpoints are rate-limited (60/min).
  R2  a hung Gemini call gives up after the timeout instead of
      hanging the request (stubbed provider that sleeps).
"""

import json
import os
import subprocess
import sys
import time
import types
import urllib.error
import urllib.request

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BACKEND_DIR)

TMP = "/tmp"
LOCAL_DB = os.path.join(TMP, "noah-phase8.db")
PORT = 18741
PROD_PORT = 18742
BASE = f"http://127.0.0.1:{PORT}"
PROD_BASE = f"http://127.0.0.1:{PROD_PORT}"
DEV_SECRET = "noah-dev-secret-change-me"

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


# --- R2 + S3: in-process, stubbed Gemini provider, before any server ----
os.environ["NOAH_DB"] = LOCAL_DB
os.environ.pop("DATABASE_URL", None)
os.environ.pop("NOAH_JWT_SECRET", None)
os.environ["GEMINI_API_KEY"] = "stub-key"

_google = types.ModuleType("google")
_google.__path__ = []
_genai = types.ModuleType("google.genai")


class _SlowModels:
    def generate_content(self, model, contents):
        time.sleep(10)
        return types.SimpleNamespace(text="never")


class _SlowClient:
    def __init__(self, api_key=None):
        self.models = _SlowModels()


_genai.Client = _SlowClient
_google.genai = _genai
sys.modules["google"] = _google
sys.modules["google.genai"] = _genai

import main  # noqa: E402  (needs the env + stub above)

_t0 = time.time()
try:
    main.ask_gemini("hi", timeout=2)
    check("R2 gemini timeout", False, "hung call returned instead of timing out")
except RuntimeError as e:
    check("R2 gemini timeout", "did not answer within 2s" in str(e)
          and time.time() - _t0 < 5, f"took {time.time() - _t0:.1f}s: {e}")

_salt, _h = main.hash_password("correct horse")
check("S3 password right", main.check_password("correct horse", _salt, _h))
check("S3 password wrong", not main.check_password("wrong horse", _salt, _h))

# --- Local server: S2, S4, S5 (healthy), S6, R1 -------------------------
for _p in (LOCAL_DB,):
    if os.path.exists(_p):
        os.remove(_p)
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

    status, _, body = http("GET", BASE + "/health")
    check("S5 health ok, no error", status == 200
          and json.loads(body).get("db") == "ok", body[:120])

    status, _, body = http("POST", BASE + "/auth/signup",
                           {"email": "phase8a@test.local", "password": "hunter2-hunter2"})
    tok_a = json.loads(body).get("token") if status == 200 else None
    check("signup works", status == 200 and bool(tok_a), f"{status} {body[:120]}")

    status, _, _ = http("POST", BASE + "/auth/login",
                        {"email": "phase8a@test.local", "password": "nope-nope-nope"})
    check("login wrong password 401", status == 401, str(status))

    # S6: token whose "sub" is not a user id, signed with the dev secret
    # this local server uses — must be 401, never 500.
    import jwt as _jwt
    from datetime import datetime, timedelta, timezone
    _forged = _jwt.encode(
        {"sub": "not-a-number", "email": "x@y.z",
         "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
        DEV_SECRET, algorithm="HS256")
    status, _, _ = http("GET", BASE + "/auth/me",
                        headers={"Authorization": "Bearer " + _forged})
    check("S6 non-numeric sub is 401", status == 401, str(status))

    # S2: CORS preflights.
    def _preflight(origin):
        return http("OPTIONS", BASE + "/chat", headers={
            "Origin": origin,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type",
        })

    status, hdrs, _ = _preflight("https://evil.example.com")
    check("S2 evil origin refused", status == 400
          and "access-control-allow-origin" not in {k.lower() for k in hdrs},
          f"{status} {hdrs.get('Access-Control-Allow-Origin')}")
    for origin in ("https://noahapp.onrender.com", "http://localhost:3000",
                   "http://127.0.0.1:8000", "null"):
        status, hdrs, _ = _preflight(origin)
        _acao = hdrs.get("Access-Control-Allow-Origin") or hdrs.get("access-control-allow-origin")
        check(f"S2 origin allowed: {origin}", status == 200 and _acao == origin,
              f"{status} acao={_acao}")

    # S4: oversized chat body -> 413; over-long password -> 422.
    status, _, _ = http("POST", BASE + "/chat",
                        {"message": "x" * 300_000},
                        headers={"Authorization": "Bearer " + tok_a})
    check("S4 body over 256KB is 413", status == 413, str(status))
    status, _, _ = http("POST", BASE + "/auth/signup",
                        {"email": "phase8b@test.local", "password": "x" * 200})
    check("S4 200-char password is 422", status == 422, str(status))

    # R1: fresh user, 61 quick /auth/me calls -> the 61st is 429.
    status, _, body = http("POST", BASE + "/auth/signup",
                           {"email": "phase8c@test.local", "password": "hunter2-hunter2"})
    tok_c = json.loads(body).get("token") if status == 200 else None
    _last = None
    for _ in range(61):
        _last, _, _ = http("GET", BASE + "/auth/me",
                           headers={"Authorization": "Bearer " + tok_c})
    check("R1 GET /auth/me rate-limited", _last == 429, f"61st status={_last}")

    status, _, _ = http("GET", BASE + "/chat/history",
                        headers={"Authorization": "Bearer " + tok_a})
    check("history still readable", status == 200, str(status))
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()

# --- S1 + S5: production mode in a subprocess (dead-host DATABASE_URL) ---
probe = os.path.join(TMP, "noah-phase8-prod-probe.py")
with open(probe, "w", encoding="utf-8") as f:
    f.write(
        "import os, sys\n"
        "sys.path.insert(0, " + repr(BACKEND_DIR) + ")\n"
        "import jwt\n"
        "from datetime import datetime, timedelta, timezone\n"
        "from fastapi import HTTPException\n"
        "import main\n"
        "assert main.JWT_SECRET != " + repr(DEV_SECRET) + ", 'dev default used in prod mode'\n"
        "forged = jwt.encode({'sub': '1', 'email': 'a@b.c',\n"
        "    'exp': datetime.now(timezone.utc) + timedelta(hours=1)},\n"
        "    " + repr(DEV_SECRET) + ", algorithm='HS256')\n"
        "try:\n"
        "    main.get_current_user('Bearer ' + forged)\n"
        "    raise SystemExit('FAIL: forged dev-default token accepted')\n"
        "except HTTPException as e:\n"
        "    assert e.status_code == 401, f'forged token gave {e.status_code}'\n"
        "tok = main.make_token(1, 'a@b.c')\n"
        "jwt.decode(tok, main.JWT_SECRET, algorithms=['HS256'])\n"
        "print('S1 prod secret probe: PASS')\n"
    )
prod_env = {k: v for k, v in os.environ.items()
            if k not in ("NOAH_DISABLE_RATE_LIMIT", "GEMINI_API_KEY",
                         "NOAH_JWT_SECRET", "NOAH_DB")}
prod_env["DATABASE_URL"] = "postgresql://probe-user:probe-pass-xyz@127.0.0.1:9/noah"
res = subprocess.run([sys.executable, probe], env=prod_env,
                     capture_output=True, text=True, timeout=60)
check("S1 prod mode: random secret, forged token refused",
      res.returncode == 0 and "PASS" in res.stdout,
      (res.stdout + res.stderr)[-300:])

# --- S5 over HTTP: dead database, /health must not leak connection details
prod_server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
     "--port", str(PROD_PORT)],
    cwd=BACKEND_DIR, env=prod_env,
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
try:
    if not wait_up(PROD_BASE, prod_server):
        check("prod-mode server up", False, "uvicorn did not answer /health")
    else:
        status, _, body = http("GET", PROD_BASE + "/health")
        data = json.loads(body) if status == 200 else {}
        check("S5 health says db down, error class only",
              status == 200 and data.get("db") == "down"
              and isinstance(data.get("db_error"), str)
              and len(data["db_error"]) < 40
              and "127.0.0.1" not in body and "probe-pass-xyz" not in body
              and "probe-user" not in body and "postgresql" not in body,
              body[:200])
finally:
    prod_server.terminate()
    try:
        prod_server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        prod_server.kill()

failed = [n for n, ok, _ in CHECKS if not ok]
print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} Phase 8 checks passed")
if failed:
    print("FAILED:", ", ".join(failed))
sys.exit(1 if failed else 0)
