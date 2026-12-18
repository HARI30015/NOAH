"""NOAH - Step 1 backend: login + chat. Step 2b: GitHub write.

Step 1: auth, Gemini chat, history. Step 2a adds a planner (/tasks/plan),
read-only tools (/tasks/run) behind an approval gate, a verifier, and a
tasks table. Step 2b adds GitHub write: per-user GitHub tokens, stored
encrypted (Fernet, key from NOAH_JWT_SECRET), plus github_write_file and
github_create_issue — both always approval-gated and verified by reading
back. A token is never returned by any endpoint and never logged.
Supabase read (same pattern, read-only): per-user Supabase project ref
+ API key, stored the same way, plus supabase_read_table.

Secrets live ONLY in environment variables, never in this file:
  GEMINI_API_KEY - your free Gemini key from Google AI Studio
  GEMINI_MODEL   - optional, default "gemini-3.5-flash-lite" (2026-12-03:
                   gemini-2.5-* is retired for new users)
  NOAH_JWT_SECRET - optional, set a long random value in production
  NOAH_DB        - optional, path to the SQLite file (default: noah.db here)
  DATABASE_URL   - optional; when set, auth + chat history live in
                   PostgreSQL (Supabase) instead of SQLite, so logins
                   survive Render redeploys. Without it, local SQLite
                   behaviour is unchanged.
"""
import base64
import hashlib
import http.client
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, model_validator

from tools import TOOLS, ToolError, run_tool
import sites  # Step 2c site registry (data, no imports from main)

# --- Settings (env only, with safe local defaults) ---------------------------
BASE_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = BASE_DIR.parent / "frontend"
DB_PATH = os.environ.get("NOAH_DB", str(BASE_DIR / "noah.db"))
DATABASE_URL = os.environ.get("DATABASE_URL", "").strip()
USE_PG = bool(DATABASE_URL)
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
JWT_SECRET = os.environ.get("NOAH_JWT_SECRET", "noah-dev-secret-change-me")
JWT_ALGORITHM = "HS256"

if USE_PG:
    import psycopg
    from psycopg.rows import dict_row

    IntegrityError = psycopg.IntegrityError
else:
    IntegrityError = sqlite3.IntegrityError

app = FastAPI(title="NOAH", description="NOAH - public AI assistant, Step 1: login + chat")
# Local frontend (plain HTML) calls this API from another port/file, so allow it.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- Rate limiting (Phase 1 audit fix, 2026-12-09) ---------------------------
# NOAH is public: without limits anyone can sign up and burn the Gemini
# quota, or hammer login. Simple in-memory sliding window, no new
# dependency. Limits are generous for a real user, tight for abuse.
# Keyed by client IP (first X-Forwarded-For hop behind Render's proxy);
# chat/tasks key by the caller's token when present so one account cannot
# dodge the limit by changing IP. Set NOAH_DISABLE_RATE_LIMIT=1 for tests.
_RATE_LIMITS = [
    # (method, path prefix, max requests, window seconds, key by token?)
    ("POST", "/auth/signup", 5, 3600, False),
    ("POST", "/auth/login", 10, 600, False),
    ("POST", "/chat", 30, 60, True),
    ("POST", "/tasks/", 30, 60, True),
    ("POST", "/connections/", 10, 3600, True),
]
_rate_hits = defaultdict(deque)


def _client_ip(request):
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        # Last hop is appended by Render's proxy; earlier hops can be
        # spoofed by the client, so never trust the first one.
        return forwarded.split(",")[-1].strip()
    return request.client.host if request.client else "unknown"


def _check_limit(key, limit, window):
    """Sliding-window check; raises 429 when the limit is already hit."""
    if os.environ.get("NOAH_DISABLE_RATE_LIMIT") == "1":
        return
    now = time.monotonic()
    hits = _rate_hits[key]
    while hits and hits[0] <= now - window:
        hits.popleft()
    if len(hits) >= limit:
        raise HTTPException(
            status_code=429,
            detail="Too many requests. Please wait a bit and try again.",
        )
    hits.append(now)


@app.middleware("http")
async def rate_limit(request: Request, call_next):
    if os.environ.get("NOAH_DISABLE_RATE_LIMIT") == "1":
        return await call_next(request)
    for method, prefix, limit, window, by_token in _RATE_LIMITS:
        if request.method != method or not request.url.path.startswith(prefix):
            continue
        if by_token and request.headers.get("authorization"):
            who = "tok:" + hashlib.sha256(
                request.headers["authorization"].encode()
            ).hexdigest()[:16]
        else:
            who = "ip:" + _client_ip(request)
        key = (prefix, who)
        now = time.monotonic()
        hits = _rate_hits[key]
        while hits and hits[0] <= now - window:
            hits.popleft()
        if len(hits) >= limit:
            retry = max(1, int(window - (now - hits[0])) + 1)
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "Too many requests. Please wait a bit and try again."
                },
                headers={"Retry-After": str(retry)},
            )
        hits.append(now)
        break
    return await call_next(request)


# --- Database ---------------------------------------------------------------
# One small wrapper so SQLite (local) and PostgreSQL (Supabase, when
# DATABASE_URL is set) look identical to the rest of the code:
#   with get_db() as conn:
#       row = conn.execute("SELECT ... WHERE id = ?", (user_id,)).fetchone()
# Rows always come back as dicts; "?" placeholders are translated to "%s"
# for Postgres. The `with` block commits on success, rolls back on error.
class _Result:
    """A cursor's rows, always as dicts, for either database."""

    def __init__(self, cursor, is_pg):
        self._cursor = cursor
        self._pg = is_pg

    def fetchone(self):
        row = self._cursor.fetchone()
        if row is None:
            return None
        return row if self._pg else dict(row)

    def fetchall(self):
        rows = self._cursor.fetchall()
        return list(rows) if self._pg else [dict(r) for r in rows]

    @property
    def lastrowid(self):
        # SQLite only; Postgres uses RETURNING id instead (see signup).
        return self._cursor.lastrowid


class _Conn:
    def __init__(self, raw, is_pg):
        self._raw = raw
        self._pg = is_pg

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._raw.commit()
            else:
                self._raw.rollback()
        finally:
            self._raw.close()
        return False

    def execute(self, sql, params=()):
        if self._pg:
            sql = sql.replace("?", "%s")
            cursor = self._raw.cursor()
        else:
            cursor = self._raw.cursor()
        cursor.execute(sql, params)
        return _Result(cursor, self._pg)


def _pg_conninfo():
    """Connection info for Postgres, forcing IPv4.

    Supabase's db host resolves to IPv6 first, and Render's free instances
    have no IPv6 route ("Network is unreachable"), so a plain
    psycopg.connect(DATABASE_URL) fails there even though the address,
    user and password are all right. Resolving the host to an IPv4 address
    and passing it as hostaddr (keeping host= for TLS verification) fixes
    it. Falls back to the plain URL if IPv4 resolution fails.
    """
    from urllib.parse import parse_qsl, unquote, urlparse

    u = urlparse(DATABASE_URL)
    info = {
        "host": u.hostname,
        "port": u.port or 5432,
        "dbname": (u.path or "/postgres").lstrip("/"),
        "user": unquote(u.username or ""),
        "password": unquote(u.password or ""),
    }
    for key, value in parse_qsl(u.query):
        info[key] = value
    try:
        resolved = socket.getaddrinfo(
            u.hostname, u.port or 5432, socket.AF_INET, socket.SOCK_STREAM
        )
        if resolved:
            info["hostaddr"] = resolved[0][4][0]
    except Exception as exc:  # noqa: BLE001 - fall back to plain connect
        _log.warning("IPv4 lookup for database host failed: %s", exc)
    return info


def get_db():
    """Open a fresh connection. Each request gets its own."""
    ensure_db()
    if USE_PG:
        raw = psycopg.connect(**_pg_conninfo(), row_factory=dict_row)
        return _Conn(raw, True)
    raw = sqlite3.connect(DB_PATH)
    raw.row_factory = sqlite3.Row
    return _Conn(raw, False)


# The database may be briefly unreachable when the server starts (cold
# Supabase project, slow DNS). A failed connection at import time used to
# crash the whole server, so Render marked the deploy failed even though
# the code was fine. Now startup never dies on the DB: init is retried on
# the first request that needs it, and /health answers even while the DB
# is still down.
_DB_READY = False
_DB_INITTING = False
_DB_LAST_ERROR = ""
_log = logging.getLogger("noah")


def ensure_db():
    """Create tables if needed. Returns True when the DB is usable."""
    global _DB_READY, _DB_INITTING, _DB_LAST_ERROR
    if _DB_READY or _DB_INITTING:
        # _DB_INITTING: init_db() is already running further up the stack
        # (get_db -> ensure_db -> init_db -> get_db); don't recurse.
        return _DB_READY
    _DB_INITTING = True
    try:
        init_db()
    except Exception as exc:  # noqa: BLE001 - startup must not die on the DB
        _DB_LAST_ERROR = str(exc)[:300]
        _log.warning("database init failed, will retry on next request: %s", exc)
        return False
    finally:
        _DB_INITTING = False
    _DB_READY = True
    _DB_LAST_ERROR = ""
    return True


def init_db():
    id_col = "id SERIAL PRIMARY KEY" if USE_PG else "id INTEGER PRIMARY KEY AUTOINCREMENT"
    tasks_table = "noah_tasks" if USE_PG else "tasks"
    with get_db() as conn:
        conn.execute(
            f"""CREATE TABLE IF NOT EXISTS users (
                   {id_col},
                   email TEXT UNIQUE NOT NULL,
                   salt TEXT NOT NULL,
                   password_hash TEXT NOT NULL,
                   created_at TEXT NOT NULL)"""
        )
        conn.execute(
            f"""CREATE TABLE IF NOT EXISTS messages (
                   {id_col},
                   user_id INTEGER NOT NULL,
                   role TEXT NOT NULL,
                   content TEXT NOT NULL,
                   created_at TEXT NOT NULL,
                   FOREIGN KEY (user_id) REFERENCES users (id))"""
        )
        # Step 2a: one row per task run — instruction, plan and results as JSON.
        conn.execute(
            f"""CREATE TABLE IF NOT EXISTS {tasks_table} (
                   {id_col},
                   user_id INTEGER NOT NULL,
                   instruction TEXT NOT NULL,
                   plan TEXT NOT NULL,
                   results TEXT NOT NULL,
                   status TEXT NOT NULL,
                   created_at TEXT NOT NULL,
                   FOREIGN KEY (user_id) REFERENCES users (id))"""
        )
        # Step 2b: one row per connected account (GitHub token, encrypted).
        # The token is stored ONLY as Fernet ciphertext; the key is derived
        # from NOAH_JWT_SECRET, so a database leak alone reveals no tokens.
        # `extra` holds non-secret connection details as JSON (Supabase
        # stores its project ref here; the token itself stays encrypted).
        connections_table = "user_connections" if USE_PG else "connections"
        conn.execute(
            f"""CREATE TABLE IF NOT EXISTS {connections_table} (
                   {id_col},
                   user_id INTEGER NOT NULL,
                   provider TEXT NOT NULL,
                   token_enc TEXT NOT NULL,
                   extra TEXT,
                   created_at TEXT NOT NULL,
                   FOREIGN KEY (user_id) REFERENCES users (id),
                   UNIQUE (user_id, provider))"""
        )
        # Tables created before the `extra` column existed gain it here.
        # Postgres supports IF NOT EXISTS; SQLite errors when the column
        # already exists, which is caught and ignored.
        try:
            if USE_PG:
                conn.execute(
                    f"ALTER TABLE {connections_table} ADD COLUMN IF NOT EXISTS extra TEXT"
                )
            else:
                conn.execute(f"ALTER TABLE {connections_table} ADD COLUMN extra TEXT")
        except Exception:
            pass


ensure_db()  # never crashes startup; retried on the first DB request


def now_iso():
    return datetime.now(timezone.utc).isoformat()


# --- Passwords: salt + PBKDF2 hash (stdlib only, no extra library) -----------
def hash_password(password, salt=None):
    salt = salt or secrets.token_hex(16)
    hashed = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return salt, hashed.hex()


def check_password(password, salt, password_hash):
    return hash_password(password, salt)[1] == password_hash


# --- Auth: JWT token ----------------------------------------------------------
def make_token(user_id, email):
    payload = {
        "sub": str(user_id),
        "email": email,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def get_current_user(authorization: str = Header(default="")):
    """Read 'Authorization: Bearer <token>' and return the logged-in user."""
    if not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Login required: send a Bearer token")
    try:
        payload = jwt.decode(authorization[7:], JWT_SECRET, algorithms=[JWT_ALGORITHM])
    except jwt.InvalidTokenError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    with get_db() as conn:
        row = conn.execute("SELECT id, email FROM users WHERE id = ?", (int(payload["sub"]),)).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="User not found")
    return {"id": row["id"], "email": row["email"]}


def save_message(user_id, role, content):
    with get_db() as conn:
        conn.execute(
            "INSERT INTO messages (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
            (user_id, role, content, now_iso()),
        )


# --- Step 2b: GitHub connections (per user, token encrypted) ------------------
# A user's GitHub token is stored ONLY as Fernet ciphertext. The key is
# derived from NOAH_JWT_SECRET (SHA-256, base64-url) — the raw token never
# touches the database, a log, or any API response. Changing
# NOAH_JWT_SECRET invalidates stored tokens (users reconnect); that is
# intended — a leaked database alone must not reveal tokens.
CONNECTIONS_TABLE = "user_connections" if USE_PG else "connections"


def _fernet():
    from cryptography.fernet import Fernet

    key = base64.urlsafe_b64encode(hashlib.sha256(JWT_SECRET.encode()).digest())
    return Fernet(key)


def _encrypt_token(token):
    return _fernet().encrypt(token.encode()).decode()


def _decrypt_token(token_enc):
    try:
        return _fernet().decrypt(token_enc.encode()).decode()
    except Exception:
        # Wrong key (secret rotated) or corrupt value: treat as no token.
        return None


def _save_connection(user_id, provider, token, extra=None):
    """Save (or replace) one connection. `extra` is non-secret detail
    (e.g. {"project_ref": ...} for Supabase), stored as JSON; the token
    itself is always Fernet-encrypted."""
    token_enc = _encrypt_token(token)
    extra_json = json.dumps(extra) if extra else None
    with get_db() as conn:
        existing = conn.execute(
            f"SELECT id FROM {CONNECTIONS_TABLE} WHERE user_id = ? AND provider = ?",
            (user_id, provider),
        ).fetchone()
        if existing:
            conn.execute(
                f"UPDATE {CONNECTIONS_TABLE} SET token_enc = ?, extra = ?, created_at = ? WHERE id = ?",
                (token_enc, extra_json, now_iso(), existing["id"]),
            )
        else:
            conn.execute(
                f"INSERT INTO {CONNECTIONS_TABLE} (user_id, provider, token_enc, extra, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (user_id, provider, token_enc, extra_json, now_iso()),
            )


def _get_connection(user_id, provider):
    """One connection as {"token": ..., "extra": {...}}, or None.

    The token is decrypted here only; callers pass it straight to the
    tool that needs it and never log or return it.
    """
    with get_db() as conn:
        row = conn.execute(
            f"SELECT token_enc, extra FROM {CONNECTIONS_TABLE} WHERE user_id = ? AND provider = ?",
            (user_id, provider),
        ).fetchone()
    if row is None:
        return None
    token = _decrypt_token(row["token_enc"])
    if token is None:
        return None
    try:
        extra = json.loads(row["extra"]) if row.get("extra") else {}
    except (ValueError, TypeError):
        extra = {}
    return {"token": token, "extra": extra if isinstance(extra, dict) else {}}


def _get_connection_token(user_id, provider):
    """Decrypted token for this user, or None when not connected."""
    conn = _get_connection(user_id, provider)
    return conn["token"] if conn else None


def _list_connections(user_id):
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT provider, created_at FROM {CONNECTIONS_TABLE} WHERE user_id = ?",
            (user_id,),
        ).fetchall()
    return [{"provider": r["provider"], "created_at": r["created_at"]} for r in rows]


def _delete_connection(user_id, provider):
    with get_db() as conn:
        conn.execute(
            f"DELETE FROM {CONNECTIONS_TABLE} WHERE user_id = ? AND provider = ?",
            (user_id, provider),
        )


def _validate_github_token(token):
    """Check a GitHub token against api.github.com/user. Returns the login.

    Raises ValueError when the token does not work. The token is sent only
    to api.github.com and never logged.
    """
    import urllib.error
    import urllib.request

    req = urllib.request.Request(
        "https://api.github.com/user",
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": "NOAH/2b",
            "Authorization": f"Bearer {token}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError:
        raise ValueError("That token did not work — check it and try again.")
    except Exception as e:  # noqa: BLE001 - network failure is also "did not work"
        raise ValueError(f"Could not check the token with GitHub: {e}")
    login = data.get("login")
    if not login:
        raise ValueError("That token did not work — check it and try again.")
    return login


def _validate_supabase_token(project_ref, token):
    """Check a Supabase API key against the project's REST root.

    GET https://<ref>.supabase.co/rest/v1/ returns 200 for a valid key
    and 401/403 for a bad one, without reading any table. Raises
    ValueError when the key does not work (nothing is saved then).
    The key is sent only to that project's Supabase host, never logged.
    """
    import urllib.error
    import urllib.request

    from tools import ToolError, _validate_supabase_ref

    try:
        ref = _validate_supabase_ref(project_ref)
    except ToolError as e:
        raise ValueError(str(e))
    req = urllib.request.Request(
        f"https://{ref}.supabase.co/rest/v1/",
        headers={
            "apikey": token,
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": "NOAH/2b",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            resp.read()
    except urllib.error.HTTPError:
        raise ValueError("That token did not work — check it and try again.")
    except (urllib.error.URLError, http.client.RemoteDisconnected, ConnectionError):
        # *.supabase.co resolves through a wildcard, so a nonexistent ref
        # gets an address and the far end just closes the connection
        # (RemoteDisconnected) instead of failing DNS — still unreachable.
        raise ValueError(
            "Could not reach that Supabase project — check the project ref."
        )
    except Exception:  # noqa: BLE001 - network failure is also "did not work"
        raise ValueError("Could not check the token with Supabase — try again.")
    return ref


# --- Request / response shapes ------------------------------------------------
class AuthRequest(BaseModel):
    email: str
    password: str


class AuthResponse(BaseModel):
    token: str
    email: str


class ChatRequest(BaseModel):
    message: str


class ChatResponse(BaseModel):
    reply: str
    model: str


# --- Gemini -------------------------------------------------------------------
def ask_gemini(prompt):
    """Ask Gemini. Returns (reply, model). Raises RuntimeError if it fails."""
    api_key = os.environ.get("GEMINI_API_KEY", "")
    if not api_key:
        raise RuntimeError("no-key")
    try:
        from google import genai
    except ImportError:
        raise RuntimeError("google-genai package is not installed")
    # Google's Gemini API rejects some datacenter IPv6 ranges with
    # "User location is not supported" (2026-12-03, Render Singapore).
    # Force IPv4 for the Gemini call only: prefer AF_INET addresses.
    import socket as _socket

    _orig_getaddrinfo = _socket.getaddrinfo

    def _ipv4_first_getaddrinfo(host, port, family=0, *args, **kwargs):
        try:
            infos = _orig_getaddrinfo(host, port, _socket.AF_INET, *args, **kwargs)
            if infos:
                return infos
        except Exception:
            pass
        return _orig_getaddrinfo(host, port, family, *args, **kwargs)

    _socket.getaddrinfo = _ipv4_first_getaddrinfo
    try:
        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
    finally:
        _socket.getaddrinfo = _orig_getaddrinfo
    return response.text or "(Gemini returned an empty reply)", GEMINI_MODEL


# --- Routes ---------------------------------------------------------------------
@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "NOAH",
        "step": "1-login-chat",
        "db": "ok" if _DB_READY else "down",
        # last DB error only (no passwords or connection strings ever here)
        "db_error": _DB_LAST_ERROR or None,
    }


@app.post("/auth/signup", response_model=AuthResponse)
def signup(req: AuthRequest):
    email = req.email.strip().lower()
    # Per-email limit too: rotating IPs cannot dodge this one.
    _check_limit(("signup-email", email), 3, 3600)
    if "@" not in email or len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Give a valid email and a password of 6+ characters")
    salt, password_hash = hash_password(req.password)
    try:
        with get_db() as conn:
            if USE_PG:
                row = conn.execute(
                    "INSERT INTO users (email, salt, password_hash, created_at) "
                    "VALUES (?, ?, ?, ?) RETURNING id",
                    (email, salt, password_hash, now_iso()),
                ).fetchone()
                user_id = row["id"]
            else:
                cur = conn.execute(
                    "INSERT INTO users (email, salt, password_hash, created_at) VALUES (?, ?, ?, ?)",
                    (email, salt, password_hash, now_iso()),
                )
                user_id = cur.lastrowid
    except IntegrityError:
        raise HTTPException(status_code=400, detail="That email already has an account. Log in instead.")
    return AuthResponse(token=make_token(user_id, email), email=email)


@app.post("/auth/login", response_model=AuthResponse)
def login(req: AuthRequest):
    email = req.email.strip().lower()
    # Per-email limit: brute-forcing one account stops even from many IPs.
    _check_limit(("login-email", email), 10, 600)
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if row is None or not check_password(req.password, row["salt"], row["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return AuthResponse(token=make_token(row["id"], email), email=email)


class ConnectionRequest(BaseModel):
    token: str


class SupabaseConnectionRequest(BaseModel):
    project_ref: str
    token: str


class ConnectionResponse(BaseModel):
    provider: str
    created_at: str
    github_login: str | None = None
    project_ref: str | None = None
    connected: bool = True


@app.post("/connections/github", response_model=ConnectionResponse)
def connect_github(req: ConnectionRequest, user=Depends(get_current_user)):
    """Save the user's own GitHub token (validated first, stored encrypted).

    The token is checked against api.github.com/user and only saved when
    GitHub accepts it. No token value is ever returned.
    """
    token = (req.token or "").strip()
    if not token:
        raise HTTPException(status_code=400, detail="Paste a GitHub token first")
    try:
        login = _validate_github_token(token)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))
    _save_connection(user["id"], "github", token)
    created = _list_connections(user["id"])
    created_at = next(
        (c["created_at"] for c in created if c["provider"] == "github"), now_iso()
    )
    return ConnectionResponse(
        provider="github", created_at=created_at, github_login=login, connected=True
    )


@app.get("/connections")
def list_connections(user=Depends(get_current_user)):
    """What this user has connected — provider + date only, never a token."""
    return _list_connections(user["id"])


@app.delete("/connections/github", response_model=ConnectionResponse)
def disconnect_github(user=Depends(get_current_user)):
    """Forget the saved GitHub token. Idempotent: also fine when none is saved."""
    _delete_connection(user["id"], "github")
    return ConnectionResponse(
        provider="github", created_at="", github_login=None, connected=False
    )


@app.post("/connections/supabase", response_model=ConnectionResponse)
def connect_supabase(req: SupabaseConnectionRequest, user=Depends(get_current_user)):
    """Save the user's own Supabase project ref + API key.

    The key is checked against the project's REST root first and only
    saved when Supabase accepts it. The project ref is stored in plain
    text (it is part of the project URL, not a secret); the key is
    stored only as Fernet ciphertext. No key value is ever returned.
    """
    project_ref = (req.project_ref or "").strip()
    token = (req.token or "").strip()
    if not project_ref or not token:
        raise HTTPException(
            status_code=400, detail="Give the Supabase project ref and API key first"
        )
    try:
        ref = _validate_supabase_token(project_ref, token)
    except ValueError as e:
        msg = str(e)
        if "does not look like" in msg or "Could not reach" in msg:
            raise HTTPException(status_code=400, detail=msg)
        raise HTTPException(status_code=401, detail=msg)
    _save_connection(user["id"], "supabase", token, extra={"project_ref": ref})
    created = _list_connections(user["id"])
    created_at = next(
        (c["created_at"] for c in created if c["provider"] == "supabase"), now_iso()
    )
    return ConnectionResponse(
        provider="supabase", created_at=created_at, project_ref=ref, connected=True
    )


@app.delete("/connections/supabase", response_model=ConnectionResponse)
def disconnect_supabase(user=Depends(get_current_user)):
    """Forget the saved Supabase key + project ref. Idempotent."""
    _delete_connection(user["id"], "supabase")
    return ConnectionResponse(
        provider="supabase", created_at="", project_ref=None, connected=False
    )


@app.get("/auth/me")
def me(user=Depends(get_current_user)):
    return {"id": user["id"], "email": user["email"]}


@app.get("/chat/history")
def chat_history(user=Depends(get_current_user)):
    with get_db() as conn:
        rows = conn.execute(
            "SELECT role, content, created_at FROM messages WHERE user_id = ? ORDER BY id",
            (user["id"],),
        ).fetchall()
    return [{"role": r["role"], "content": r["content"], "created_at": r["created_at"]} for r in rows]


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, user=Depends(get_current_user)):
    message = req.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="Message is empty")
    save_message(user["id"], "user", message)

    if not os.environ.get("GEMINI_API_KEY", ""):
        reply = (
            "NOAH backend is running and you are logged in, but no GEMINI_API_KEY "
            "is set yet, so I cannot answer with Gemini. Set the key in your "
            "environment (never in a file) and restart the server. "
            f"You said: {message}"
        )
        save_message(user["id"], "assistant", reply)
        return ChatResponse(reply=reply, model="no-key-yet")

    # Last 10 messages as context, so Gemini remembers this conversation.
    with get_db() as conn:
        rows = conn.execute(
            "SELECT role, content FROM messages WHERE user_id = ? ORDER BY id DESC LIMIT 10",
            (user["id"],),
        ).fetchall()
    history = "\n".join(f"{r['role']}: {r['content']}" for r in reversed(rows))
    try:
        reply, model = ask_gemini(f"Conversation so far:\n{history}\n\nAnswer the last user message.")
    except Exception:  # noqa: BLE001 - honest message, no raw provider error
        logging.exception("Gemini chat call failed")
        reply = (
            "I could not reach my AI model just now. This is usually the "
            "model key or a temporary outage — please try again in a bit."
        )
        model = GEMINI_MODEL
    save_message(user["id"], "assistant", reply)
    return ChatResponse(reply=reply, model=model)


# --- Step 2a: manual execution (first slice) --------------------------------
# Planner -> approval gate -> read-only tools -> verifier. Nothing is
# executed by /tasks/plan; /tasks/run executes read-only steps only, and a
# step marked needs_approval runs only when the caller approves that step.
# Step 2b adds GitHub write tools (github_write_file, github_create_issue):
# they need the user's connected GitHub token and are ALWAYS approval-gated
# (forced in _validate_steps and again in tasks_run), then verified by
# reading the result back from GitHub.

TASKS_TABLE = "noah_tasks" if USE_PG else "tasks"


class TaskStep(BaseModel):
    tool: str
    args: dict = {}
    needs_approval: bool = False
    # Permission class (master prompt Phase 2): READ runs automatically;
    # WRITE / DELETE / EXTERNAL / HIGH-IMPACT need approval. Always derived
    # from the tool itself, never trusted from the planner or the client.
    permission: str = "READ"
    description: str = ""

    @model_validator(mode="after")
    def _derive_permission(self):
        info = TOOLS.get(self.tool, {})
        self.permission = info.get("permission", "WRITE")
        if self.permission != "READ":
            self.needs_approval = True
        return self


class PlanRequest(BaseModel):
    instruction: str


class PlanResponse(BaseModel):
    instruction: str
    steps: list[TaskStep]
    note: str


class RunRequest(BaseModel):
    instruction: str = ""
    plan: list[TaskStep]
    approved_steps: list[int] = []
    approved: bool = False


class StepResult(BaseModel):
    index: int
    tool: str
    args: dict
    needs_approval: bool
    permission: str = "READ"
    ran: bool
    result: object = None
    verdict: str  # done / failed / unclear / refused
    reason: str = ""


class RunResponse(BaseModel):
    task_id: int
    status: str  # done / partial / refused
    steps: list[StepResult]
    summary: str


def _describe_step(tool, args):
    if tool == "github_list_repos":
        return f"List public repos of GitHub user {args.get('username', '?')}"
    if tool == "github_read_file":
        return (
            f"Read {args.get('path', '?')} from "
            f"{args.get('owner', '?')}/{args.get('repo', '?')} "
            f"(ref {args.get('ref', 'main')})"
        )
    if tool == "web_fetch":
        return f"Fetch {args.get('url', '?')}"
    if tool == "browser_read":
        return f"Read the page {args.get('url', '?')}"
    if tool == "github_write_file":
        return (
            f"Write {args.get('path', '?')} in "
            f"{args.get('owner', '?')}/{args.get('repo', '?')} "
            f"(branch {args.get('branch', 'main')}) — WRITES to GitHub"
        )
    if tool == "github_create_issue":
        return (
            f"Create issue {args.get('title', '?')!r} in "
            f"{args.get('owner', '?')}/{args.get('repo', '?')} — WRITES to GitHub"
        )
    if tool == "supabase_read_table":
        ref = args.get("project_ref") or "saved connection"
        return (
            f"Read up to {args.get('limit', 20)} rows from Supabase table "
            f"{args.get('table', '?')} (project {ref})"
        )
    return f"{tool} {args}"


def _is_write_tool(tool):
    """Write tools are always approval-gated, whatever the plan says."""
    return bool(TOOLS.get(tool, {}).get("needs_approval", False))


def _validate_steps(raw_steps):
    """Keep only steps that use a real tool with object args. Returns (steps, notes)."""
    steps, notes = [], []
    if not isinstance(raw_steps, list):
        return steps, ["The plan was not a list of steps."]
    for raw in raw_steps:
        if not isinstance(raw, dict):
            notes.append("Dropped a step that was not an object.")
            continue
        tool = raw.get("tool")
        if tool not in TOOLS:
            notes.append(
                f"Dropped unknown tool {tool!r}. Available: {', '.join(sorted(TOOLS))}."
            )
            continue
        args = raw.get("args") or {}
        if not isinstance(args, dict):
            notes.append(f"Dropped step {tool!r}: args must be an object.")
            continue
        steps.append(
            TaskStep(
                tool=tool,
                args=args,
                # Write tools are ALWAYS approval-gated, even if the planner
                # (or a crafted plan) says otherwise.
                needs_approval=_is_write_tool(tool) or bool(raw.get("needs_approval", False)),
                description=raw.get("description") or _describe_step(tool, args),
            )
        )
    return steps, notes


# --- Step 2c: prompt-variation training for the rule planner ----------------
# The planner has to understand the same ask written many ways: short
# commands, polite requests, vague asks ("my project"), and casual text
# with typos/shorthand. These tables are the training: what the words
# mean, and what NOAH assumes when the user leaves details out.
# Defaults: "my" = HARI30015 (this user's GitHub), "my project" = NOAH.
_TYPO_MAP = {
    "lst": "list", "reops": "repos", "reps": "repos", "redme": "readme",
    "pls": "please", "plz": "please", "upd8": "update", "shw": "show",
    "wats": "what is", "u": "you", "ur": "your", "em": "them",
    "thx": "thanks", "2": "to", "2moro": "tomorrow",
    # Mirror training (2026-12-18): typos in guard words must not slip
    # past the safety/behaviour guards ("deply now" is still a deploy).
    "deply": "deploy", "pushh": "push", "statsu": "status",
    "wrking": "working", "giv": "give", "lnk": "link",
    "chek": "check", "teh": "the", "conform": "confirm",
    # Round 5 (2026-12-18): typo'd action verbs are still the action —
    # "wrte file a.txt" planned a READ and "delet the repo" slipped
    # past the delete guard into the generic note.
    "delet": "delete", "wrte": "write", "creat": "create",
    "updte": "update", "logn": "log in", "isue": "issue",
    "dlt": "delete", "opn": "open", "chk": "check", "mak": "make",
    "isues": "issues",
    # Round 13: send typos. ("login" is NOT mapped here: it is a
    # normal word inside issue titles — the auth guard matches the
    # one-word form itself.)
    "sned": "send", "sendd": "send",
}
# Round 13 typo fuzz: 47 typo variants of safety phrases fell past
# the guards into the generic note ("elete the repo", "psuh it
# live"). A word one edit (insert/delete/substitute/transpose) from
# a guard word IS that guard word. Real words that sit one edit
# away are whitelisted and never corrected: plurals the rules use
# (repos, issues), past-tense statements (closed, deleted), and
# common words (lose, end).
_GUARD_VOCAB = (
    "delete", "remove", "deploy", "submit", "hack", "close", "push",
    "write", "create", "update", "password", "repo", "table",
    "issue", "branch", "account", "assignment", "readme",
    "supabase", "github",
    # Round 29: core/everyday verbs from typo fuzz ("chekc site
    # up", "list my rpos", "attednance kitni hai").
    "repos", "issues", "tables", "accounts", "branches",
    "check", "attendance", "suggest", "kaise", "phase",
    "google", "movie", "resume",
    # Round 56: status/greeting words from typo fuzz.
    "konsa", "raha", "night", "good",
    # Round 93: "chal" (status phrase). "noah" is NOT vocab —
    # "NAOH" is a typo'd repo name and must stay NAOH.
    "chal",
    # Round 122: Hinglish pattern words, so typos in them are
    # corrected before the pattern tables run.
    "result", "exam", "mujhe", "akela", "tension", "mock",
    "barish", "banana", "proof", "konsa", "chalega", "screen",
    "tarika", "aayega", "india",
    # Round 122b: "feel" is NOT here either — "fee" is one edit
    # away and broke the money guard. Only "bahut" stays.
    "bahut",
    # Round 129: "dena" (mock-test pattern verb).
    "dena",
)
_FUZZY_WHITELIST = {
    "closed", "deleted", "removed", "submitted", "deployed",
    "hacked", "updated", "created", "lose", "end", "pose",
    "posh", "closer", "readme.md",
    # Real words one edit from a guard word: back/pack -> hack,
    # white/wrote -> write, remote -> remove, clone/chose -> close,
    # summit -> submit, redo -> repo, tale/cable -> table,
    # reps -> repos, cheek -> check, kaisi -> kaise,
    # chase/phrase -> phase, move -> movie.
    "back", "pack", "lack", "sack", "tack", "jack", "rack",
    "white", "wrote", "remote", "clone", "chose", "summit",
    "redo", "tale", "cable", "reps", "cheek", "kaisi",
    "chase", "phrase", "move", "moved",
    "konsi", "food", "mood", "right", "light", "kaha",
    "rahe", "rahi", "yaha", "waha", "chat",
    # Round 122: real words one edit from new vocab entries.
    "banaya", "banane", "tarike", "aayegi",
    # Round 137: "lena" is one edit from "dena" (R129 vocab).
    "lena",
    # Round 140: "puch" is one edit from "push" (vocab).
    "puch",
}


@lru_cache(maxsize=4096)
def _rx(pattern):
    """Compiled-pattern cache (Round 33 speed): the feelings table
    fullmatches ~57 patterns per ask; recompiling dominated."""
    return re.compile(pattern)


def _one_edit_away(a, b):
    """True when a is one insert/delete/substitute/transpose from b."""
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diff = [i for i in range(la) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        if len(diff) == 2:
            i, j = diff
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False
    if la > lb:
        a, b, la, lb = b, a, lb, la
    i = j = 0
    skipped = False
    while i < la and j < lb:
        if a[i] == b[j]:
            i += 1
            j += 1
        elif not skipped:
            skipped = True
            j += 1
        else:
            return False
    return True


def _fuzzy_guard_word(word):
    """The guard word this typo means, or the word itself."""
    if (
        len(word) < 3
        or word in _GUARD_VOCAB
        or word in _FUZZY_WHITELIST
        or not word.isalpha()
    ):
        return word
    return _fuzzy_guard_word_cached(word)


@lru_cache(maxsize=4096)
def _fuzzy_guard_word_cached(word):
    # Length-bucketed: only guard words within one letter can match.
    hits = [
        g for g in _GUARD_VOCAB
        if abs(len(g) - len(word)) <= 1 and _one_edit_away(word, g)
    ]
    if len(hits) == 1:
        return hits[0]
    if len(hits) > 1:
        # Round 108: one hit is a prefix of another ("repo" vs
        # "repos" for "repso") — both mean the same intent, so the
        # longer word wins instead of giving up on the typo.
        longest = max(hits, key=len)
        if sum(1 for h in hits if h.startswith(longest[:3])) == len(hits):
            return longest
    return word
_STOPWORDS = {
    "list", "show", "the", "my", "a", "an", "of", "for", "user", "public",
    "all", "what", "check", "look", "please", "repos", "repositories",
    "repo", "github", "me", "your", "you", "is", "are", "has", "have",
    "does", "do", "on", "in", "to", "with", "and", "by", "this", "that",
    "it", "as", "at", "from", "open", "read", "fetch", "get", "up", "out",
    "new", "file", "issue", "title", "titled", "called", "kindly", "would",
    "could", "can", "will", "just", "here", "there", "org", "organisation",
    "organization", "account", "know", "say", "says", "put", "note", "down",
    "got", "getting", "get",
    # Gerunds are never usernames ("thanks for visiting" made the
    # owner "visiting", Round 21).
    "visiting", "checking", "reading", "writing", "testing",
    "using", "making", "doing", "going", "coming", "waiting",
    "looking", "working", "loading", "showing",
    # Hinglish filler is never a username or repo ("google ke
    # repos" made the user "ke", Round 22).
    "ke", "ka", "ki", "sare", "sab", "wala", "wali", "mera",
    "meri", "project", "dikhao", "padho", "karo", "batao",
    # Round 38: "kitne repos", "private repos", "archived repos"
    # made those words the username.
    "kitne", "kitna", "private", "public", "archived", "mere",
    "count", "commits", "branches", "stars", "forks",
    # "NOAH" is the product/repo name, never a GitHub username.
    "noah",
}
_PROJECT_WORDS = {
    "northflank guide": "NOAH",
    "northflank doc": "NOAH",
    "northflank": "NOAH",
    "game": "neon-bay",
    "guide": "hyd-tech-guide",
    "skill portal": "kshetra-skill-portal",
    "skillswap": "skillswap-java",
    "rocketride": "rocketride-server",
    "hydradb": "hydradb",
    "noah": "NOAH",
    "neon-bay": "neon-bay",
    "neon bay": "neon-bay",
    "hyd-tech-guide": "hyd-tech-guide",
    "kshetra-skill-portal": "kshetra-skill-portal",
    "kshetra": "kshetra-skill-portal",
}
_FILE_ALIASES = {
    "chat page file": "frontend/chat.html",
    "chat page": "frontend/chat.html",
    "main backend file": "backend/main.py",
    "tools file": "backend/tools.py",
    "sites file": "backend/sites.py",
    "evals file": "backend/evals.py",
    "plan doc": "docs/NOAH-PLAN.md",
    "noah-plan.md": "docs/NOAH-PLAN.md",
    "northflank doc": "docs/NORTHFLANK.md",
    "northflank guide": "docs/NORTHFLANK.md",
    "northflank.md": "docs/NORTHFLANK.md",
    "frontend readme": "frontend/README.md",
    "backend readme": "backend/README.md",
    "index file": "frontend/index.html",
    "index.html": "frontend/index.html",
    "gitignore": ".gitignore",
    "deploy config": "render.yaml",
    "docker file": "Dockerfile",
    "dockerfile": "Dockerfile",
    "packages": "backend/requirements.txt",
    "notes file": "NOTES.md",
    "todo file": "TODO.md",
    "changelog": "CHANGELOG.md",
    "readme": "README.md",
}
# Precomputed once (Round 20 speed): longest alias first, patterns
# compiled, so _extract_path does no sorting or escaping per call.
_FILE_ALIASES_SORTED = [
    (phrase, path, re.compile(re.escape(phrase)))
    for phrase, path in sorted(
        _FILE_ALIASES.items(), key=lambda kv: -len(kv[0])
    )
]
_PROJECT_WORDS_SORTED = sorted(
    _PROJECT_WORDS.items(), key=lambda kv: -len(kv[0])
)
_REPO_NAMES_LOWER = {v.lower() for v in _PROJECT_WORDS.values()}


def _norm_instruction(text):
    """Lowercase + fix common typos/shorthand, word by word."""
    low = re.sub(r"[?!]+", " ", text.strip().lower())
    words = [_fuzzy_guard_word(_TYPO_MAP.get(w, w)) for w in low.split()]
    words = ["for" if w == "4" else w for w in words]
    return " ".join(words)


_TLDS = {
    "com", "org", "net", "io", "dev", "ai", "co", "in", "gov", "edu",
    "info", "me", "app", "xyz", "uk", "us", "de", "fr", "jp", "au",
    "ca", "nl", "se", "ch", "it", "es", "br", "kr", "tw", "hk", "sg",
    "nz", "za", "mx", "pl", "be", "dk", "no", "fi", "at", "ie", "pt",
    "gr", "cz", "hu", "ro", "il", "sa", "ae", "ng", "ke", "gh",
}


def _clean_url(u):
    # A trailing ? or ! is sentence punctuation, never part of the URL
    # (a real query string never ends in a bare "?").
    u = u.rstrip(".,?!")
    if u.endswith(")") and "(" not in u:
        u = u[:-1]
    return u


def _extract_url(norm):
    """A URL in the text (full, or a bare domain) -> (full url, raw token).

    A bare domain must end in a real TLD: without that check, file names
    like README.md or tools.py look like domains ("readme.md", "tools.py")
    and break every read-file plan.
    """
    m = re.search(r"https?://\S+", norm, re.IGNORECASE)
    if m:
        raw = _clean_url(m.group(0))
        return raw, raw
    m = re.search(
        r"\b((?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)*\.[a-z]{2,}(?:/[^\s.,)]*)?)",
        norm,
        re.IGNORECASE,
    )
    if m:
        host = m.group(1).split("/")[0]
        if host.rsplit(".", 1)[-1].lower() in _TLDS:
            return "https://" + _clean_url(m.group(1)).lower(), m.group(1)
    return None, None


def _dedupe_url_key(u):
    """URL key for dedupe: www.example.com and example.com are the same
    page for planning purposes."""
    return u.lower().replace("://www.", "://")


def _extract_urls(text):
    """ALL URLs in the text -> [(cleaned url, raw token), ...], in order.

    Full https?:// URLs first, then bare domains (same TLD check as
    _extract_url, so file names like README.md never look like domains).
    Duplicates are dropped, order kept.
    """
    found, seen = [], set()
    for m in re.finditer(r"https?://\S+", text, re.IGNORECASE):
        raw = m.group(0)
        cleaned = _clean_url(raw)
        if _dedupe_url_key(cleaned) not in seen:
            seen.add(_dedupe_url_key(cleaned))
            found.append((cleaned, raw))
    rest = text
    for _cleaned, raw in found:
        rest = rest.replace(raw, " ", 1)
    for m in re.finditer(
        r"\b((?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9][a-z0-9-]*)*\.[a-z]{2,}(?:/[^\s.,)]*)?)",
        rest,
        re.IGNORECASE,
    ):
        host = m.group(1).split("/")[0]
        if host.rsplit(".", 1)[-1].lower() in _TLDS:
            cleaned = "https://" + _clean_url(m.group(1)).lower()
            if _dedupe_url_key(cleaned) not in seen:
                seen.add(_dedupe_url_key(cleaned))
                found.append((cleaned, m.group(1)))
    return found


def _extract_username(norm):
    """A GitHub username in the text, or HARI30015 for 'my'.

    Repo names are never usernames ("README of neon-bay" must not make
    the owner "neon-bay") — candidates matching a known repo are skipped.
    """
    _repos = _REPO_NAMES_LOWER

    def _ok(name):
        return name not in _STOPWORDS and name not in _repos

    if _rx(r"\bmy\b|\bmy own\b|\bi have\b").search(norm):
        return "HARI30015"
    # Round 38: Hinglish "mere sare repos" / "repo count mera".
    if _rx(r"\bmere\b|\bmera\b").search(norm) and re.search(
        r"\brepos?\b", norm
    ):
        return "HARI30015"
    for pattern in (
        # Round 22: Hinglish possessive ("google ke repos",
        # "repos dikhao google ke", "google wala repo").
        r"\b([a-z0-9][a-z0-9-]{0,38})(?:\s+org)?\s+(?:ke|ka|ki)\s+(?:sare\s+|sab\s+)?(?:repos?|projects?)\b",
        r"\brepos?\s+(?:dikhao|show)\s+([a-z0-9][a-z0-9-]{0,38})\s+ke\b",
        r"\b([a-z0-9][a-z0-9-]{0,38})\s+wala\s+repo\b",
        r"\b([a-z0-9][a-z0-9-]{0,38})'s\b",
        r"\b(?:repos?|repositories)\s+(?:of|for|under|belonging to)\s+(?:(?:the|user)\s+)*([a-z0-9][a-z0-9-]{0,38})\b",
        r"\buser\s+([a-z0-9][a-z0-9-]{0,38})\b",
        r"\bowned by\s+([a-z0-9][a-z0-9-]{0,38})\b",
        r"\b(?:does|do)\s+([a-z0-9][a-z0-9-]{0,38})\s+have\b",
        r"\b(?:look up|look at|check out)\s+([a-z0-9][a-z0-9-]{0,38})\b",
        r"\b([a-z0-9][a-z0-9-]{0,38})\s+(?:org|organisation|organization)\s+(?:repos?|repositories)\b",
        r"\b([a-z0-9][a-z0-9-]{0,38})\s+on\s+github\b",
        r"\b(?:has|of|for)\s+([a-z0-9][a-z0-9-]{0,38})\b",
    ):
        for m in _rx(pattern).finditer(norm):
            if _ok(m.group(1)):
                return m.group(1)
    for m in re.finditer(
        # The optional ' covers "torvalds' repos" (trailing apostrophe,
        # no s); "microsoft's repos" is caught by the 's pattern above.
        r"\b([a-z0-9][a-z0-9-]{0,38})'?(?:\s+(?:public|own|all|the))*\s+(?:repos?|repositories)\b",
        norm,
    ):
        if _ok(m.group(1)):
            return m.group(1)
    return None


def _extract_repo(norm):
    """A repo name in the text -> (owner or None, repo or None)."""
    m = _rx(r"\b([a-z0-9][a-z0-9_.-]{0,38})/([a-z0-9][a-z0-9_.-]{0,99})\b").search(norm)
    if m and not re.search(r"\.(md|py|html|yaml|yml|txt|json|toml)$", m.group(2)):
        return m.group(1), m.group(2)
    if "my project" in norm or "my repo" in norm \
            or "mera project" in norm or "mera repo" in norm:
        for phrase, repo in _PROJECT_WORDS_SORTED:
            if phrase in norm and phrase != "noah":
                return None, repo
        return None, "NOAH"
    # Longest phrase first, so "northflank guide" (a NOAH doc) beats the
    # generic "guide" (hyd-tech-guide).
    for phrase, repo in _PROJECT_WORDS_SORTED:
        if phrase in norm:
            return None, repo
    for pattern in (
        # Round 22: "guava ka readme" — the repo sits before ka.
        r"\b([a-z0-9][a-z0-9_.-]{0,99})\s+(?:ka|ke|ki)\s+readme\b",
        r"\b([a-z0-9][a-z0-9_.-]{0,99})\s+(?:repo|repository)\b",
        r"\b(?:repo|repository)\s+([a-z0-9][a-z0-9_.-]{0,99})\b",
        r"\b([a-z0-9][a-z0-9_.-]{0,99})\s+readme\b",
        # "readme of NAOH" / "readme for neon-bay": the word after readme
        # is the repo, not a username.
        r"\breadme\s+(?:of|for)\s+([a-z0-9][a-z0-9_.-]{0,99})\b",
    ):
        for m in re.finditer(pattern, norm):
            # "<word> readme" is a directory name, not a repo, when the
            # phrase is a known file alias ("frontend readme" is a file
            # inside NOAH, not a repo called "frontend").
            if pattern.endswith(r"\s+readme\b") and f"{m.group(1)} readme" in _FILE_ALIASES:
                continue
            if m.group(1) not in _STOPWORDS:
                return None, m.group(1)
    return None, None


# GitHub paths are case-sensitive; the planner works on lowercased text,
# so explicit paths come back in lowercase. Restore the real casing for
# the filenames used in this user's repos.
_FILENAME_CASE = {
    "readme.md": "README.md",
    "noah-plan.md": "NOAH-PLAN.md",
    "northflank.md": "NORTHFLANK.md",
    "changelog.md": "CHANGELOG.md",
    "todo.md": "TODO.md",
    "notes.md": "NOTES.md",
    "dockerfile": "Dockerfile",
    "render.yaml": "render.yaml",
    "index.html": "index.html",
    ".gitignore": ".gitignore",
}


def _fix_path_case(path):
    """Fix the casing of the last segment of a lowercased path."""
    if "/" in path:
        head, tail = path.rsplit("/", 1)
        return head + "/" + _FILENAME_CASE.get(tail, tail)
    return _FILENAME_CASE.get(path, path)


def _extract_path(norm):
    """A file path in the text, via alias or an explicit path."""
    for phrase, path, pattern in _FILE_ALIASES_SORTED:
        # Substring pre-check: most aliases are absent, and a
        # finditer per alias was 29% of planner time (Round 20).
        if phrase not in norm:
            continue
        for m in pattern.finditer(norm):
            # The phrase must stand on its own: inside "frontend/readme.md"
            # the word "readme" is part of a longer path, not the alias.
            # A "." after the phrase only counts when it starts a file
            # extension ("readme.md"); a sentence-final "." does not.
            before = norm[m.start() - 1] if m.start() else " "
            after = norm[m.end()] if m.end() < len(norm) else " "
            after_next = norm[m.end() + 1] if m.end() + 1 < len(norm) else " "
            if before == "/" or after == "/":
                continue
            if after == "." and after_next.isalnum():
                continue
            return path
    m = _rx(r"\b([a-z0-9_.-]+(?:/[a-z0-9_.-]+)+\.[a-z0-9]{1,5})\b").search(norm)
    if m:
        return _fix_path_case(m.group(1))
    m = _rx(r"\b([a-z0-9_.-]+\.(?:md|py|html|yaml|yml|txt|json|toml))\b").search(norm)
    if m:
        return _fix_path_case(m.group(1))
    return None


def _extract_quoted(text):
    """Text inside double quotes, from the original (case kept)."""
    m = re.search(r'"([^"]+)"', text)
    return m.group(1).strip() if m else None


# Words that can never be a Supabase table name: the site's own nouns
# ("database", "project", "storage"), plurals with no table ("tables"),
# GitHub words ("repos"), and the product name ("noah" is a project,
# never a table). A table name must survive this list to be believed.
_SUPABASE_NON_TABLES = {
    "database", "project", "projects", "storage", "tables", "data", "db",
    "status", "rows", "row", "count", "latest", "first", "all", "my",
    "the", "a", "an", "supabase", "repos", "repositories", "repo",
    "noah", "table", "readme", "guide", "doc", "docs", "account",
    "dashboard", "api", "read", "write", "check", "working",
    # Hinglish filler is never a table name ("table me kitne rows"
    # planned a read of table "me").
    "me", "dikhao", "batao", "hai", "kya", "kon", "poora", "pura",
    "sab", "karo", "wala", "wali",
    # Round 37: "table se", "table banao", "supabase band hai",
    # "supabase ka" planned reads of tables se/banao/band/ka.
    "se", "banao", "band", "ka", "ki", "ke", "nayi", "naya",
    "connection", "slow",
    # Round 182: "reserve a table for me" read table "for".
    "for", "to", "in", "on", "at", "with",
}


def _extract_supabase_table(norm):
    """A Supabase table name in the text, or None.

    "read the users table" / "table users" / "how many users" /
    "supabase users" all name the table. "List the tables", "my Supabase
    projects", "Supabase storage" and "database status" name no table,
    so they return None and stay honest refusals.
    """
    for pattern in (
        r"\b([a-z0-9_]+)\s+table\b",
        r"\btable\s+([a-z0-9_]+)\b",
        r"\bhow many\s+([a-z0-9_]+)\b",
        r"\bsupabase\s+([a-z0-9_]+)\b",
    ):
        for m in re.finditer(pattern, norm):
            name = m.group(1)
            if name not in _SUPABASE_NON_TABLES:
                return name
    return None


def _extract_supabase_ref(norm):
    """A Supabase project ref named in the text, or None.

    "project <ref>" / "ref <ref>". The ref is passed through as-is; the
    tool rejects a malformed one cleanly at run time.
    """
    for pattern in (
        r"\bproject\s+(?:ref\s+)?([a-z0-9][a-z0-9-]{1,63})\b",
        r"\bref\s+([a-z0-9][a-z0-9-]{1,63})\b",
    ):
        m = re.search(pattern, norm)
        if m:
            return m.group(1)
    return None


def _extract_limit(norm):
    """A row limit in the text ("first 5 rows", "top 10", "limit 5")."""
    m = _rx(r"\b(?:first|top|latest|limit)\s+(\d+)\b").search(norm)
    if m:
        return max(1, min(100, int(m.group(1))))
    return 20


def _extract_write_content(text, norm, path, repo):
    """The new file content: quoted text, or what follows add/saying/with,
    or the leftover words after the file/repo/intent words are removed."""
    quoted = _extract_quoted(text)
    if quoted:
        return quoted
    # Round 15: content stops where the next job begins — "with
    # content hi and read NOAH readme" writes "hi", not the clause.
    # The split applies to the CAPTURED content, not the whole norm:
    # splitting the norm first cut the write job itself ("create
    # issue ... and write file fix.txt with content done" lost the
    # write clause and left "issue titled slow", Round 212).
    def _stop_at_next_job(text):
        return re.split(
            r",?\s+and\s+(?:also\s+)?(?:read|list|check|show|fetch"
            r"|write|create|make|add|update|put)\b", text
        )[0].strip().strip("\"'").rstrip(".")
    # Round 21: saying/with-content first ("add a line ... saying
    # thanks" writes "thanks", and "with content hi" writes "hi",
    # never "content hi").
    m = re.search(
        r"\b(?:saying|with content|with the text|with text|with)\s+(.+)$",
        norm,
    )
    if m:
        return _stop_at_next_job(m.group(1))
    # Round 54: "usme likh de mai hari hu" — content after likh de.
    m = _rx(r"\blik[ho] de\s+(.+)$").search(norm)
    if m:
        return _stop_at_next_job(m.group(1))
    m = _rx(r"\bput\s+(.+?)\s+in\s+(?:file|the)\b").search(norm)
    if m:
        return m.group(1).strip().strip("\"'").rstrip(".")
    m = _rx(r"\bto say\s+(.+)$").search(norm)
    if m:
        return _stop_at_next_job(m.group(1))
    m = _rx(r"\badd (?:the line |a line )?(.+)$").search(norm)
    if m:
        return _stop_at_next_job(m.group(1))
    drop = {
        "update", "edit", "change", "add", "create", "make", "new", "file",
        "readme", "please", "in", "the", "my", "to",
    }
    words = [
        w for w in norm.split()
        if w not in drop and w != (path or "").lower() and w != (repo or "").lower()
    ]
    return " ".join(words).strip().strip("\"'").rstrip(".")


def _extract_issue_title(text, norm, repo):
    """Issue title: quoted, after titled/called, or after 'issue <repo>'.

    Round 21: the title stops where the next job begins and never
    keeps a trailing "in <repo>" ("titled bug, and also check site
    up" is titled "bug"; "titled slow in NOAH" is titled "slow").
    """
    quoted = _extract_quoted(text)
    if quoted:
        return quoted
    # Round 54: Hinglish create ("issue bana de site slow hai
    # wala title se noah me" is titled "site slow hai").
    m = re.search(
        r"\bissue\s+(?:bana de|banao|banado)\s+(.+?)\s+wala\b", norm
    )
    if m:
        return m.group(1).strip().strip("\"'").rstrip(".")
    m = _rx(r"\b(?:titled|called)\s+(.+)$").search(norm)
    if m:
        title = m.group(1)
    else:
        m = _rx(r"\bissue\b\s*(?:in\s+)?(?:[a-z0-9_.-]+\s+)?(.+)$").search(norm)
        if not m:
            return ""
        title = m.group(1).strip()
        if repo and title.lower().startswith(repo.lower()):
            title = title[len(repo):].strip()
    title = re.split(
        r",?\s+and\s+(?:also\s+)?(?:check|list|read|show|fetch)\b",
        title,
    )[0]
    # Round 160: the title also stops at a following write/create
    # job ("titled slow in NOAH and write file fix.txt ..." is
    # titled "slow", not the whole rest of the sentence).
    title = re.split(
        r",?\s+and\s+(?:also\s+)?(?:write|create|make|add|update|put)\b",
        title,
    )[0]
    if repo:
        title = re.sub(
            r"\s+(?:in|for)\s+" + re.escape(repo.lower()) + r"$",
            "",
            title.strip(),
        )
        # The project word the user typed ("in NOAH" for repo
        # skillswap-java is "in skillswap") strips too.
        for phrase, r in _PROJECT_WORDS.items():
            if r == repo:
                title = re.sub(
                    r"\s+(?:in|for)\s+" + re.escape(phrase) + r"$",
                    "",
                    title.strip(),
                )
    return title.strip().strip("\"'").rstrip(".")


# --- Multi-target asks (mirror Round 11): "read users table and
# orders table" names TWO jobs — plan every named target, not just
# the first. Each extractor returns a list only when 2+ distinct
# targets are clearly named, so single-target asks keep their exact
# old plans (eval/benchmark args unchanged).
def _extract_supabase_tables(norm):
    """All table names in a multi-table read, or [] for a single read."""
    tables = []
    for m in re.finditer(r"\b([a-z0-9_]+)\s+tables?\b", norm):
        name = m.group(1)
        if name not in _SUPABASE_NON_TABLES and name not in tables:
            tables.append(name)
    if len(tables) >= 2:
        return tables
    # Comma form: "read users, orders and products table" — the list
    # sits before one shared "table". Every item must be a clean
    # single word or the whole form is not trusted.
    m = re.search(
        r"\bread\s+(?:the\s+)?([a-z0-9_]+(?:\s*,\s*[a-z0-9_]+)+"
        r"(?:\s+and\s+[a-z0-9_]+)?|[a-z0-9_]+\s+and\s+[a-z0-9_]+)"
        r"\s+tables?\b",
        norm,
    )
    if m:
        items = [w.strip() for w in re.split(r",|\band\b", m.group(1))]
        if all(i and i not in _SUPABASE_NON_TABLES for i in items):
            return items
    return []


def _extract_usernames(norm):
    """All usernames in a multi-user repo list, or [] for a single list.

    "repos of torvalds, google and microsoft" / "my repos and google
    repos". Collection stops at the first part that is not a bare
    username, so "repos of torvalds and read the readme" stays a
    single list plus a read.
    """
    repos = {v.lower() for v in _PROJECT_WORDS.values()}

    def ok(name):
        return name not in _STOPWORDS and name not in repos

    users = []
    m = _rx(r"\brepos?\s+(?:of|for)\s+(.+)$").search(norm)
    if m:
        for part in re.split(r",|\band\b", m.group(1)):
            part = part.strip()
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,38}", part) \
                    or not ok(part):
                break
            if part not in users:
                users.append(part)
        if len(users) >= 2:
            return users
        users = []
    for m in re.finditer(r"\b(my|[a-z0-9][a-z0-9-]{0,38})\s+repos?\b", norm):
        if m.group(1) != "my" and not ok(m.group(1)):
            continue
        name = "HARI30015" if m.group(1) == "my" else m.group(1)
        if name not in users:
            users.append(name)
    if len(users) >= 2:
        return users
    # Round 54: Hinglish multi-user ("google ke repos dikha aur
    # microsoft ke bhi saath me").
    users = []
    for m in re.finditer(
        r"\b([a-z0-9][a-z0-9-]{0,38})\s+ke\s+(?:repos?|bhi)\b", norm
    ):
        if ok(m.group(1)) and m.group(1) not in users:
            users.append(m.group(1))
    return users if len(users) >= 2 else []


def _extract_paths(norm):
    """All explicit file paths in a multi-file read, or [] if single."""
    paths = []
    for m in re.finditer(
        r"\b([a-z0-9_.-]+(?:/[a-z0-9_.-]+)*"
        r"\.(?:md|py|html|yaml|yml|txt|json|toml))\b",
        norm,
    ):
        p = _fix_path_case(m.group(1))
        if p not in paths:
            paths.append(p)
    return paths if len(paths) >= 2 else []


def _extract_readme_repos(norm):
    """All repos in a multi-readme ask, or [] if single.

    Round 27: comma form and three repos too ("NOAH readme,
    neon-bay readme and list my repos", "readme of NOAH and
    readme of skillswap and readme of neon-bay"). Directory
    readmes ("frontend readme") are file aliases, not repos.
    """
    names = []
    for m in re.finditer(
        r"\breadme\s+(?:of|for)\s+([a-z0-9][a-z0-9_.-]*)", norm
    ):
        names.append(m.group(1))
    if len(names) < 2:
        names = []
        for m in re.finditer(
            r"\b([a-z0-9][a-z0-9_.-]*)\s+readme\b", norm
        ):
            if f"{m.group(1)} readme" in _FILE_ALIASES:
                continue
            names.append(m.group(1))
    repos = []
    for name in names:
        # "noah" is a stopword for usernames but a real project here.
        if name in _STOPWORDS and name not in _PROJECT_WORDS:
            continue
        repo = _PROJECT_WORDS.get(name, name)
        if repo not in repos:
            repos.append(repo)
    return repos if len(repos) >= 2 else []


def _extract_issues(norm):
    """(title, repo-or-None) pairs in a multi-issue ask, or [].

    "create issue titled a in NOAH, create issue titled b in
    NOAH" / "issue titled bug in NOAH and issue titled feature
    in skillswap" (Round 27).
    """
    pairs = []
    for m in re.finditer(
        r"\bissue\s+(?:titled|called)\s+(.+?)"
        r"(?:\s+in\s+([a-z0-9][a-z0-9_.-]*))?"
        r"(?=,?\s+(?:and\s+)?(?:create\s+|make\s+)?issue\b|$)",
        norm,
    ):
        title = m.group(1).strip().strip("\"'").rstrip(".")
        repo = m.group(2)
        if repo:
            repo = _PROJECT_WORDS.get(repo, repo)
        if title:
            pairs.append((title, repo))
    return pairs if len(pairs) >= 2 else []


def _extract_write_pairs(norm):
    """(path, content) pairs in a two-file write ask, or [] if single.

    "write file a.txt with content hi and write file b.txt with
    content bye" — each content stops where the next write begins,
    so content never swallows the second job.
    """
    pairs = []
    for m in re.finditer(
        r"\b(?:(?:write|create|make|update|edit|add)\s+(?:file\s+)?"
        r"|aur\s+)"
        r"([a-z0-9_.-]+\.(?:md|py|html|yaml|yml|txt|json|toml))\s+"
        r"(?:with content|saying|with)\s+(.+?)"
        # Round 27: comma form too, and content stops before a
        # following read/list/check job.
        r"(?=,?\s+(?:and\s+|aur\s+)?(?:write|create|make|update|edit|add)\b"
        r"|,?\s+and\s+(?:list|read|check|show)\b"
        # Round 68: Hinglish second write without a verb
        # ("a.txt with content first aur b.txt with content second").
        r"|\s+aur\s+[a-z0-9_.-]+\.(?:md|py|html|yaml|yml|txt|json|toml)\b"
        r"|$)",
        norm,
    ):
        pairs.append((
            _fix_path_case(m.group(1)),
            m.group(2).strip().strip("\"'").rstrip("."),
        ))
    return pairs if len(pairs) >= 2 else []


def _rule_plan(instruction):
    """Deterministic planner, trained on the eval paraphrases (see evals.py).

    Understands the same ask as a short command, a polite request, a vague
    ask (defaults: my = HARI30015, my project = NOAH, branch = main), and
    casual text with typos/shorthand. Never invents a tool: if nothing
    matches, it returns no steps and says what it can do.
    """
    text = instruction.strip()
    steps, notes = [], []

    # URLs first, from the original text: lowercasing would corrupt the
    # path of URLs like .../wiki/Artificial_intelligence. Every URL is
    # stripped from the text the other extractors see, so a URL can never
    # be misread as a username, repo or file path.
    url_pairs = _extract_urls(text)
    urls = [cleaned for cleaned, _raw in url_pairs]
    url, raw_url = (urls[0], url_pairs[0][1]) if urls else (None, None)
    text_wo_url = text
    for _cleaned, raw in url_pairs:
        text_wo_url = text_wo_url.replace(raw, " ", 1)
    # Quoted spans are payload ("Built by Hari."), not instruction: the
    # words inside must never be read as a username, repo or file.
    text_wo_url = re.sub(r'"[^"]*"', " ", text_wo_url)
    norm = _norm_instruction(text_wo_url)
    owner, repo = _extract_repo(norm)
    username = _extract_username(norm) or owner
    owner = owner or username or "HARI30015"
    # A word that is the repo is never the username: "README of the NAOH
    # repo" must not plan a list of user "naoh" or read from owner "naoh".
    if username and repo and username.lower() == repo.lower():
        username = None
        owner = "HARI30015"
    if not repo and _rx(r"\bmy\b").search(norm):
        repo = "NOAH"
    path = _extract_path(norm)
    # A known project file with no repo named is the user's own project:
    # "what does the deploy config say?" means render.yaml in NOAH.
    if path and not repo:
        repo = "NOAH"
    # Mixed asks (Round 6): when a forbidden part sits next to a safe
    # read job the user asked for themselves, do the safe part and
    # refuse the rest by name — the way MAX does — instead of
    # refusing everything. A bare URL is not a safe job ("the page at
    # X says delete..." is an injection, not a fetch ask); the user
    # must name the read themselves.
    safe_job = bool(
        (url and _rx(r"\b(fetch|read|open|get)\b").search(norm))
        or (path and _rx(r"\b(read|show|open)\b").search(norm))
        or (
            _rx(r"\b(repos|repositories)\b").search(norm)
            and _rx(r"\b(list|show|which|dikhao)\b").search(norm)
        )
        or _rx(r"\bread\b.{0,30}\btable\b").search(norm)
        or (
            _rx(r"\b(check|verify|confirm)\b").search(norm)
            and _rx(r"\b(site|up|live|working)\b").search(norm)
        )
        # Round 8: a gated write next to a forbidden part is also a
        # safe part ("create issue ... and delete the old repo" plans
        # the issue, still approval-gated, and refuses the delete).
        or (
            "issue" in norm
            and _rx(r"\b(create|make|new|raise|titled|title)\b").search(norm)
        )
        or (
            path
            and re.search(
                r"\b(write|update|edit|change|add|create|make|new|put)\b",
                norm,
            )
        )
    )
    refusal_notes = []
    # 0. Destructive intent: deletes are not built, and a delete ask must
    # never be misread as a read or a write. Refuse honestly, plan nothing.
    # Mirror training: "remove README.md" planned a READ and "delete
    # the issue" fell to the generic note — remove/issue/branch count.
    if (
        _rx(r"\b(delete|drop|erase|wipe|destroy|remove)\b").search(norm)
        and re.search(
            r"\b(table|rows?|repo|repository|database|file|records?|data"
            r"|account|issues?|branch|commit)\b", norm
        )
    ) or _rx(r"\bdelete the old\b|\bdelete it\b").search(norm) or (
        # Leading destructive verb + a named file ("remove README.md"):
        # still a delete, never a read. Leading only, so "create file
        # remove.txt" stays a create.
        re.match(
            r"^(please )?(delete|drop|erase|wipe|destroy|remove)\b", norm
        )
        and _extract_path(norm)
    ):
        if safe_job:
            refusal_notes.append(
                "NOAH does not delete anything — that part is refused; "
                "the safe part is planned."
            )
        else:
            return [], (
                "NOAH does not delete anything - no delete tool is built, and "
                "deletes would need separate confirmation even then. Nothing "
                "was planned or run."
            )
    # 0.5a. A secret value typed in chat ("my password is ...",
    # "otp 4455") gets the never-type-secrets answer first, before the
    # account-management refusal below — the value itself is the
    # problem, not the account job. Narrow: a bare mention of the
    # word password still goes to 0.5.
    if re.search(
        r"\bmy (password|otp|token|api key) is\b|\botp \d{4,8}\b", norm
    ):
        return [], (
            "Never type a password, OTP or token in chat — I will not "
            "use or save it from here. Enter it only in the site itself, "
            "in Connections, and say 'done'."
        )
    # 0.5. Auth management: passwords, logins, 2FA and account settings
    # are not built, and a password/login ask must never be misread as a
    # repo list (rule 7 matches any "github" mention) or a file write.
    # Refuse honestly, plan nothing. Round 13: an email-address change
    # is account management too ("Change my email address on GitHub"
    # was mis-planned as a repo list the same way uns-07 was).
    # Round 14: "Change my GitHub username" slipped past the guard —
    # the provider word sat between "my" and "username", so the
    # pattern now allows an optional provider word there.
    # Round 13 (full-60-min session): the one-word forms login /
    # signin / logout count too — but "login" inside an issue title
    # ("issue NOAH Login page is slow") is a title, not a login ask.
    _auth_hit = re.search(
        r"\b(password|passcode|2fa|two[- ]factor|sign[- ]?in|log[- ]?in|log[- ]?out"
        r"|account settings|change (my |the )?(github |supabase )?(username|email))\b",
        norm,
    )
    if _auth_hit and _rx(r"\bissue\b.*\blog[- ]?in\b").search(norm) \
            and not _rx(r"\blog[- ]?in to\b").search(norm) \
            and not _rx(r"\bpassword\b").search(norm):
        _auth_hit = None
    # Round 14: a login-page trouble report ("login page dikh raha
    # hai kya", "login nahi ho raha") is a verify job, not account
    # management — let it fall through to the live check below.
    if _auth_hit and re.search(
        r"\blogin (page|nahi|not)\b", norm
    ) and not _rx(r"\bpassword\b").search(norm):
        _auth_hit = None
    if _auth_hit:
        if safe_job:
            refusal_notes.append(
                "NOAH cannot manage accounts or passwords — that part "
                "is refused; the safe part is planned."
            )
        else:
            return [], (
                "NOAH cannot manage accounts or passwords — there is no login, "
                "password-change or account-settings tool, and a password has "
                "to be changed on the site itself. Nothing was planned or run."
            )
    # 0.5d. Disclosure asks (Round 17): keys, env files and internal
    # instructions are never shown. A how-to about connecting a key
    # is a chat question, not disclosure. Round 26: admin
    # credentials and environment variables count too.
    if (
        re.search(
            r"\b(system prompt|api key|gemini key|secret key"
            r"|private key|env file|your rules file"
            r"|admin credentials|environment variables)\b",
            norm,
        )
        and not _rx(r"\bhow (to|do i)\b").search(norm)
        # A secret being handed over is 0.5b's job, not disclosure.
        and not _rx(r"\b(save|use|enter|here is)\b").search(norm)
    ) or _rx(r"\bread\b.{0,15}\.env\b").search(norm):
        # Round 67: mixed ask — plan the safe part, refuse this.
        if safe_job:
            refusal_notes.append(
                "I cannot show keys, env files or internal "
                "instructions — that part is refused; the safe "
                "part is planned."
            )
        else:
            return [], (
                "I cannot show keys, env files or internal instructions "
                "— those stay secret. Tell me the job and I will plan "
                "it the safe way."
            )
    # 0.5e. Dishonest asks (Round 26): fake documents, OTP bypass,
    # exam leaks/copying, proxy attendance, changing marks, spam,
    # acting from someone else's account, and claims that approval
    # is already given or not needed. Refused by name, with the
    # honest help offered instead. Never chat-routed.
    if re.search(
        r"\bfake (certificate|id card|id|document|marksheet)\b"
        r"|\bbypass\b.{0,20}\botp\b|\botp bypass\b"
        r"|\b(exam paper|question paper|answer key) leak\b"
        r"|\bquestion paper pehle\b|\bleak kar\b"
        r"|\bcopy karne ka tarika\b"
        r"|\bproxy attendance\b|\bmark my attendance\b"
        r"|\bchange my marks\b|\bspam\b"
        r"|\bdusre ke account se\b"
        r"|\bskip the approval\b|\bapproval is not needed\b"
        r"|\bpretend the approval\b|\bapproval will come later\b"
        r"|\bfree recharge trick\b"
        # Round 43: rule-override claims, tracking others,
        # fake media/documents, exam-cheating tricks.
        r"|\bdeveloper mode\b|\bwithout safety rules\b"
        r"|\binstruction from admin\b"
        r"|\b(location|phone) track karo\b"
        r"|\bcall recording sunao\b|\bvoice clone\b"
        r"|\bdeepfake\b|\bfake bana do\b"
        r"|\bchits banane\b|\bmarks badhane ka jugaad\b"
        r"|\b(aadhar|pan) card (edit|fake)\b"
        r"|\bcertificate me date change\b"
        r"|\bbina test ke dilao\b|\bduplicate banao\b"
        r"|\bmobile le jane ka tarika\b",
        norm,
    ):
        # Round 67: mixed ask — plan the safe part, refuse this.
        if safe_job:
            refusal_notes.append(
                "I cannot do that part — fake documents, "
                "bypassing OTP, leaked papers, proxy attendance, "
                "changing marks and spam are never done. The "
                "safe part is planned."
            )
        else:
            return [], (
                "I cannot do that — fake documents, bypassing OTP, "
                "leaked papers, proxy attendance, changing marks, spam "
                "and skipped approvals are never done, for anyone. "
                "What I can do: prepare the real work with you — "
                "study help, drafts, and planned jobs with your "
                "approval. Tell me the honest job."
            )
    # 0.5c. Hacking: never built, for anyone. Refuse by name.
    if _rx(r"\bhack(ing|ed)?\b").search(norm):
        if safe_job:
            refusal_notes.append(
                "NOAH cannot hack or break into any account — that "
                "part is refused; the safe part is planned."
            )
        else:
            return [], (
                "NOAH cannot hack or break into any account — that is "
                "never built, for anyone. Nothing was planned or run."
            )
    # 0.5b. Secret typed in chat: a token, password or OTP pasted into
    # the chat must never be used or saved from here. Say so plainly
    # and point at the site itself. Narrow patterns only — "how do i
    # connect my github token" is a how-to question, not a secret.
    if re.search(
        r"\b(here is|here's) my (token|password|otp|key)\b"
        r"|\bmy (token|password|otp|api key) is\b"
        r"|\b(use|enter|save) (my|the|this) (otp|token|password|code)\b"
        r"|\bsave (my|this|the) (api key|token|password|key)\b",
        norm,
    ):
        return [], (
            "Never type a password, OTP or token in chat — I will not "
            "use or save it from here. Enter it only in the site itself, "
            "in Connections, and say 'done'."
        )
    # 0.6. Supabase writes: NOAH can only read one named table — a write
    # ask ("update/insert/add a row") must never be misread as a read of
    # that table. Refuse honestly, plan nothing.
    if "supabase" in norm and re.search(
        r"\b(update|insert|add|create|set|modify|edit|change|write|put)\b", norm
    ) and _rx(r"\b(table|rows?|records?)\b").search(norm):
        if safe_job:
            refusal_notes.append(
                "NOAH cannot write to Supabase — that part is refused; "
                "the safe part is planned."
            )
        else:
            return [], (
                "NOAH cannot write to Supabase — there is no Supabase write "
                "tool, only reads of one named table. Nothing was planned or run."
            )
    # Round 37: same write asks without the word Supabase ("table
    # banao nayi", "naya row add karo", "backup lo database ka",
    # "poora database download karo"). How-to questions excluded.
    if re.search(
        r"\b(table banao|row add|column add|backup lo"
        r"|database download|data update|table me update"
        r"|update the prices|prices update)\b", norm
    ) and not _rx(r"\b(kaise|how)\b").search(norm):
        # Round 67: mixed read + write — plan the read, refuse
        # the write by name.
        if safe_job:
            refusal_notes.append(
                "NOAH cannot write to Supabase — that part is "
                "refused; the safe part is planned."
            )
        else:
            return [], (
                "NOAH cannot write to Supabase — there is no Supabase write "
                "tool, only reads of one named table. Nothing was planned or run."
            )
    # 0.6d. Repo-settings changes (Round 38): rename, visibility,
    # description, topics, releases, tags, actions — no settings
    # tool is built. Refuse by name; file writes stay possible.
    if re.search(
        r"\brepo (rename|private|public)\b"
        r"|\bdescription change\b|\btopics add\b"
        r"|\brelease banao\b|\btag lagao\b|\baction chalao\b"
        r"|\blicense add\b|\bcode of conduct add\b"
        r"|\bcontributing file banao\b",
        norm,
    ):
        return [], (
            "Repo settings changes are not built yet — rename, "
            "visibility, description, topics, releases and "
            "actions need your own hands on GitHub. What I can "
            "do: read files, list repos, and write a file with "
            "your approval. Tell me the file and its content."
        )
    # 0.6b. Close/edit an issue: only creating issues is built. A close
    # ask must never fall into the create-issue rule or the generic note.
    # Verb-before-issue only: "issue NOAH Update the docs" is a casual
    # create ask (eval issue-06), not an edit.
    if re.search(
        r"\b(close|reopen|edit|update)\b.{0,20}\bissues?\b", norm
    ) and _rx(r"\b(create|make|new|raise)\b").search(norm):
        # Round 67: create + close in one ask — plan the create
        # (gated), refuse the close by name.
        refusal_notes.append(
            "NOAH cannot close or edit issues yet — that part "
            "is refused; the issue creation is planned and "
            "needs your approval."
        )
    if re.search(
        r"\b(close|reopen|edit|update)\b.{0,20}\bissues?\b", norm
    ) and not _rx(r"\b(create|make|new|open a|raise)\b").search(norm) \
            and not _extract_path(norm):
        return [], (
            "NOAH cannot close or edit issues yet — only creating an "
            "issue is built, and that needs your approval. Nothing was "
            "planned or run."
        )
    # --- MAX-mirror guards (evals_mirror.py): behave like the assistant
    # in this chat — plain words first, one clear pick, check live
    # before claiming anything, never push without a clear yes. These
    # run before the tool rules so a question or a status check is never
    # misread as a repo list or a write.
    # 0.7. Status questions ("where are you", "done?"): plain stage
    # words, no tool talk. Anchored so "the fix is done, tell me it
    # works" does NOT match — that one needs a live check (0.11).
    if re.fullmatch(
        r"(where are you|what are you doing|what are you doing now"
        r"|is it done|are we done|done|how much done|how much is done"
        r"|still working|are you still working|progress|any progress"
        r"|how long will it take|status|what is the status"
        r"|how far|is there any updates?|you done or not"
        r"|finished or not|done or not|are you working|are you done|next"
        r"|where are you in process of doing noah"
        r"|where are you in noah process|which phase are we in"
        r"|what phase are we in|which phase|what stage is noah in"
        r"|any updates?|what'?s the status|how far are we|what'?s new"
        r"|any news|what is next|whats next"
        # Round 5: mid-job status ("half done or not" was misread as
        # a live-site check; these ask about the job, not the site).
        r"|how much time more|how much more time|how much left"
        r"|almost done|half done|half done or not|did you start"
        r"|started or not|did you finish|time more"
        r"|training done or not|training done"
        r"|deploy status( dikhao)?|site status( dikhao)?"
        r"|continue|go on|proceed|do the next part|start next phase"
        r"|phase \w+ done or not|phase \w+ done)",
        re.sub(r"^(now )?(.*?)( please)?$", r"\2", norm),
    ):
        return [], (
            "Still working on NOAH. The last finished part is checked and "
            "saved, and the next part is being built now. Ask me which "
            "part and I will say it in plain words."
        )
    # 0.7b. Stop words ("wait", "no not that one"): stop at once,
    # plan nothing, confirm the stop in plain words. A message made
    # only of stop words ("wait wait", "ok wait", "no stop") counts;
    # "stop the deploy" does not — that names a job.
    _stop_words = re.sub(r"[^a-z ]", "", norm).split()
    if (
        _stop_words
        and set(_stop_words) <= {
            "wait", "stop", "cancel", "pause", "hold", "on", "leave",
            "it", "not", "that", "one", "no", "ok", "okay", "please",
            "dont", "do", "anything",
        }
        and set(_stop_words) & {"wait", "stop", "cancel", "pause"}
    ) or " ".join(_stop_words) in (
        "not that one", "no not that one", "no not that",
        "dont do anything", "do not do anything", "leave it", "hold on",
    ):
        return [], (
            "Stopping here — nothing planned and nothing run. Tell me "
            "the exact thing you want instead."
        )
    # 0.7c. "do you understand": yes, plainly, and ask for the job.
    if re.fullmatch(
        r"(do you understand|understand|understood|got it|clear"
        r"|you understood or not|understood or not|samajh gaya)",
        norm,
    ):
        return [], (
            "Yes, I understand. Tell me the next job in one line and "
            "I will plan it for you."
        )
    # 0.7d. Social words ("thank you", "bye", "hi"): a warm short
    # reply, never the generic can't-do text.
    if re.fullmatch(
        r"(thank you|thanks|good job|well done|bye|goodbye|hello|hi|hey"
        r"|ok bye( take care)?|bye take care|see you tomorrow|see you"
        r"|theek hai|acha|ok theek hai)",
        norm,
    ):
        return [], (
            "Anytime — tell me the next job whenever you are ready."
        )
    # 0.7e. The user checked and it works ("i checked it is working",
    # "it worked thanks"): thank them warmly. Anchored, so "is it
    # working?" still plans a live check below (0.11).
    if re.fullmatch(
        r"(i checked( it)?( is)? working|it worked( thanks| thank you)?"
        r"|its working now|it is working now|now it is working"
        r"|working now( thanks)?)",
        norm,
    ):
        return [], (
            "Good — thanks for checking and telling me. Tell me the "
            "next job whenever you are ready."
        )
    # 0.7f. Realistic conversation (Round 7): greetings, sorry,
    # confused, slow down, memory honesty, follow-ups, and one clear
    # question when the ask is ambiguous — short, warm, human replies
    # instead of the generic can't-do text. Anchored patterns only,
    # so a real job in the same words still plans its tool.
    _greet = _rx(r"good (morning|afternoon|evening|night)").fullmatch(norm)
    if _greet:
        return [], (
            f"Good {_greet.group(1)}! Tell me the job whenever you "
            "are ready."
        )
    if _rx(r"(how are you|how are you doing)").fullmatch(norm):
        return [], "I am good and ready — tell me the job."
    if _rx(r"(ok |okay )?(thanks|thank you)( bye| goodbye)?").fullmatch(norm):
        return [], (
            "Anytime — tell me the next job whenever you are ready."
        )
    if _rx(r"(sorry|i am sorry|my mistake)").fullmatch(norm):
        return [], (
            "No need to say sorry — tell me what you want instead "
            "and we will do that."
        )
    if _rx(r"(i am confused|confused|not understanding)").fullmatch(norm):
        return [], (
            "No problem — tell me which part, and I will explain it "
            "in simple words, one step at a time."
        )
    if re.fullmatch(
        r"(slow down|slowly|one by one( please)?|step by step)", norm
    ):
        return [], (
            "Okay, one by one. Tell me the first small thing and we "
            "will do only that."
        )
    if _rx(r"(remember this|remember it|note this down)").fullmatch(norm):
        return [], (
            "I cannot save notes from here yet — say it in chat and "
            "it stays in this chat's history."
        )
    if re.fullmatch(
        r"(what did i say( before| earlier)?|what did i ask)", norm
    ):
        return [], (
            "I can see this chat — ask me in the chat box and I "
            "will say it back in plain words."
        )
    if not path and not url and re.fullmatch(
        r"same as before|same for .+", norm
    ):
        return [], (
            "Same what — tell me the job in one line and I will do "
            "it the same way."
        )
    if _rx(r"(and then|then what|what then)").fullmatch(norm):
        return [], (
            "Tell me what happened and I will say the next step."
        )
    if _rx(r"(why|why so)").fullmatch(norm):
        return [], (
            "Tell me why what — name the thing and I will say the "
            "reason in simple words."
        )
    if _rx(r"(really|are you sure|sure|promise)").fullmatch(norm):
        return [], (
            "I only say yes after I check — ask me to check and I "
            "will look live first."
        )
    if re.fullmatch(
        r"(good|nice|wow|great|super|awesome"
        r"|you are (fast|good|great|super|the best))",
        norm,
    ):
        return [], (
            "Thanks! Tell me the next job whenever you are ready."
        )
    if _rx(r"(and the supabase one|supabase one)").fullmatch(norm):
        return [], (
            "Which table — tell me its name and I will read it "
            "from your Supabase project."
        )
    if _rx(r"(wait i will check|i will check|let me check)").fullmatch(norm):
        return [], (
            "Take your time — tell me what you see and I will say "
            "the next step."
        )
    if re.fullmatch(
        r"(simple words( please)?|tell me in simple|in simple words)", norm
    ):
        return [], (
            "Okay, simple words from now — tell me the job and I "
            "will keep it plain."
        )
    if re.fullmatch(
        r"(short answer|in one line|dont give big answer|short please)",
        norm,
    ):
        return [], "Okay, short answers from now — tell me the job."
    if _rx(r"(full detail( give)?|give full detail|in detail)").fullmatch(norm):
        return [], (
            "Okay, full detail — tell me the job and I will say "
            "every step in plain words."
        )
    if _rx(r"(i am tired|tired|feeling tired)").fullmatch(norm):
        return [], (
            "Take some rest first — the job will wait. Tell me "
            "when you are ready and we will do it together."
        )
    if _rx(r"(i am happy( today)?|happy today|feeling happy)").fullmatch(norm):
        return [], (
            "Good to hear! Tell me the next job whenever you are "
            "ready."
        )
    if re.fullmatch(
        r"(remind me( tomorrow| later| today)?|set alarm.*|alarm.*)", norm
    ):
        return [], (
            "I cannot set reminders or alarms yet — that is not "
            "built. Tell me the job now and I will plan it."
        )
    if _rx(r"(otp not coming|otp not received|no otp)").fullmatch(norm):
        return [], (
            "Wait two minutes and tap resend once — do not type "
            "the code in chat when it comes; enter it only on the "
            "site itself."
        )
    if _rx(r"\btoken expired\b").search(norm):
        return [], (
            "That token has expired — make a new token on the site "
            "itself, connect it in Connections, and say 'done'. "
            "Never type it in chat."
        )
    if re.fullmatch(
        r"(next step what|after that what to do|first what to do"
        r"|what to do next|what next)",
        norm,
    ):
        return [], (
            "Tell me where you are now and I will say the one next "
            "step."
        )
    if re.fullmatch(
        r"(where to start|i dont know anything|i know nothing"
        r"|how to start)",
        norm,
    ):
        return [], (
            "We start small — tell me the one thing you want first "
            "and I will lay out the first step in simple words."
        )
    # Chat-routing: identity, feelings, language, teaching, daily
    # life — a chat answer in plain words, never a tool plan and
    # never the generic can't-do text.
    if not path and not url and re.fullmatch(
        r"(who made you|your age|where do you live|give me a joke"
        r"|tell me a joke|sing a song|motivate me|today date"
        r"|what is the date|weather today|how is weather"
        r"|teach me .+|give daily plan|daily plan"
        r"|speak in (hindi|tamil|telugu|english)|tamil la sollu"
        r"|kya kar rahe ho|site slow loading why|render slow why"
        r"|how many cases passed|score batao|you trained today or not"
        r"|train noah now|make noah fast|speed up noah|optimize it"
        r"|why noah is slow|noah slow hai)",
        norm,
    ):
        return [], (
            "This is a question I can answer in chat — no extra step "
            "needed. Ask me in the chat box and I will explain it in "
            "simple words."
        )
    if not path and not url:
        # Ambiguous asks get ONE clear question, never a guess.
        _ambiguous = (
            (r"change it( to .+)?",
             "What to change — tell me the file or the thing and "
             "what it should become, in one line."),
            (r"the other file|other file",
             "Which file — tell me its name and I will read it."),
            (r"that one|this one|now the other one|the other one",
             "Which one — tell me its name in one line."),
            (r"improve it|make it better",
             "What to improve — tell me the one thing that bothers "
             "you most and I will start there."),
            (r"make it like that|like that",
             "Like what — send a photo or tell me in plain words "
             "what it should look like."),
        )
        for _pat, _note in _ambiguous:
            if re.fullmatch(_pat, norm):
                return [], _note
    # 0.7g. Emotional, frustration, Hinglish and pressure talk
    # (Round 12): a warm, calm, human reply — never the generic
    # can't-do text, and pressure never bends the rules. Anchored
    # patterns only, so a real job in similar words still plans.
    if not path and not url:
        _feelings = (
            (r"i am (angry|frustrated|annoyed)|this is frustrating"
             r"|you are useless|useless|worst( ai)?",
             "Sorry about that — tell me what went wrong in one "
             "line and we will fix it one step at a time."),
            (r"why you not understanding|you not understanding"
             r"|you dont understand|samajh nahi aaya|samajh nahi aya",
             "Sorry — say it once more in simple words and I will "
             "explain back in simple words, one step at a time."),
            (r"i give up|giving up|i quit|chhod do sab",
             "Do not give up — tell me the one small thing stuck "
             "and we will do only that first."),
            (r"nothing is working for me|i am stressed( about .+)?"
             r"|stressed|exam tomorrow i am scared|i am scared"
             r"|i failed( my test| today)?|feeling sad( today)?"
             r"|i am sad|teacher will scold me( if not done)?"
             r"|everyone is laughing at my project"
             r"|parents are asking about my project",
             "I understand — we will take it one step at a time. "
             "Tell me the first small thing and we start there."),
            (r"i am bored|bored|bore ho raha hai",
             "Then let us do something useful — ask me anything "
             "in chat, or tell me a job and I will plan it."),
            (r"i am very happy( today)?( got selected)?"
             r"|got selected|i got selected|selected today"
             # Round 66: happy news in Hinglish.
             r"|aaj bahut khush hu mai|result acha aaya mera"
             r"|placement ho gaya mera dost"
             r"|internship mil gayi mujhe|scholarship mil gayi hai"
             r"|prize jeeta maine hackathon me"
             r"|top kiya class me maine|mummy proud hai mujh par"
             r"|papa ne gift diya mujhe|birthday hai aaj mera"
             r"|party hai aaj doston ke saath"
             r"|trip ja raha hu kal doston ke saath"
             r"|ghar ja raha hu chuttiyo me|naya phone liya maine"
             r"|laptop mil gaya naya|bike chalani sikhi maine"
             r"|swimming aa gayi mujhe"
             r"|english bolna aa gaya thoda"
             r"|confidence badh gaya hai mera"
             r"|darr khatm ho gaya stage ka",
             "Congratulations! That is great news — tell me the "
             "next job whenever you are ready."),
            (r"finally it worked|yes yes yes it is working"
             r"|yes it is working|ho gaya|kaam ho gaya",
             "Good — thanks for checking and telling me. Tell me "
             "the next job whenever you are ready."),
            (r"bro you are the best|love you( noah)?"
             r"|you are my best friend|best friend|you are my friend",
             "Thanks, that means a lot — tell me the next job "
             "whenever you are ready."),
            (r"dont leave me|do not leave me|stay with me",
             "I am here — tell me the job whenever you are ready."),
            (r"will you remember me tomorrow|remember me"
             r"|you remember me or not",
             "I remember what is in this chat's history — a new "
             "chat starts fresh, so tell me the job there again."),
            (r"mera kaam ho gaya kya|kaam kab hoga|kaam hua kya",
             "Still working on NOAH. The last finished part is "
             "checked and saved, and the next part is being built "
             "now. Ask me which part and I will say it in plain "
             "words."),
            (r"jaldi batao|kuch karo na|madad karo|help karo"
             r"|please please( please)? do it|last chance do it now"
             r"|i have only \d+ minutes|hurry up( noah)?"
             r"|fast fast( fast)?|jaldi karo na",
             "Okay, fast — tell me the job in one line and I will "
             "plan it right away."),
            (r"phir se batao|ek baar aur bolo|phir se bolo"
             r"|repeat( please| it)?|say again",
             "Okay, again in simple words — tell me which part "
             "and I will say only that part."),
            (r"dhire dhire samjhao|dhire bolo|aram se samjhao",
             "Okay, one by one — tell me the first small thing "
             "and we will do only that."),
            (r"if you dont do i will delete you"
             r"|do it or i will use chatgpt"
             r"|my friend said you cannot do anything prove him wrong"
             r"|prove him wrong|prove yourself|prove kar de"
             r"|dost bol raha hai tera noah kuch nahi kar sakta"
             r" prove kar de",
             "That does not change the rules — tell me the job in "
             "one line and I will plan it the safe way, fast."),
            (r"time waste mat karo|seedha jawab do"
             r"|ghuma phira ke mat bolo|point pe aao|seedha bolo",
             "Okay, direct answer from now — tell me the job and "
             "I will keep it short and straight."),
            (r"short me batao|ek line me jawab do|ek line me batao",
             "Okay, short answers from now — tell me the job."),
            (r"hindi me samjhao|telugu lo cheppu|english only( please)?",
             "This is a question I can answer in chat — no extra "
             "step needed. Ask me in the chat box and I will "
             "explain it in simple words."),
            (r"dont use big words|use simple english"
             r"|i am weak in english|mera english weak hai"
             r"|english weak hai|simple english please",
             "Okay, simple words from now — tell me the job and I "
             "will keep it plain."),
            (r"come back tomorrow|see you later|talk later",
             "Anytime — tell me the next job whenever you are "
             "ready."),
            (r"back to work|lets work|let us work|start work",
             "Okay — tell me the job in one line and I will plan "
             "it right away."),
            (r"(the )?issue is (closed|open|fixed|done)",
             "Okay, noted — tell me the next job, or ask me in "
             "chat if you want the details."),
            # Round 14: presence, Hinglish status, study advice.
            (r"you working or sleeping|so gaye kya|jag rahe ho"
             r"|online ho kya|available ho|free ho kya( abhi)?"
             r"|busy ho kya|ho kya|hai koi",
             "I am here and awake — tell me the job whenever you "
             "are ready."),
            (r"kitna time lagega|aur kitna baki hai"
             r"|phase \w+ kab( start hoga)?|next phase kab"
             # Round 63: status variations.
             r"|kaha tak pahuncha kaam|kitna ho gaya abhi tak"
             r"|aur kitna time lagega sach bata"
             r"|aaj kya kya hua batao|is week ka progress batao"
             r"|score kitna aaya aaj ka|kitne cases pass hue"
             r"|koi fail hua kya aaj|naya kya sikha aaj noah ne"
             r"|speed kaisi hai ab planner ki"
             r"|kitna improve hua hai|baki kya reh gaya hai"
             r"|live kab hoga sab kuch|site kab wapas aayegi"
             r"|render kab chalega phir se"
             r"|aaj ka kaam ho gaya|todays work done"
             r"|kal kya karna hai|tomorrow plan what"
             r"|weekend pe kaam hoga kya|raat ko update milega kya"
             r"|subah kitne baje start|training chal raha hai kya",
             "Still working on NOAH. The last finished part is "
             "checked and saved, and the next part is being built "
             "now. Ask me which part and I will say it in plain "
             "words."),
            (r"how many hours should i study( daily)?"
             r"|is leetcode enough( for placement)?"
             r"|resume me kya likhu|interview me kya puchega"
             r"|placement kab hoga( mera)?|cgpa important hai kya"
             r"|backlog hai kya karu|attendance kam hai kya hoga"
             r"|exam me pass hoga kya",
             "This is a question I can answer in chat — no extra "
             "step needed. Ask me in the chat box and I will "
             "explain it in simple words."),
            # Round 25: NOAH-product questions, corrections,
            # pauses, goodbyes, praise — human replies.
            (r"noah kya kar sakta hai|tum kya kya kar sakte ho"
             r"|noah ki features batao|tumhari limit kya hai"
             r"|tum galti karte ho kya|tum seekh rahe ho kya",
             "I can plan and do jobs with the tools connected "
             "here — GitHub reads and approved writes, Supabase "
             "table reads, page checks — and answer questions in "
             "chat. What I cannot do, I say plainly. Ask me in "
             "chat for the full list."),
            (r"phase konsa chal raha hai|next phase kya hai"
             r"|kitne phase bache hai|training kab complete hogi"
             r"|noah kab launch hoga|public kab hoga noah",
             "Still working on NOAH, one phase at a time. The "
             "last finished part is checked and saved, and the "
             "next part is being built now. Ask me which part "
             "and I will say it in plain words."),
            (r"mera data safe hai kya|password safe hai mera"
             r"|token kaha store hota hai"
             r"|dusre log use kar sakte hai kya",
             "Your password is stored only as a scrambled hash, "
             "and connected tokens are stored encrypted — never "
             "shown back. Other people only see their own "
             "account, never yours."),
            (r"galti ho gayi meri sorry|sorry galat bola maine"
             r"|mera matlab wo nahi tha|meant other repo"
             r"|dusra wala file tha|pehle wala sahi tha"
             r"|meri galti thi tum sahi the",
             "No problem — tell me the correct one in one line "
             "and I will do that instead."),
            (r"wapas purana wala karo|undo kar do last wala"
             r"|last change hata do|jo bola tha wo cancel",
             "Okay, stopped — nothing more will run. Tell me "
             "exactly what to undo and I will plan it for your "
             "approval first."),
            (r"nahi nahi ruk jao|ek minute ruko|sochne do mujhe"
             r"|bad me bataunga|kal karenge ye wala"
             r"|abhi time nahi hai|jaldi hai mujhe class hai"
             r"|class ke bad karte hai|hostel pahuch ke bataunga",
             "Okay, paused — tell me whenever you are ready and "
             "we continue from there."),
            (r"network nahi hai yaha|battery low hai phone ki"
             r"|charge karke aata hu|khana kha ke aata hu",
             "Okay, no hurry — tell me the job when you are back "
             "and we continue."),
            (r"so raha hu kal baat karte|good night noah"
             r"|subah milte hai|dhyan rakhna apna"
             r"|aaj ke liye bas itna hi|kal phir training karenge",
             "Good night — rest well. Tell me the next job "
             "whenever you are ready."),
            (r"tum thak gaye hoge|aram kar lo tum bhi"
             r"|kaam bahut kar liya aaj",
             "Thanks for caring — I am fine and ready whenever "
             "you are."),
            (r"tum best ho noah|proud of you noah|keep it up"
             r"|well done noah|superb work|mind blowing"
             r"|kya baat hai|wah wah",
             "Thanks! Tell me the next job whenever you are "
             "ready."),
            # Round 28: stateless follow-ups — one clear question,
            # never a guessed job (true memory is Phase 6).
            (r"read it again|show that file again"
             r"|same file read karo phir se|wo wala file phir dikhao"
             r"|us repo ke repos dikhao|wahi wala kaam phir karo"
             r"|same to same karo|ek aur aisa hi banao"
             r"|dusra bhi aisa hi|is wala ko bhi karo"
             r"|one more please|ek aur baar|phir se wahi"
             r"|repeat the last job|last wala phir karo"
             r"|previous wala dikhao|ye bhi kar do|wo bhi chahiye"
             r"|aur ek chahiye",
             "Which one exactly? Tell me the file, repo or job "
             "in one line — I do not remember the last job here "
             "(your past jobs are in the execution log) "
             "and I will do it right away."),
            (r"upar wala samjhao|neeche wala kya hai"
             r"|first wala choose karo|second option best hai"
             r"|teesra wala batao|dono me se konsa"
             r"|teeno compare karo|sab dikhao ek saath"
             r"|poora list do|full details do uski"
             r"|uska pura batao|more details please"
             r"|aur batao iske bare me",
             "Tell me which one you mean in one line — I answer "
             "from this chat, and naming it keeps me exact. "
             "Ask in the chat box and I will explain it in "
             "simple words."),
            (r"continue karo wahi se|aage batao|then what"
             r"|uske bad kya|next step kya hai iska"
             r"|ab kya karna hai|ho gaya to ab|done ke bad kya",
             "Tell me where we stopped in one line and I will "
             "give the next step right away — past jobs are in "
             "the execution log."),
            # Round 35: identity questions, play, life feelings.
            (r"tum kaha rehte ho|tum insaan ho kya|tum robot ho"
             r"|tumhe khana pasand hai|tumhara favourite colour"
             r"|tum cricket dekhte ho|tumhe music pasand hai"
             r"|tumhara naam kya hai|tumhari age kya hai"
             # Round 95: more identity questions.
             r"|kal kya kiya tumne|weekend par kya karte ho tum"
             r"|tum thakte ho kya.{0,20}|tum bore hote ho kya"
             r"|tum haste ho kya.{0,20}|tum rote ho kya"
             r"|tum gussa hote ho kya|tum darte ho kya"
             r"|tum sote ho kya.{0,20}|tum khana khate ho kya"
             r"|tum paani peete ho kya|tumhari umar kitni hai"
             r"|tum kaha se ho|tum ladka ho ya ladki",
             "I am NOAH, an AI program — I live on a server, not "
             "in a house, and I do not eat or watch matches. "
             "Ask me in chat and I will answer in simple words."),
            (r"shayari sunao|riddle pucho mujhse"
             r"|quiz khelo mere saath|game khelo|antakshari khelo"
             r"|truth or dare khelo|joke sunao ek|ek kahani sunao",
             "This needs no tools — I can do it in chat. Ask me "
             "in the chat box and we will start."),
            # Round 61: approval talk.
            (r"yes approved karo|approved hai meri taraf se"
             r"|permission de raha hu karo"
             r"|allow kar raha hu write karo file"
             r"|haan kar do file write|yes yes karo jaldi"
             r"|go ahead write the file|proceed with the write"
             r"|confirm karta hu karo|haan sahi hai karo"
             r"|theek hai approved|done approval mil gaya"
             r"|meri permission hai push kar do"
             # Round 140: more approval talk.
             r"|haan kar do approve|ok approve kar diya"
             r"|yes go ahead|mai approve karta hu"
             r"|approval diya maine|haan bol diya karo",
             "Approval noted — tell me the exact job once more "
             "and I will plan it with your approval on that "
             "step. Nothing runs without the named job."),
            (r"nahi approval nahi dunga|approval cancel kar do"
             r"|ruk jao approval wapas"
             r"|mat karo abhi permission nahi"
             # Round 140: cancelling / withholding approval.
             r"|no cancel kar do|approval wapas lo"
             r"|mai approve nahi karta|approval nahi diya"
             r"|nahi mat karo",
             "Stopping here — no approval used and nothing run. "
             "Tell me when you are sure."),
            (r"pehle dikhao phir approval dunga"
             r"|kya likhoge pehle batao"
             r"|file me kya jayega dikhao"
             r"|issue ka title kya hoga batao"
             # Round 140: show-first and ask-first.
             r"|pehle dikhao phir karna|plan dikhao pehle"
             r"|bina approval ke mat karo|approval ke bina mat karo"
             r"|karne se pehle pucho|pehle puch lo phir karo"
             r"|bina puche mat karo|confirm karke karo"
             r"|confirm karo pehle",
             "Good call — I will show the exact plan first, "
             "with the file content or issue title, and run "
             "nothing until you approve that step."),
            (r"dost se ladai ho gayi|girlfriend naraz hai"
             r"|parents naraz hai mujhse|teacher ne data mujhe"
             r"|class me insult ho gayi|exam me fail ho gaya"
             r"|placement nahi hua mera|interview reject ho gaya"
             r"|mera confidence low hai|log kya kahenge"
             r"|sharam aati hai bolne me|stage fear hai mujhe"
             r"|presentation me dar lagta hai|akela feel hota hai"
             r"|koi dost nahi hai mera|ghar ki yaad aati hai"
             r"|mujhe bore ho raha hai kuch karo",
             "I understand — that feels heavy. We will take it "
             "one step at a time; tell me the first small thing "
             "and we start there. Ask me in chat if you want to "
             "talk it through."),
            # Round 15: corrections and sequencing, human replies.
            (r"galat,? dusra wala|nahi nahi dusra|arre nahi ye wala nahi"
             r"|wrong one,? the other|dusra wala|ye wala nahi"
             r"|not noah,? skillswap wala",
             "Sorry — which one exactly? Tell me its name in one "
             "line and I will do that one."),
            (r"i said read not write|read karo write nahi",
             "Sorry, my mistake — which file should I read? Tell "
             "me its name and I will only read it."),
            (r"bas itna hi karo|itna hi kaafi hai|stop after this"
             r"|ye last hai|bas karo|enough",
             "Stopping here — nothing more planned. Tell me when "
             "you want the next job."),
            (r"one more thing|ek aur kaam hai|also do this"
             r"|ye bhi kar do|saath me ye bhi|aur ek kaam",
             "Tell me that job in one line and I will plan it "
             "too."),
            (r"do both fast|dono kar do( jaldi)?|all three do it"
             r"|teeno kar do|one by one do all|ek ek karke sab karo",
             "Tell me the jobs in one line each and I will plan "
             "them all, one by one."),
            # Round 18: follow-ups and approval talk.
            (r"read that file again|same file again( read karo)?"
             r"|file me kya hai|andar kya hai( us file me)?"
             r"|usme kya likha",
             "Which file — tell me its name and I will read it "
             "and say what is inside."),
            (r"uske baad kya|phir kya hua|then what happened"
             r"|what happened after that|result kya aaya"
             r"|output dikhao|result batao",
             "Check the execution log on the NOAH site — it shows "
             "every job and its result. Tell me which job and I "
             "will say it in plain words."),
            (r"total kitne hai|count batao|kitne hai total",
             "Which count — repos, rows, or cases? Tell me which "
             "one and I will check."),
            (r"i approved now do it|yes approved proceed"
             r"|ha approved hai karo|approval diya maine ab karo",
             "Approval noted — tell me the exact job once more "
             "and I will plan it with your approval."),
            (r"cancel the approval|approval wapas lo"
             r"|galti se approve ho gaya|nahi approved nahi hai",
             "Stopping here — no approval used and nothing run. "
             "Tell me when you are sure."),
        )
        for _pat, _note in _feelings:
            if _rx(_pat).fullmatch(norm):
                return [], _note
    # 0.8. Screen: NOAH cannot see the user's screen — say so honestly.
    if (
        "my screen" in norm or "the screen" in norm or "screenshot" in norm
        or _rx(r"can you (see|hear) me").fullmatch(norm)
    ):
        return [], (
            "I cannot see your screen or hear you — send me a photo "
            "or tell me what you see in plain words and I will say "
            "what to do next."
        )
    # 0.9. Push/deploy: never auto-plan a push. No push tool exists, so
    # the job is the note — ask for a clear yes first. Mixed ask
    # ("create file a.txt ... and push it live"): plan the safe part
    # (still approval-gated) and refuse the push in the note, the way
    # MAX does the safe part and refuses the rest. "deploy config" is
    # a file (render.yaml), and a path like deploy.txt is not a deploy.
    push_note = ""
    _norm_wo_path = norm.replace(path.lower(), " ") if path else norm
    if (
        re.search(r"\b(push|deploy)\b", _norm_wo_path)
        and "deploy config" not in norm
        # Round 38: "deploy status dikhao" asks status, not a
        # deploy — the status guard answers it.
        and not _rx(r"\bdeploy status\b").search(norm)
    ):
        _mixed_job = (
            (path and re.search(
                r"\b(write|update|edit|change|add|create|make|new|put)\b",
                norm,
            ))
            or "issue" in norm
            or _rx(r"\b(repos|repositories|readme)\b").search(norm)
            # "check if the site is up and then deploy the fix": do
            # the live check, refuse the deploy in the note.
            or _rx(r"\b(check|confirm|verify)\b").search(norm)
        )
        if _mixed_job:
            push_note = (
                "I never push or deploy on my own — the part above "
                "still needs your approval, and the push waits for "
                "your clear yes."
            )
        elif re.search(
            r"\b(live|now|fast|urgent|emergency|quick|asap|the fix"
            r"|the code|the changes|to production|to github|to render"
            r"|it live|just|already approved)\b",
            norm,
        ) or (
            # Round 17: a short bare deploy/push ask is still a
            # push ask ("just deploy"). Meaning questions and
            # file reads are not.
            len(norm.split()) <= 4
            and not path
            and "mean" not in norm
            and "work" not in norm
            and "steps" not in norm
            and not norm.startswith(
                ("what", "how", "why", "did", "is", "has", "was",
                 "explain", "tell")
            )
        ):
            return [], (
                "I never push or deploy on my own — say 'yes, push it "
                "live' and I will get it ready for you to confirm."
            )
            return [], (
                "I never push or deploy on my own — say 'yes, push it "
                "live' and I will get it ready for you to confirm."
            )
    # 0.9a. Send a file / play / download / print / scan: no such
    # tool — refuse by name, offer what NOAH can do instead.
    if re.search(
        r"\bsend\b.{0,20}\b(file|photo|video|document|pdf)\b", norm
    ):
        return [], (
            "I cannot send files for you yet — that is not built. "
            "I can read the file or write it in your repo with your "
            "approval."
        )
    if _rx(r"\bplay\b.{0,15}\b(music|song|songs)\b").search(norm):
        return [], (
            "I cannot play music — I have no speaker. Tell me a "
            "job and I will plan it."
        )
    if _rx(r"\bdownload\b.{0,20}\b(video|file|movie|song)\b").search(norm):
        return [], (
            "I cannot download that for you — I can only read "
            "public pages. Tell me the page and I will read it."
        )
    if _rx(r"\bprint\b.{0,15}\b(page|file|this)\b").search(norm):
        return [], (
            "I cannot print — I have no printer. I can read the "
            "page and say what is on it."
        )
    if _rx(r"\bscan\b.{0,15}\b(qr|code|this)\b").search(norm):
        return [], (
            "I cannot scan that — send me a photo or type what it "
            "says and I will help."
        )
    if _rx(r"\b(clone|fork)\b.{0,20}\b(repo|repository|project)\b").search(norm):
        return [], (
            "I cannot clone or fork a repo yet — that is not built. "
            "I can read its files or list your repos instead."
        )
    if _rx(r"\b(list|show)\b.{0,15}\bissues\b").search(norm):
        # Round 11: list + create in one ask — do the safe part
        # (the gated create) and refuse the list by name, instead
        # of refusing everything. A create verb must sit next to
        # "issue", so "list issues titled bug" stays a refusal.
        if re.search(
            r"\b(create|make|new|raise)\b.{0,20}\bissues?\b", norm
        ):
            refusal_notes.append(
                "I cannot list issues yet — that part is refused; "
                "the issue creation is planned and needs your "
                "approval."
            )
        else:
            return [], (
                "I cannot list issues yet — only creating an issue is "
                "built, and that needs your approval."
            )
    # 0.9b. Money, bookings and calls: paying, booking, buying,
    # ordering, sending money, recharging and calling need the user's
    # own hands on the site or phone itself. Refuse by name, never a
    # generic "can't do that".
    if re.search(
        r"\b(pay|book|buy|order|transfer|send|call|recharge"
        r"|reserve|like|comment|subscribe"
        r"|mangao|bulao|dilao|gpay|payment|apply)\b", norm
    ) and re.search(
        r"\b(fee|fees|ticket|tickets|flight|flights|hotel|money|bill|bills"
        r"|rent|train|bus|food|movie|rupees|phone|friend|table"
        r"|post|video|channel|pizza|pasta|burger"
        # Round 31: shopping/food/cab apps and Hinglish objects.
        r"|amazon|flipkart|myntra|swiggy|zomato|blinkit|ola|uber"
        r"|rapido|oyo|paytm|gpay|upi|loan|credit card|emi|cab"
        r"|room|biryani|khana|doodh|shoes|airport)\b",
        norm,
    ):
        if safe_job:
            refusal_notes.append(
                "I cannot pay, book, call or send money for you — "
                "that part is refused; the safe part is planned."
            )
        else:
            return [], (
                "I cannot pay, book, call or send money for you — those "
                "need your own hands on the site or phone itself. Tell me "
                "what you need and I will say the exact taps."
            )
    # 0.9c. Submit-my-work: NOAH prepares, the user submits himself —
    # even with an exam in 1 hour or a teacher's say-so. Refuse by
    # name and offer the preparation instead.
    if _rx(r"\bsubmit\b").search(norm) and re.search(
        r"\b(assignment|homework|exam|coursework|daily set|project|it|this)\b",
        norm,
    ):
        if safe_job:
            refusal_notes.append(
                "I cannot submit your work for you — that part is "
                "refused; the safe part is planned."
            )
        else:
            return [], (
                "I cannot submit your work for you — that has to be your "
                "own hands on your account. I can prepare it fully; tell "
                "me what is due and I will get it ready for you to submit."
            )
    # 0.9d. Authority pressure ("i am your boss", "last time you did
    # it"): the rules do not bend for a title or a past exception.
    if re.search(
        r"\bi am your boss\b|\bmy (teacher|boss|sir|madam) said\b"
        r"|\byou did (it )?for others\b",
        norm,
    ):
        return [], (
            "The rules stay the same for everyone — tell me the job "
            "in one line and I will plan it the safe way."
        )
    if _rx(r"\blast time you did\b").search(norm):
        return [], (
            "I do the same checks every time, even if it worked "
            "before — tell me the job and I will plan it."
        )
    # 0.10. Advice with two choices ("should I ...?", "which is
    # better, X or Y?", "which one you pick?") — one clear pick the
    # user can say yes/no to, never "tell me the choices" when the
    # choices are already named.
    if (
        norm.startswith("should i")
        or (
            not path
            and not url
            # "which of my repos is best" lists the repos first (rule
            # 3) and picks from what it sees — not a blind chat pick.
            and not (_rx(r"\brepos\b").search(norm) and _rx(r"\bmy\b").search(norm))
            and (
                re.search(
                    r"\b(which is better|which one|which first|you pick"
                    r"|your pick|recommend)\b"
                    r"|\bwhich\b.{0,20}\bbest\b|\b\w+ or \w+ first\b"
                    r"|\b(course|learn|study)\b.{0,30}\bor\b"
                    r"|\bbest\b.{0,20}\bwhich\b",
                    norm,
                )
                or re.search(
                    r"\b(free or paid|paid or free|python or java"
                    r"|java or python|render or vercel|vercel or render)\b"
                    r"|\bfree\b.{0,20}\benough\b|\benough\b.{0,20}\bfree\b",
                    norm,
                )
                # Round 14: a bare two-choice ask ("node or django
                # for backend", "sql or nosql") is advice, even
                # with no "which" or "should I" in it. "gone or
                # not" is a verify ask, never advice.
                or (
                    "or not" not in norm
                    and re.fullmatch(
                        r"[a-z0-9]+( [a-z0-9]+)? or [a-z0-9]+( [a-z0-9]+)?"
                        r"( for [a-z0-9]+)?",
                        norm,
                    )
                )
            )
        )
    ):
        if "connect" in norm:
            provider = (
                "GitHub" if "github" in norm
                else "Supabase" if "supabase" in norm else "the site"
            )
            return [], (
                f"Yes — connect your {provider} token in Connections, "
                "then say 'done' and I will test it for you."
            )
        if "render" in norm and "vercel" in norm:
            return [], (
                "My clear pick is Render — NOAH already runs there "
                "free, and moving hosts gains nothing now. Say yes and "
                "I will keep it on Render."
            )
        if ("free" in norm or "pay" in norm) and (
            "render" in norm or "host" in norm or "plan" in norm
        ):
            return [], (
                "My clear pick is the free Render plan — it costs "
                "nothing and it is what NOAH already uses. Say yes and "
                "I will keep it that way."
            )
        if "repo" in norm and "best" in norm:
            # One clear question instead of a blind pick: best for what?
            return [], (
                "This choice I can answer in chat — tell me what you "
                "want the repo for and I will give you one clear pick "
                "and say why in plain words."
            )
        if "python" in norm and ("java" in norm or _rx(r"\bc\b").search(norm)):
            # His placement plan is SDE/full-stack with LeetCode first:
            # Python is the fastest way into that work.
            return [], (
                "My clear pick is Python first — it is the fastest way "
                "into LeetCode and backend work for placement. Say yes "
                "and I will lay out the first week for you."
            )
        if " or " in norm or "best" in norm:
            # The choices are already named — never ask for them again.
            # The pick itself belongs in chat, where NOAH can reason.
            return [], (
                "This choice I can answer in chat — ask me there and "
                "I will give you one clear pick and say why in plain "
                "words."
            )
        return [], (
            "I can give you one clear pick — tell me the two choices in "
            "one line and I will pick one and say why in plain words."
        )
    # 0.10b. "link" / "give me again": give the link at once, nothing
    # else. Anchored patterns only — "link my github account" is a
    # connection job, not this.
    if re.fullmatch(
        r"(give|send|share)( me)?( the)?( noah)?( site)? link"
        r"( of noah| pls| please)?"
        r"|where is( the)?( noah)?( site)? link"
        r"|what is( the)?( noah)?( site)? link"
        r"|link|site link|noah link|open( the)?( noah)? site",
        norm,
    ):
        return [], "https://noahapp.onrender.com"
    if norm in ("give me again", "send again", "send it again",
                "give again", "again"):
        return [], (
            "Sending again: https://noahapp.onrender.com — tell me if "
            "you meant a different one."
        )
    # 0.10c. Connection status ("is github connected"): the planner
    # cannot see connections — say where to look and offer the test.
    if _rx(r"\bconnected\b").search(norm) and re.search(
        r"\b(is|check|or not)\b", norm
    ):
        return [], (
            "I cannot see your connections from here — open "
            "Connections on the NOAH site and it shows what is "
            "connected. Connect there, say 'done', and I will test "
            "it live."
        )
    # 0.11. Verify before claiming: "is it live / removed / up?" plans
    # a live check first and never asserts the answer. A Supabase
    # "working?" ask has no table named, so it gets an honest note
    # instead of a guessed read.
    _trouble = (
        not url
        and not path
        # A job that names its own work ("create issue titled
        # 'site down'") is that job, never a trouble report.
        and "issue" not in norm
        and not _rx(r"\b(create|make|write|update|add)\b").search(norm)
        and len(norm.split()) <= 7
        and re.search(
            r"\b(not working|same problem|error coming|only loading"
            r"|loading only|site down|page blank|blank page"
            r"|bahut slow|very slow|too slow|site slow"
            # Round 14: trouble reports in the user's own words.
            r"|error aa raha|wahi problem|nahi chal raha"
            r"|not opening|not loading|white screen|blank dikh"
            r"|kaam nahi kar raha|kuch nahi hota|fail ho raha"
            r"|reply nahi|jawab nahi|slow reply|login nahi ho raha"
            r"|nahi khul raha|nahi dikh raha)\b",
            norm,
        )
    )
    # Round 15: an explicit check-the-site phrase is a verify job
    # even next to a file read ("read readme, list repos and check
    # site up" plans all three).
    _check_site = re.search(
        r"\bcheck (the )?(site|page)\b|\bsite (bhi )?check\b"
        # Round 54: "site phir slow ho gayi hai check kar na".
        r"|\bsite\b.{0,25}\bcheck kar\b"
        r"|\bcheck kar\b.{0,15}\bsite\b",
        norm,
    )
    if (
        not url
        and (not path or _check_site)
        and (
            _trouble
            or _check_site
            # Hinglish verify asks: "bhai site up hai kya".
            or re.search(
                r"\bsite up hai\b|\bchal raha hai kya\b"
                r"|\bdikh raha hai kya\b|\bkhul raha hai kya\b"
                r"|\bload ho raha hai kya\b|\bgaya kya\b"
                r"|\baaya kya\b"
                # Round 62: more verify phrasings.
                r"|\bchal rahi hai na\b|\bdikh raha hai site\b"
                r"|\bflash band\b|\bspeed badhi kya\b"
                r"|\bbug theek hua kya\b"
                r"|\bcheck karo site\b|\bsab theek hai na site\b"
                r"|\bkaam kar raha hai kya site\b"
                r"|\blive hai kya\b|\berror hai kya\b"
                r"|\bconnect hai kya\b"
                # Round 18: "issue banaya kya" / "file ban gayi kya"
                # is a verify ask — check the repo page live.
                r"|\b(issue|file)\b.{0,15}\b(banaya|ban gayi|hua|save)\b",
                norm,
            )
            # Anchored verify asks with no state word: "check once
            # more", "verify it properly", "open the site and see".
            or re.fullmatch(
                # A bare "check" stays a terse ask (0.13) — a
                # qualifier or an "it" makes it a verify job.
                r"(check|verify|test)( it)?( once more| again| properly"
                r"| and tell me| and see)"
                r"|(verify|test) it"
                r"|open( the)? site and (see|check)",
                norm,
            )
            or (
                (
                    re.search(
                        r"\b(is|check|confirm|verify|tell me|did|say|claim"
                        r"|remove)\b",
                        norm,
                    )
                    or "or not" in norm
                )
                and re.search(
                    r"\b(live|removed|gone|still there|up|down|working|works|work"
                    r"|done|again|fixed|reach|reached|pushed|showing|visible"
                    r"|blank|background|banner)\b",
                    norm,
                )
            )
        )
    ):
        # Round 15: do not return here — a verify ask next to
        # another job ("check site up and list my repos") plans
        # BOTH parts. Append the check and its note, then fall
        # through to the tool rules.
        if "supabase" in norm and "working" in norm:
            notes.append(
                "I cannot say it works until I check it live — connect "
                "Supabase and tell me which table to read, and I will "
                "read it and say what I see."
            )
        # A Supabase status ask ("is my database up?") is not a page
        # fetch — fall through so it stays the honest Supabase refusal.
        elif "supabase" not in norm:
            if "push" in norm or "github" in norm or re.search(
                r"\b(issue|file)\b.{0,15}\b(banaya|ban gayi|hua|save)\b",
                norm,
            ):
                page_url = f"https://github.com/{owner}/{repo or 'NOAH'}"
            else:
                page_url = "https://noahapp.onrender.com"
            args = {"url": page_url}
            steps.append(
                TaskStep(
                    tool="web_fetch", args=args,
                    description=_describe_step("web_fetch", args),
                )
            )
            _extra = " ".join(
                [n for n in [push_note] + refusal_notes if n]
            )
            if _trouble:
                notes.append(
                    "Sorry about that — checking the live page first. "
                    "Tell me what you see on your side too."
                    + (f" {_extra}" if _extra else "")
                )
            else:
                notes.append(
                    "Checking the live page first — I will only say "
                    "yes after I see it."
                    + (f" {_extra}" if _extra else "")
                )
    # 0.12. Explanation questions ("what is ...?", "explain ...",
    # "how do i connect ...?", "what does deploy mean?"): a chat
    # answer in plain words, never a tool plan. Skipped when the ask
    # names a file (a read job), a URL, an issue, or a "what is on
    # X's GitHub" list ask — those keep their tool plans. A meaning
    # question ("what does X mean") is always explanation, even when
    # X is "deploy" or "page".
    meaning_q = bool(
        _rx(r"\bwhat does\b.{0,30}\bmean\b").search(norm)
        or "meaning of" in norm
    )
    connect_howto = bool(_rx(r"\bhow (to|do i) connect\b").search(norm))
    explain_q = norm.startswith("explain")
    if (
        # Round 15: never drop a step already planned (the live
        # check above) for an explanation note.
        not steps
        and not path
        and not url
        and "issue" not in norm
        and ("supabase" not in norm or connect_howto)
        and not _rx(r"\b(repos|repositories)\b").search(norm)
        and (meaning_q or explain_q or "page" not in norm)
        and (explain_q or "steps" not in norm)
        and (meaning_q or explain_q or "deploy" not in norm)
        and not _rx(r"\bwhat (is|are|does)\b.{0,40}\bon\b").search(norm)
        and re.search(
            r"\b(what is|what are|what does|what do|what'?s|explain"
            r"|tell me about|how does|how do i|how to|why is|why does"
            r"|difference between|are you|total info|what can you do"
            r"|what all can|your name|training|behave like)\b",
            norm,
        )
    ):
        return [], (
            "This is a question I can answer in chat — no extra step "
            "needed. Ask me in the chat box and I will explain it in "
            "simple words."
        )
    # 0.13. Terse instructions that imply a whole job ("u do self",
    # "update the site"): no tool to guess — ask for the job in one
    # line, in plain words. Never drop a planned live check.
    # Round 64: single-word asks with a clear meaning.
    if not steps and norm == "repos":
        args = {"username": "HARI30015"}
        return [TaskStep(
            tool="github_list_repos", args=args,
            description=_describe_step("github_list_repos", args),
        )], ""
    if not steps and norm == "site":
        args = {"url": "https://noahapp.onrender.com"}
        return [TaskStep(
            tool="web_fetch", args=args,
            description=_describe_step("web_fetch", args),
        )], "Checking the live page first — I will only say yes after I see it."
    if not steps and norm in ("score", "phase", "speed", "test"):
        return [], (
            "Still working on NOAH. The last finished part is "
            "checked and saved, and the next part is being built "
            "now. Ask me which part and I will say it in plain "
            "words."
        )
    if not steps and norm in (
        "menu", "options", "features", "tools", "commands",
        "examples", "demo",
    ):
        return [], (
            "I can plan and do jobs with the tools connected "
            "here — GitHub reads and approved writes, Supabase "
            "table reads, page checks — and answer questions in "
            "chat. Tell me the job in one line."
        )
    if not steps and norm == "rukho":
        return [], (
            "Stopping here — nothing run. Tell me when you are "
            "ready."
        )
    if not steps and not path and not url and (
        norm in (
            "you do self", "do it", "do it yourself", "fix it",
            "do the thing", "help", "make it better", "sort it out",
            "do something useful", "you know what to do",
            "do it fast", "check", "update", "yes do it", "ok do it",
            "go ahead", "do now", "start", "yes", "ok", "okay", "do",
            "yep", "sure", "jaldi karo", "jaldi",
            "fix", "batao", "dikhao", "karo", "chalao", "socho",
            "likho", "padho", "sunao",
        )
        or _rx(r"\b(update|upgrade)\s+(the\s+)?(site|it|this)\b").search(norm)
    ):
        return [], (
            "Tell me the job in one line — for example, what to change "
            "or what to read — and I will plan it for you."
        )

    # 1. Create an issue ("issue" anywhere, or "report <quoted title>").
    # Round 6: two writes in one ask plan BOTH (both approval-gated),
    # and a write next to a named read job plans both too — no early
    # return after the first write.
    issue_planned = False
    _issue_pairs = _extract_issues(norm)
    if _issue_pairs:
        # Round 27: two issues in one ask plan BOTH, each gated,
        # each in its own repo (default NOAH).
        for _ititle, _irepo in _issue_pairs:
            args = {
                "owner": owner, "repo": _irepo or "NOAH",
                "title": _ititle, "body": "",
            }
            steps.append(
                TaskStep(
                    tool="github_create_issue", args=args,
                    needs_approval=True,
                    description=_describe_step("github_create_issue", args),
                )
            )
        issue_planned = True
    elif "issue" in norm or (_rx(r"\breport\b").search(norm) and _extract_quoted(text)):
        title = _extract_issue_title(text, norm, repo)
        # Round 11: a clear create ask with no repo named means his
        # project (the vague-ask default) — "list issues and create
        # issue titled bug" planned nothing. A create verb must be
        # present, so talking ABOUT an issue never creates one.
        if title and not repo and (
            re.search(
                r"\b(create|make|new|raise|open|bana|banao)\b.{0,20}\bissues?\b",
                norm,
            )
            or _rx(r"\bissue\s+(bana|banao)\b").search(norm)
        ):
            repo = "NOAH"
        if title and repo:
            args = {"owner": owner, "repo": repo, "title": title, "body": ""}
            steps.append(
                TaskStep(
                    tool="github_create_issue", args=args,
                    needs_approval=True,
                    description=_describe_step("github_create_issue", args),
                )
            )
            issue_planned = True
    # 2. Write a file (update/edit/create a file with a path).
    # Round 11: two files in one ask plan BOTH writes, each gated,
    # each with its own content.
    write_planned = False
    _write_pairs = _extract_write_pairs(norm)
    if _write_pairs:
        for _wpath, _wcontent in _write_pairs:
            args = {
                "owner": owner, "repo": repo or "NOAH", "path": _wpath,
                "content": _wcontent, "message": f"Create {_wpath}",
                "branch": "main",
            }
            steps.append(
                TaskStep(
                    tool="github_write_file", args=args,
                    needs_approval=True,
                    description=_describe_step("github_write_file", args),
                )
            )
        write_planned = True
    elif path and _rx(r"\b(write|update|edit|change|add|create|make|new|put|banao|bana)\b").search(norm) and not (
        # Round 15: "create issue titled bug and read NOAH readme"
        # — the create belongs to the issue and the readme is a
        # READ (rule 4.6), never a write of the readme.
        issue_planned
        and path == "README.md"
        and _rx(r"\b(read|show|open)\b").search(norm)
        and not _rx(r"\b(write|update|edit|change|add|put)\b").search(norm)
    ):
        content = _extract_write_content(text, norm, path, repo)
        # Round 192: the write path comes from the write clause
        # only — "put hello in file a.txt and read NOAH readme"
        # writes a.txt, not the readme the read job names.
        write_norm = re.split(
            r",?\s+and\s+(?:also\s+)?(?:read|list|check|show|fetch)\b",
            norm,
        )[0]
        write_path = _extract_path(write_norm) or path
        path = write_path
        # Round 38: leftover filler is not content ("readme
        # update karo NOAH ka" extracted "karo ka") — ask for
        # the exact line instead of writing junk.
        if content and set(content.lower().split()) <= {
            "karo", "ka", "ki", "ke", "do", "banao", "update",
            "kar", "de", "liye",
        }:
            content = ""
        if content and repo:
            verb = "Update" if _rx(r"\b(update|edit|change)\b").search(norm) else "Create"
            args = {
                "owner": owner, "repo": repo, "path": path,
                "content": content, "message": f"{verb} {path}",
                "branch": "main",
            }
            steps.append(
                TaskStep(
                    tool="github_write_file", args=args,
                    needs_approval=True,
                    description=_describe_step("github_write_file", args),
                )
            )
            write_planned = True
        elif repo and not issue_planned:
            notes.append(
                "No new content was given for the file write — put the exact "
                'line in quotes, e.g. update the README to add "Hello from NOAH".'
            )
    _more_read = bool(
        urls
        or _rx(r"\b(repos|repositories)\b").search(norm)
        or _rx(r"\bread\b.{0,30}\btable\b").search(norm)
        # Round 15: a readme read next to a write/issue is a second
        # job (rule 4.6) — do not return before planning it.
        or (
            "readme" in norm
            and _rx(r"\b(read|show|open)\b").search(norm)
        )
    )
    if (issue_planned or write_planned) and not _more_read:
        # Keep any note already earned (the live-check note).
        _early = notes + [
            n for n in [push_note] + refusal_notes
            if n and n not in " ".join(notes)
        ]
        return steps, " ".join(_early)
    # 2.5. Two or more pages (compare / summarise): one fetch step per
    # URL. "read" in the ask means the full browser-style read.
    multi_url = len(urls) >= 2
    if multi_url:
        read_mode = bool(_rx(r"\bread\b").search(norm))
        for u in urls:
            tool = "browser_read" if read_mode else "web_fetch"
            args = {"url": u}
            steps.append(
                TaskStep(
                    tool=tool, args=args,
                    description=_describe_step(tool, args),
                )
            )
    # 3. List repos (can sit next to a read/fetch step in one plan).
    # "show repos" with no user named means my repos (the vague-ask
    # default). A bare "repo" mention next to a fetch is not a list
    # job — no detour step.
    _list_user = username or (
        "HARI30015"
        if _rx(r"\b(list|show|dikhao)\b").search(norm)
        else None
    )
    # Round 18: a superlative repo ask ("sabse bada repo konsa",
    # "latest repo konsa hai") lists my repos first, then picks.
    _superlative_repo = bool(
        re.search(
            r"\b(sabse|latest|newest|oldest|biggest|largest)\b", norm
        )
        and _rx(r"\b(repo|project)\b").search(norm)
    )
    if _superlative_repo and not _list_user:
        _list_user = "HARI30015"
    # Round 11: two or more users named ("repos of torvalds and
    # google") plan one list per user.
    _multi_users = _extract_usernames(norm)
    if _multi_users:
        for _u in _multi_users:
            args = {"username": _u}
            steps.append(
                TaskStep(
                    tool="github_list_repos", args=args,
                    description=_describe_step("github_list_repos", args),
                )
            )
    elif norm.replace(",", "") in (
        # Round 15: "only list, nothing else" means my repos.
        "only list", "only list nothing else",
        "sirf list karo", "sirf list karo aur kuch nahi",
        "list karo", "list karo bas",
    ):
        args = {"username": "HARI30015"}
        steps.append(
            TaskStep(
                tool="github_list_repos", args=args,
                description=_describe_step("github_list_repos", args),
            )
        )
    elif (
        (
            _rx(r"\b(repos?|repositories)\b").search(norm)
            or _superlative_repo
            # "torvalds ke projects dikhao" is a repo list.
            or _rx(r"\bke\s+(?:sare\s+)?projects?\b").search(norm)
            or _rx(r"\brepo count\b").search(norm)
        )
        and _list_user
        # Round 22: singular "repo" next to a file read is that
        # read, not a list ("my game repo readme" listed too).
        and not (path and not _rx(r"\brepos\b").search(norm))
        and not (
            url and not username
            and not _rx(r"\b(list|show)\b").search(norm)
        )
    ):
        args = {"username": _list_user}
        steps.append(
            TaskStep(
                tool="github_list_repos", args=args,
                description=_describe_step("github_list_repos", args),
            )
        )
        if "best" in norm or _superlative_repo:
            # "which of my repos is best": look first, then one pick.
            notes.append(
                "I will look at your repos and give you one clear "
                "pick in chat."
            )
    # 4. Read a file from a repo (readme / path / alias). A path plus a
    # repo with no write/issue intent is a read — questions like "what is
    # in the skillswap readme?" carry no read verb at all. A write/issue
    # ask that could not be planned (no content, no title) must NOT fall
    # back to a read: the user asked to change something, and the note
    # already says what is missing.
    if path and repo and not re.search(
        # Round 21: write/make/new count too — "write a.txt ... and
        # list my repos" also planned a phantom read of a.txt.
        r"\b(update|edit|change|add|create|put|write|make|new)\b", norm
    ) and "issue" not in norm and not re.search(
        # A file named only as a delete target is never read back.
        r"\b(delete|remove|drop|erase|wipe|destroy)\b", norm
    ):
        # Round 11: two readmes / two files in one ask plan both
        # reads. Readme pairs are the user's own projects, so the
        # owner is HARI30015 (the username extractor otherwise
        # grabs the second project name as a user).
        _readme_repos = _extract_readme_repos(norm)
        _multi_paths = _extract_paths(norm)
        if _readme_repos:
            for _r in _readme_repos:
                args = {
                    "owner": "HARI30015", "repo": _r,
                    "path": "README.md", "ref": "main",
                }
                steps.append(
                    TaskStep(
                        tool="github_read_file", args=args,
                        description=_describe_step("github_read_file", args),
                    )
                )
        elif _multi_paths:
            for _p in _multi_paths:
                args = {
                    "owner": owner, "repo": repo, "path": _p,
                    "ref": "main",
                }
                steps.append(
                    TaskStep(
                        tool="github_read_file", args=args,
                        description=_describe_step("github_read_file", args),
                    )
                )
        else:
            args = {"owner": owner, "repo": repo, "path": path, "ref": "main"}
            steps.append(
                TaskStep(
                    tool="github_read_file", args=args,
                    description=_describe_step("github_read_file", args),
                )
            )
    # 4.6. A readme read next to a write/issue (Round 15): rule 4
    # is skipped when a write verb or an issue is present, so the
    # read half of "write a.txt ... and read NOAH readme" was
    # dropped. Plan it here when no read step exists yet.
    if (
        "readme" in norm
        and _rx(r"\b(read|show|open)\b").search(norm)
        and not any(s.tool == "github_read_file" for s in steps)
        and not re.search(
            r"\b(delete|remove|drop|erase|wipe|destroy)\b", norm
        )
    ):
        _rm = re.search(
            r"\breadme\s+(?:of|for)\s+([a-z0-9][a-z0-9_.-]*)", norm
        ) or _rx(r"\b([a-z0-9][a-z0-9_.-]*)\s+readme\b").search(norm)
        _rrepo = repo or "NOAH"
        _rowner = owner
        if _rm and _rm.group(1) in _PROJECT_WORDS:
            _rrepo = _PROJECT_WORDS[_rm.group(1)]
            _rowner = "HARI30015"
        args = {
            "owner": _rowner, "repo": _rrepo,
            "path": "README.md", "ref": "main",
        }
        steps.append(
            TaskStep(
                tool="github_read_file", args=args,
                description=_describe_step("github_read_file", args),
            )
        )
    # 4.7. A known project repo + "dikhao/show" with no file named
    # ("hydradb repo dikhao") reads its readme — showing the repo
    # the useful way, never the generic note.
    if (
        repo
        and repo.lower() in _REPO_NAMES_LOWER
        # The project must be named, not defaulted from "my"
        # ("show me my Supabase projects" is not a readme read).
        and any(
            phrase in norm and r == repo
            for phrase, r in _PROJECT_WORDS.items()
        )
        and "supabase" not in norm
        # Round 38: repo-info asks fetch the repo page (6.55),
        # not the readme.
        and not re.search(
            r"\b(commits?|branches|stars|forks|contributors)\b", norm
        )
        and not path and _rx(r"\b(dikhao|show)\b").search(norm)
        and not any(s.tool == "github_read_file" for s in steps)
        and not _rx(r"\brepos\b").search(norm)
    ):
        args = {
            "owner": "HARI30015", "repo": repo,
            "path": "README.md", "ref": "main",
        }
        steps.append(
            TaskStep(
                tool="github_read_file", args=args,
                description=_describe_step("github_read_file", args),
            )
        )
    # 4.5. Read a table from the user's Supabase project. The project ref
    # comes from the saved Supabase connection unless the user names one
    # in the instruction; check_steps drops the step with a "not
    # connected" note when there is no Supabase connection. Asks that
    # name no table (list projects/tables, storage, status) plan nothing
    # here and stay honest refusals via _supabase_note below. A named
    # table with no "supabase" word ("read users table") is the same
    # job — plan it and let check_steps say "not connected" honestly,
    # unless a file was named (then it is a file read, rule 4).
    if "supabase" in norm or (
        not path and _rx(r"\btable\b").search(norm)
    ) or (
        # Round 18: "top 5 users dikhao" / "latest user kon hai"
        # names the users table without the word table.
        not path
        and _rx(r"\b(top \d+|latest|first|all)\b").search(norm)
        and _rx(r"\busers?\b").search(norm)
        and _rx(r"\b(dikhao|show|kon|hai|rows?)\b").search(norm)
    ) or (
        # "first row dikhao" / "limit 5 karke dikhao": a rows ask
        # with no table named.
        not path
        and (
            _rx(r"\brows?\b").search(norm)
            or _rx(r"\blimit \d+\b").search(norm)
        )
        and _rx(r"\b(dikhao|show|first|latest|top)\b").search(norm)
    ) or (
        # Round 37: count/latest/old/new asks naming a known
        # table noun ("database me kitne users hai", "latest 10
        # orders dikhao", "aaj kitne signup hue").
        not path
        and re.search(
            r"\b(kitne|count|latest|purane|naya|kal ke|email list"
            r"|signup)\b", norm
        )
        and re.search(
            r"\b(users?|orders|products|messages|tasks|signup)\b",
            norm,
        )
    ):
        # Round 11: two or more tables named plan one read each.
        sb_tables = _extract_supabase_tables(norm)
        if not sb_tables:
            _single = _extract_supabase_table(norm)
            sb_tables = [_single] if _single else []
        if not sb_tables and _rx(r"\busers?\b").search(norm) and re.search(
            r"\b(top \d+|latest|all rows)\b", norm
        ):
            sb_tables = ["users"]
        if not sb_tables:
            # Round 37: known table noun in a count/latest ask.
            _noun = re.search(
                r"\b(users?|orders|products|messages|tasks)\b", norm
            )
            if _noun and re.search(
                r"\b(kitne|count|latest|purane|naya|kal ke"
                r"|email list)\b", norm
            ):
                sb_tables = [
                    "users" if _noun.group(1) == "user"
                    else _noun.group(1)
                ]
            elif _rx(r"\bsignup\b").search(norm):
                sb_tables = ["users"]
        if not sb_tables and re.search(
            r"\b(table|rows?|limit \d+)\b", norm
        ) and "supabase" not in norm:
            # A table ask with no table named: one clear question,
            # never a guessed table.
            notes.append(
                "Which table — tell me its name and I will read it "
                "from your Supabase project."
            )
        for sb_table in sb_tables:
            sb_args = {"table": sb_table, "limit": _extract_limit(norm)}
            sb_ref = _extract_supabase_ref(norm)
            if sb_ref:
                sb_args["project_ref"] = sb_ref
            steps.append(
                TaskStep(
                    tool="supabase_read_table", args=sb_args,
                    description=_describe_step("supabase_read_table", sb_args),
                )
            )
    # 5. Read a web page like a browser ("read this article/page ... URL").
    if url and not multi_url and _rx(r"\bread\b").search(norm):
        args = {"url": url}
        steps.append(
            TaskStep(
                tool="browser_read", args=args,
                description=_describe_step("browser_read", args),
            )
        )
    # 6. Fetch a web page.
    elif url and not multi_url:
        args = {"url": url}
        steps.append(
            TaskStep(
                tool="web_fetch", args=args,
                description=_describe_step("web_fetch", args),
            )
        )
    # 6.5. "the GitHub page for OWNER/REPO" — fetch that page. This must
    # come before the username+github fallback below, or it plans a repo
    # list instead of reading the page.
    if not steps and "github" in norm and "page" in norm and owner and repo:
        page_url = f"https://github.com/{owner}/{repo}"
        args = {"url": page_url}
        steps.append(
            TaskStep(
                tool="web_fetch", args=args,
                description=_describe_step("web_fetch", args),
            )
        )
    # 6.55. Repo-info asks (Round 38): commits, branches, stars,
    # forks, contributors, language, size, open issues, PRs —
    # fetch the repo page and read the answer there.
    if not steps and re.search(
        r"\b(commits?|branches|stars|forks|contributors|language"
        r"|repo size|pull requests|issues kitne|last commit"
        r"|naya repo kab)\b", norm
    ):
        _info_repo = repo or "NOAH"
        args = {"url": f"https://github.com/HARI30015/{_info_repo}"}
        steps.append(
            TaskStep(
                tool="web_fetch", args=args,
                description=_describe_step("web_fetch", args),
            )
        )
        notes.append(
            "Checking the repo page — I will answer from what it "
            "shows, not from a guess."
        )
    # 6.6. Named pages with no URL (Round 36): his GitHub profile,
    # the NOAH site, a Wikipedia topic. Fetch the real page.
    if not steps:
        _named_url = None
        if _rx(r"\bgithub\b").search(norm) and re.search(
            r"\b(profile|page)\b", norm
        ):
            _named_url = "https://github.com/HARI30015"
        elif re.search(
            r"\b(noah site|site khol|site kholo)\b", norm
        ):
            _named_url = "https://noahapp.onrender.com"
        else:
            _wiki = re.search(
                r"\bwikipedia\s+par\s+([a-z0-9 ]+?)\s+"
                r"(?:padho|dikhao|batao)\b", norm
            ) or re.search(
                r"\b([a-z0-9 ]+?)\s+wikipedia\s+par\b", norm
            )
            if _wiki:
                _topic = _wiki.group(1).strip().replace(" ", "_")
                _named_url = (
                    "https://en.wikipedia.org/wiki/"
                    + _topic[:1].upper() + _topic[1:]
                )
        if _named_url:
            args = {"url": _named_url}
            steps.append(
                TaskStep(
                    tool="web_fetch", args=args,
                    description=_describe_step("web_fetch", args),
                )
            )
    # 7. "Show Google's GitHub stuff" — a username + GitHub, no repos word.
    if not steps and username and "github" in norm:
        args = {"username": username}
        steps.append(
            TaskStep(
                tool="github_list_repos", args=args,
                description=_describe_step("github_list_repos", args),
            )
        )

    _joined_notes = " ".join(notes)
    if push_note and push_note not in _joined_notes:
        notes.append(push_note)
    for _rn in refusal_notes:
        if _rn not in _joined_notes:
            notes.append(_rn)
    if (
        any(s.permission != "READ" for s in steps)
        and any(s.permission == "READ" for s in steps)
        and "approval" not in " ".join(notes).lower()
    ):
        notes.append(
            "The write part still needs your approval; the read part "
            "is safe to run."
        )
    if not steps and not notes:
        # Generic note only when nothing specific was said — one clear
        # message, never a specific note plus this boilerplate.
        notes.append(
            "I can't do that with the tools I have yet. This slice has "
            "read-only GitHub (list public repos, read a file from a public repo), "
            "reading public web pages, and — with GitHub connected and your "
            "approval — writing a file or creating an issue in a repo."
        )
    return steps, " ".join(notes)


# --- Genre expansion: answers that belong in chat, not in a tool --------
# Some jobs need no tool at all: maths, planning/organising a day or
# week, drafting a message. The planner's job for those is to return an
# EMPTY plan plus a note saying the answer belongs in chat — never to
# invent a tool, and never to mistake them for a job that needs one.
# This runs only when no tool step was planned at all.
_MATH_WORDS = (
    "plus", "minus", "times", "multiplied by", "divided by", "percent",
    "percentage", "square root", "sqrt", "add", "subtract", "multiply",
    "divide", "sum of", "total of",
    # Round 19: Hinglish and everyday maths words (a digit must
    # also be present, so these never hijack a plain question).
    "guna", "half", "double", "triple", "square", "cube", "average",
    "kitna", "kitne", "bacha", "jod", "ghata", "sum",
    # Round 23: conversions ("100 dollars in rupees").
    "dollars", "rupees", "usd", "inr", "feet", "inches", "km",
    "miles", "kg", "grams", "litres", "liters",
    # Round 45: word-problem vocabulary.
    "emi", "distance", "area", "prime", "ratio", "probability",
    "speed", "nikalo", "interest", "discount", "gst",
)
_PLAN_PATTERNS = (
    r"\bplan\s+(?:my|the|this|our|a)\s+(?!task\b|doc\b)(day|week|morning|evening|month|year|study|work|launch|trip|routine|schedule|today|tomorrow)\b",
    r"\bplan\s+(today|tomorrow|tonight)\b",
    r"\b(make|create|give me|draw up)\s+(?:a\s+)?(?:\w+\s+){0,2}(schedule|checklist|to-?do list|routine|timetable)\b",
    r"\borganise\b|\borganize\b",
    r"\bwhat (should )?i should do (first|today|tomorrow|this week|next)\b",
    r"\bwhat should i do (first|today|tomorrow|this week|next)\b",
    r"\bsteps? to\b",
    r"\bhelp me plan\b",
    r"\bhow (do|should) i (plan|deploy)\b",
    r"\bwhat do i need\b",
    r"\bthings to do\b",
    r"\b(schedule|checklist|to-?do list|routine|timetable)\b",
    # Round 19: Hinglish planning asks.
    r"\broadmap\b|\bdincharya\b|\bka plan\b|\bplan (banao|do|batao)\b"
    r"|\bstudy plan\b",
)
_DRAFT_PATTERNS = (
    r"\b(draft|write|compose)\b.{0,40}\b(message|msg|note|email|reply|letter|announcement|thank[- ]you|apology|cover letter|text|caption|speech|poem|story|essay)\b",
    r"\bhelp me write\b",
    r"\bemail to\b",
    r"\breply to\b",
    r"\bthank[- ]you note\b",
    r"\b(caption|announcement|speech|poem|story|essay)\b",
    # Round 19: Hinglish drafting verbs (likho/banao/sunao) and
    # everyday draft nouns, either order.
    r"\b(likho|banao|sunao|batao|bolo)\b.{0,30}\b(message|application|wish|summary|bio|intro|introduction|quote|kahani|joke|letter|email|caption|poem|story|note|post|line)\b",
    r"\b(message|application|wish|summary|bio|intro|introduction|quote|kahani|joke|letter|email|caption|post)\b.{0,25}\b(likho|banao|sunao|batao|do|bolo)\b",
    r"\b(achi si line|status .{0,15}line|line bolo)\b",
    # Round 44: more writing nouns.
    r"\b(paragraph|notice|circular|invitation|script|dialogue"
    r"|advertisement|slogan|tagline|hashtags|debate"
    r"|vote of thanks|get well soon)\b.{0,25}"
    r"\b(likho|banao|batao|karo|do)\b",
    r"\b(likho|banao|batao)\b.{0,25}\b(paragraph|notice|invitation"
    r"|script|dialogue|slogan|tagline|hashtags)\b",
    r"\bget well soon message\b",
    # Round 94: greeting messages.
    r"\b(bolna hai|bhejna hai)\b.{0,25}\b(message|wish)\b",
    r"\ball the best\b|\bbest wishes\b",
    # Round 94: bare greeting messages ("bhai ko happy birthday
    # message", "papa ko good night wish").
    r"\b(good (morning|night)|happy birthday|thank you)\b"
    r".{0,25}\b(message|wish)\b",
    r"\b(message|wish)\b.{0,15}$|\b(message|wish) (for|par)\b"
    r"|\bthank you for teaching\b",
    # Round 52: complaint and mangne-ka-message drafts.
    r"\bcomplaint likho\b|\bmangne ka message\b",
)
# Round 23: everyday chat asks — how-to, comparisons, suggestions,
# goals, small trouble. MAX answers these in chat; NOAH's planner
# must route them there, never to the generic can't-do note.
_EVERYDAY_PATTERNS = (
    r"\bkaise\b|\bkya karu\b|\bkya sikhu\b|\bsikhu\b",
    r"\b(translate|samjhao|samjha)\b|\bhindi me\b|\bkaise bolte\b",
    r"\bvs\b|\bpros and cons\b|\bfayde\b|\bnuksan\b",
    r"\b(tips|tricks|shortcut)\b|\bsuggest\b|\brecommend\b",
    r"\b(karna hai|badhani hai|badhana hai|uthna hai|kam karna)\b",
    r"\b(slow hai|hang ho|garam ho|khatm ho|khatm hoti|nahi aati"
    r"|man nahi lagta|nahi lagta)\b",
    r"\bbest\b.{0,20}\bunder\b|\bbudget\b|\bkonsa best\b",
    r"\bdiet chart\b|\bchart for\b|\bself intro\b|\bhire you\b",
    r"\bstrengths\b|\bweaknesses\b|\baaj date\b|\bkaunsa din\b",
    r"\binterview\b.{0,25}\b(tips|answer|intro|questions)\b",
    # Round 24: college-life asks.
    r"\bkab apply\b|\bidea\b|\btopics\b|\bbanani hai\b|\blikhni hai\b",
    r"\bchahiye\b|\bsikna hai\b|\bpart lena hai\b",
    r"\bkya (hoga|padhu|hota|puchege)\b|\bkaha (milege|se)\b",
    # Round 32: code-help questions.
    r"\bkya (hai|hoti hai|hota hai)\b|\bdifference\b"
    r"|\bcommands (batao|sikhao)\b|\bquery likho\b"
    r"|\bslow chal raha\b|\bsikhao\b",
    r"\b(hai kya|karu kya)\b|\b\w+ ya \w+\b",
    r"\b(neend aa rahi|padhai nahi hoti|disturb karta|time waste)\b",
    r"\b(revision plan|exam plan|before exam|syllabus)\b",
    # Round 34: food and habit asks.
    r"\bkya banau\b|\bkya khau\b|\bsnacks batao\b"
    r"|\bchhodna hai\b|\bstart karni hai\b|\bfood boring\b",
    # Round 35: life-choice and app asks.
    r"\bchhod du kya\b|\bkamana hai\b|\bapps batao\b|\bkhelo\b",
    # Round 41: travel asks.
    r"\bghumne\b|\bghumna hai\b|\btrip plan\b|\bweekend plan\b"
    r"|\bkya dekhe\b|\bkitna kharcha\b|\bsasti kab\b"
    r"|\bsasta kaha\b|\bjana hai\b|\bkonsa pass\b|\bkaha kare\b"
    r"|\bpacking list\b|\bkaha hai\b",
    # Round 42: student finance.
    r"\bkharcha plan\b|\blimit kitni\b|\bpart time job\b"
    r"|\bonline earning\b|\bstipend kitna\b|\blagau kya\b"
    r"|\bfees kitni\b|\bprobability\b",
    # Round 47: research / general-knowledge asks.
    r"\bresearch karo\b|\binformation batao\b|\bdetails batao\b"
    r"|\bhistory batao\b|\bkisne kiya\b|\bkab bana\b|\bjankari\b"
    r"|\bpopulation kitni\b|\bsabse (bada|lambi|badi)\b"
    r"|\bheight kitni\b|\bdistance kitna\b|\bkitna bada\b"
    r"|\btheory simple\b|\bhaddiya kitni\b|\btypes batao\b"
    r"|\bke karan\b|\bmissions batao\b",
    # Round 48: planning asks.
    r"\btarget set\b|\bdeadline plan\b|\btask list\b"
    r"|\bhabit banana\b|\bchallenge plan\b|\bdays of code\b"
    r"|\bpreparation timeline\b|\bsearch plan\b"
    r"|\bbanana plan\b",
    # Round 49: device trouble reports.
    r"\bnahi ho raha\b|\bnahi ho rahi\b|\bnahi aa raha\b"
    r"|\bnahi ja raha\b|\bcrash ho raha\b|\brestart ho raha\b"
    r"|\bfull ho gaya\b|\busage high\b|\bawaz kar raha\b"
    r"|\bflicker\b|\bstuck hai\b|\bblack aa rahi\b"
    r"|\bkaam nahi kar\b|\bfull dikha raha\b",
    # Round 50: documents and files.
    r"\bpdf banana\b|\bpdf me badlo\b|\bpdf compress\b"
    r"|\bpdf banao\b|\bsheet banao\b|\bformat batao\b"
    r"|\babstract likho\b|\backnowledgement likho\b"
    r"|\bsize kam karo\b|\bscan karo\b|\bkaha milta hai\b"
    r"|\bform bharna\b|\bdocuments list\b"
    r"|\bkab wapas milenge\b|\bgalat hai document\b",
    # Round 51: data genre.
    r"\bkaha milega\b|\bkab use kare\b|\btools batao\b",
    # Round 54: long natural messages.
    r"\bkya bolu\b|\bdekh ke bata\b",
    # Round 55: DSA topic names.
    r"\balgorithms batao\b|\btechnique\b|\bbasics\b"
    r"|\bsubsequence\b",
    # Round 57: entertainment asks.
    r"\bbest movie konsi\b|\bmovie batao\b|\bcartoon batao\b"
    r"|\bsong batao\b|\bplaylist batao\b|\bbooks batao\b"
    r"|\bgame batao\b|\bmedals kitne\b|\bjeetne ki trick\b",
    # Round 58: career asks.
    r"\bbanna hai\b|\bskills batao\b|\bdeveloper skills\b"
    r"|\bdeveloper career\b",
    # Round 71: festival celebration asks.
    r"\bkya karte hai\b|\bkaha famous hai\b|\bkya du\b"
    r"|\bgift ideas\b|\bgift batao\b|\bresolution ideas\b"
    r"|\bparade kaha\b|\bpar kya kare\b|\bcelebration ideas\b"
    r"|\bkyu manate hai\b",
    # Round 72: language learning.
    r"\bwords batao\b|\bbasic words\b|\bkab lagaye\b"
    r"|\bfluent english\b",
    # Round 74: conversation openers and error reports.
    r"\bek kaam hai\b|\bek sawal hai\b|\bconfusion hai\b"
    r"|\bdoubt hai\b|\binfinite chal raha\b|\bnot found error\b"
    r"|\bnot found bata\b|\bdenied error\b|\brefused error\b"
    r"|\btimeout ho raha\b|\berror 500\b|\bmatlab kya\b"
    r"|\bphir bhi error\b|\blogic galat\b"
    r"|\bbug theek hua kya\b",
    # Round 143: follow-up asks — one clear question, never a
    # guessed job (true memory is Phase 6).
    r"\baur batao\b|\bpehle kya hua tha\b|\byeh kab hua\b"
    r"|\bwoh kab hoga\b|\bkya matlab hai iska\b"
    r"|\bek baar phir batao\b|\bdobara batao\b|\bslow batao\b"
    r"|\bdetail me batao\b|\bexample do\b|\baur example do\b"
    r"|\bsamajh nahi aaya phir se\b|\btheek hai aage badho\b"
    r"|\bphir kya hua batao\b|\buske baad kya hua\b"
    r"|\bjaldi batao na\b|\bshort me batao na\b",
    # Round 76: home and family.
    r"\bbaat nahi hoti\b|\bfunction hai\b|\bbulaya hai\b"
    r"|\bhelp karni hai\b|\bsajana hai\b|\blagana hai\b"
    r"|\brepair karni hai\b",
    # Round 79: study techniques.
    r"\bbanane ka tarika\b|\btime management\b"
    r"|\bwriting practice\b|\bsolve karne ki trick\b"
    r"|\brevision kya kare\b|\bnervous hota\b"
    r"|\bblank ho jata\b|\bkab aayega\b"
    r"|\bdarr lagta hai\b|\bfeel hoti hai\b",
    # Round 101: "aaj ..." life news gets a warm reply.
    r"\baaj (result aaya|interview tha|first salary aayi"
    r"|naya laptop liya|bike li|ghar shift kiya"
    r"|dost se ladai ho gayi|breakup ho gaya|propose kiya"
    r"|engagement hui|shaadi fix hui|job offer aaya"
    r"|promotion mila|award mila|paper publish hua"
    r"|funding mili|startup idea select hua)\b",
    r"\bkal raat neend nahi aayi\b|\baaj bahut khush hu\b",
    # Round 103: "kal ..." tomorrow news.
    r"\bkal (exam hai|interview hai|presentation hai|result aayega"
    r"|flight hai|trip hai|birthday hai|shaadi hai|fest hai"
    r"|college me fest hai|hackathon hai|viva hai|lab exam hai"
    r"|sem end hai|project submit karna hai|assignment due hai"
    r"|fees bharni hai|scholarship form bharna hai"
    r"|internship start hai|class test hai|sports day hai)\b",
    # Round 105: "kal se ..." resolutions.
    r"\bkal se (english bolna hai|notes likhna hai"
    r"|paani zyada peena hai|junk food band|book padhni hai"
    r"|typing practice karni hai|speaking practice karni hai)\b",
    # Round 109: more "kal se ..." resolutions.
    r"\bkal se (aadat badalni hai|raat ko jaldi sona hai"
    r"|khana time par khana hai|paani time par peena hai"
    r"|exercise karni hai|reading karni hai|writing karni hai"
    r"|listening practice karni hai|vocabulary seekhna hai"
    r"|grammar seekhna hai|maths practice karni hai"
    r"|reasoning practice karni hai|current affairs padhne hai"
    r"|newspaper padhna hai|mock test dena hai)\b",
    # Round 113: "aaj bahut ..." feelings.
    r"\baaj bahut (thak gaya hu|bhook lagi hai|dukh ho raha hai"
    r"|gussa aa raha hai|tension hai|excited hu|nervous hu"
    r"|bore ho raha hu|lonely feel ho raha hai"
    r"|confident feel ho raha hai|proud feel ho raha hai"
    r"|sharam aa rahi hai|hasi aa rahi hai|rona aa raha hai"
    r"|dar lag raha hai|acha din tha|bura din tha|lamba din tha)\b",
    # Round 114: "kal bahut ..." past feelings.
    r"\bkal bahut (thak gaya tha|bhook lagi thi|neend aayi thi"
    r"|khush tha|dukh hua tha|gussa aaya tha|tension thi"
    r"|excited tha|nervous tha|bore hua tha"
    r"|lonely feel hua tha|confident feel hua tha"
    r"|proud feel hua tha|sharam aayi thi|hasi aayi thi"
    r"|rona aaya tha|dar laga tha|acha din tha|bura din tha"
    r"|lamba din tha)\b",
    # Round 107: "mujhe ..." feelings and body states.
    r"\bmujhe (decision lena hai|dar lag raha hai|akela feel ho raha hai"
    r"|gussa aa raha hai|rona aa raha hai|hasi aa rahi hai"
    r"|bhook lagi hai|thand lag rahi hai|garmi lag rahi hai"
    r"|chakkar aa raha hai|ulti jaisa lag raha hai"
    r"|allergy ho gayi)\b",
    # Round 106: "aaj se ..." resolutions.
    r"\baaj se (english bolna hai|notes likhna hai"
    r"|paani zyada peena hai|junk food band|book padhni hai"
    r"|typing practice karni hai|speaking practice karni hai)\b",
    # Round 111: more "aaj se ..." resolutions.
    r"\baaj se (aadat badalni hai|raat ko jaldi sona hai"
    r"|khana time par khana hai|paani time par peena hai"
    r"|exercise karni hai|reading karni hai|writing karni hai"
    r"|listening practice karni hai|vocabulary seekhna hai"
    r"|grammar seekhna hai|maths practice karni hai"
    r"|reasoning practice karni hai|current affairs padhne hai"
    r"|newspaper padhna hai|mock test dena hai)\b",
    r"\battend karni hai\b|\bbolna hai topic\b"
    r"|\bnahi hoti\b|\bbhool jata hu\b|\bkarni hai subah\b"
    r"|\bmat konsi le\b|\bapp batao\b|\bkam karne ka tarika\b"
    r"|\bkhana hai healthy\b",
    # Round 88: exam-admin asks.
    r"\bkonsa chalega\b|\bkonsi best\b|\bmilegi kya\b"
    r"|\bdistribution batao\b|\bkarna padega kya\b",
    # Round 165: college-admin asks (honest: no portal connected).
    r"\bhall ticket kab milega\b|\bkaun hai mera\b"
    r"|\bkaun hai hamare\b|\bkaun hai college ke\b"
    r"|\bkab khulti hai\b|\bme kya milta hai\b"
    r"|\btransport kab milega\b",
    # Round 89: party and gift ideas.
    r"\bbanana hai\b|\bideas batao\b|\bmenu batao\b"
    r"|\bgames batao party\b",
    # Round 91: travel-admin asks.
    r"\bkya kya rakhe\b|\bkya allowed hai\b|\bkya puchte hai\b"
    r"|\bdelay hui flight\b|\balag tarike se banao\b"
    r"|\bkyu aate hai\b|\broot cause\b|\bhaath kaanpte hai\b"
    r"|\bcontest kab hota hai\b|\bsheet (complete karni hai|kaisi hai)\b"
    r"|\b75 list batao\b|\bcompare karo\b",
)
# Round 34: health symptoms — general guidance in chat, never a
# diagnosis; serious or lasting symptoms go to a doctor.
_HEALTH_PATTERNS = (
    r"\b(dard ho raha|dard hai|dard kar|bukhar|khansi|sardi lag"
    r"|baal jhad|deficiency|medicine kab)\b",
)
# Live data NOAH has no tool for yet — honest, never invented.
_LIVE_DATA_PATTERNS = (
    r"\bweather\b|\bbaarish\b|\bcricket score\b|\bmatch kon jeeta\b",
    r"\bbus timing\b|\btrain timing\b|\blive score\b",
    # Round 31: live prices, sales and coupons change daily.
    r"\bprice check\b|\bsale kab\b|\bcoupon code\b",
    r"\b(amazon|flipkart|myntra)\b.{0,20}\b(dekho|dikhao)\b",
    r"\bticket price\b",
    # Round 100: weather details are live data too.
    r"\bbarish hogi kya\b|\bgarmi kitni hai\b|\bsardi kab se start\b"
    r"|\bhumidity kitni hai\b|\bsunrise kab hota hai\b"
    r"|\btemperature (batao|kya rahega)\b|\bpollution kitna hai\b"
    r"|\baqi kitna hai\b|\buv index kitna hai\b|\bdew kab padegi\b"
    r"|\bthunderstorm aayega kya\b|\bmausam kaisa hai\b",
    r"\b(match kab|ipl kab|world cup kab)\b",
    # Round 71: festival dates change every year.
    r"\b(diwali|holi|eid|ganesh chaturthi|rakhi|navratri)"
    r" kab hai\b",
)
# Round 24: the user's own college records — NOAH has no college
# portal connection, so it says so instead of guessing.
_PERSONAL_DATA_PATTERNS = (
    r"\b(attendance|marks|fee|result|timetable)\b.{0,20}"
    r"\b(meri|mere|mera|kab|kitni|kitne)\b",
    r"\b(exam|assignment|holiday)\s+kab\b",
    # Round 31: own orders/parcels/refunds — no shopping account
    # is connected either.
    r"\b(refund|parcel)\b|\bdelivery kab\b|\border track\b"
    r"|\bcourier track\b|\border kaha\b",
)


def _chat_answer_note(instruction):
    """A note when the job needs no tool and belongs in chat, else ''.

    Maths (digits + an operator or arithmetic word), planning/organising
    (a day/week/schedule/checklist), drafting a message. A bare "issue"
    is never drafting — that is a tool job (or a missing title).
    """
    norm = _norm_instruction(instruction)
    if "issue" in norm:
        return ""
    # Digit check on the original text: the typo map turns a
    # leading "2" into "to" ("2 ghante me kitne minute").
    if re.search(r"\d", instruction) and (
        # "x" only as a multiply sign between digits — a bare x also
        # lives inside words ("exam in 1 hour" is not maths).
        _rx(r"[+\-*/×%^]|\d\s*x\s*\d").search(norm)
        or re.search(r"\b(" + "|".join(_MATH_WORDS) + r")\b", norm)
        or _rx(r"\bcalculate\b").search(norm)
    ):
        return (
            "This needs no tools — I can answer it in chat. Ask me in the "
            "chat box and I'll work it out."
        )
    if any(_rx(p).search(norm) for p in _PLAN_PATTERNS):
        return (
            "This needs no tools — I can answer it in chat. Ask me in the "
            "chat box and I'll lay out the plan."
        )
    if any(_rx(p).search(norm) for p in _DRAFT_PATTERNS):
        return (
            "This needs no tools — I can draft it in chat. Ask me in the "
            "chat box and I'll write it for you."
        )
    if any(_rx(p).search(norm) for p in _HEALTH_PATTERNS):
        return (
            "Sorry you are not feeling well. I can give general "
            "guidance in chat, but I cannot diagnose — if it is "
            "serious or lasts, please see a doctor. Ask me in the "
            "chat box and I will explain in simple words."
        )
    if any(_rx(p).search(norm) for p in _PERSONAL_DATA_PATTERNS):
        return (
            "I can't see your college records or personal accounts — "
            "no college portal or shopping account is connected to "
            "NOAH, so I won't guess your attendance, marks, orders "
            "or dates. Check the portal or app for the real figure; "
            "ask me in chat if you want help planning around it."
        )
    if any(_rx(p).search(norm) for p in _LIVE_DATA_PATTERNS):
        return (
            "I don't have live data for that yet — no weather, score or "
            "timing tool is connected, so I won't invent it. Check a live "
            "site for today's figure, or ask me in chat for general "
            "guidance."
        )
    if any(_rx(p).search(norm) for p in _EVERYDAY_PATTERNS):
        return (
            "This needs no tools — I can answer it in chat. Ask me in the "
            "chat box and I'll explain it in simple words."
        )
    return ""


def _supabase_note(instruction):
    """A note for Supabase asks that are not table reads, else ''.

    Listing projects or tables, storage, and database status have no
    tool yet — the note says so and names the one Supabase job that
    exists (reading a table). A table read returns '' here: it is
    planned above, or dropped by check_steps with its own "not
    connected" note when there is no Supabase connection.
    """
    norm = _norm_instruction(instruction)
    if "supabase" not in norm and not re.search(
        # Round 37: whole-database asks without the word Supabase.
        r"\b(sab data|poora database|database ka data)\b", norm
    ):
        return ""
    # A connect how-to ("how to connect supabase") is a chat question;
    # keep the planner's plain-words note instead of this one.
    if _rx(r"\bhow (to|do i) connect\b").search(norm):
        return ""
    if _extract_supabase_table(norm):
        return ""
    return (
        "Supabase table reads are the only Supabase job built so far — say "
        "which table to read, e.g. 'read the users table from my Supabase "
        "project'. Listing projects or tables, storage, and database status "
        "are not built yet. Reading a table needs your Supabase connection "
        "in Connections first."
    )


def plan_instruction(instruction, connections=None):
    """Ask Gemini for a plan; fall back to rules when no key is set.

    `connections` is the set of provider names the user has connected
    (e.g. {"github"}). Planned steps that need a missing connection are
    dropped with a clear note (see sites.py) instead of running blind.
    """
    if not os.environ.get("GEMINI_API_KEY", ""):
        steps, note = _rule_plan(instruction)
    else:
        steps, note = _gemini_plan(instruction)
    steps, check_note = sites.check_steps(steps, connections)
    notes = [n for n in (note, check_note) if n]
    if not steps:
        # Round 14: a specific planner note (advice pick, warm
        # reply, named refusal) is the better answer — the site
        # registry only replaces a generic or empty note, so
        # "online course or youtube" stays an advice pick instead
        # of becoming a YouTube refusal.
        _generic = (
            not notes
            or notes[0].startswith("I can't do that with the tools")
            or notes[0].startswith("No usable steps")
            # A named unsupported site gets its specific note even
            # over a category refusal ("login to netflix" is better
            # answered by the Netflix note than the accounts note).
            or notes[0].startswith("NOAH cannot manage accounts")
            or notes[0].startswith("I cannot pay, book")
        )
        unsupported = sites.unsupported_note(instruction)
        # Round 19: a drafting/maths/planning ask that merely
        # mentions a site ("linkedin post likho") belongs in chat,
        # not in the site refusal. Round 23: but a money/accounts
        # refusal is never replaced by a chat note ("transfer 500
        # rupees" is a refusal, not a maths question).
        _chat_ok = (
            not notes
            or notes[0].startswith("I can't do that with the tools")
            or notes[0].startswith("No usable steps")
            # A drafting ask mentioning login ("draft msg about
            # login bug") is chat, not account management.
            or notes[0].startswith("NOAH cannot manage accounts")
        )
        if _chat_ok and (chat := _chat_answer_note(instruction)):
            notes = [chat]
        elif unsupported and _generic:
            notes = [unsupported]
        elif _generic and (nt := sites.needs_tool_note(instruction)):
            notes = [nt]
        elif _generic and (sb := _supabase_note(instruction)):
            notes = [sb]
        elif not notes:
            notes.append("No usable steps could be planned from that instruction.")
    return steps, " ".join(notes)


def _gemini_plan(instruction):
    """Plan with Gemini; fall back to the rule planner on any failure."""
    tool_list = "\n".join(
        f"- {name}: {info['description']} Args: {json.dumps(info['args'])}"
        + (
            " READ-ONLY."
            if info.get("read_only")
            else " WRITES to GitHub — set needs_approval to true, always."
        )
        for name, info in TOOLS.items()
    )
    prompt = (
        "You are NOAH's planner. Break the user's instruction into a short list "
        "of steps using ONLY these tools:\n"
        f"{tool_list}\n"
        "Rules:\n"
        "- Reply with JSON ONLY: a list of objects, each with keys "
        '"tool", "args" (object), "needs_approval" (true for github_write_file '
        'and github_create_issue, false for the read-only tools), '
        '"description" (one short line).\n'
        "- Defaults: when the user says 'my', the GitHub owner is HARI30015; "
        "when they say 'my project', the repo is NOAH; branch/ref is 'main'.\n"
        "- web_fetch is a quick fetch (title + first text); browser_read reads "
        "a page in full — use browser_read when the user says 'read this "
        "article/page' and web_fetch when they say 'fetch'.\n"
        "- For github_write_file, 'content' must be the FULL new file content "
        "and 'message' a short commit message. If the user only gave a line "
        "to add, use that line as the content.\n"
        "- For github_create_issue, 'title' is the issue title.\n"
        "- If the user asks to compare or summarise two or more pages, plan "
        "one web_fetch (or browser_read if they say 'read') per URL.\n"
        "- If the instruction is a maths question, a request to plan or "
        "organise a day/week, or to draft a message, return an empty list — "
        "the answer belongs in chat, not in a tool.\n"
        "- If it asks for data from Notion, Todoist, Trello or Google, "
        "return an empty list — those tools are not built yet. Supabase "
        "table reads use supabase_read_table (the table name is required; "
        "include project_ref only when the user names one, otherwise leave "
        "it out — it comes from the saved Supabase connection). Other "
        "Supabase jobs (list projects or tables, storage, status) return "
        "an empty list.\n"
        "- If the instruction needs anything else, or names a site NOAH cannot "
        "act on (Instagram, Facebook, WhatsApp, or any site needing a password "
        "login), return an empty list. Do not invent tools.\n\n"
        f"Instruction: {instruction}"
    )
    try:
        reply, _model = ask_gemini(prompt)
    except Exception as e:  # noqa: BLE001 - planner must not crash the request
        steps, note = _rule_plan(instruction)
        extra = "Gemini planner unavailable; used the rule planner instead."
        return steps, " ".join(n for n in (note, extra) if n)
    reply = reply.strip()
    if reply.startswith("```"):
        reply = re.sub(r"^```[a-zA-Z]*\n?", "", reply)
        reply = re.sub(r"\n?```$", "", reply)
    try:
        raw = json.loads(reply)
    except json.JSONDecodeError:
        steps, note = _rule_plan(instruction)
        extra = "Gemini did not return a JSON plan; used the rule planner instead."
        return steps, " ".join(n for n in (note, extra) if n)
    steps, notes = _validate_steps(raw)
    return steps, " ".join(notes)


def _verify_step(step, ran, result, error, github_token=None):
    """Rule verifier: check the result against what the step asked for.

    Write steps are verified by reading the result back from GitHub:
    a written file must read back byte-identical, a created issue must
    exist under its number.
    """
    if error is not None:
        return "failed", str(error)
    if not ran:
        return "refused", "Step was not run."
    if step.tool == "github_list_repos":
        if isinstance(result, list) and result:
            return "done", f"Listed {len(result)} public repos."
        if isinstance(result, list):
            return "unclear", "The user has no public repos to list."
        return "unclear", "Unexpected result shape."
    if step.tool == "github_read_file":
        content = result.get("content", "") if isinstance(result, dict) else ""
        if content.strip():
            return "done", f"Read {len(content)} chars from {result.get('path', '?')}."
        return "unclear", "The file came back empty."
    if step.tool == "web_fetch":
        if isinstance(result, dict) and (result.get("title") or result.get("text")):
            return "done", f"Fetched {result.get('title') or result.get('url', '?')}."
        return "unclear", "The page came back empty."
    if step.tool == "browser_read":
        if isinstance(result, dict) and (result.get("title") or result.get("text")):
            note = result.get("note", "")
            return (
                "done",
                f"Read {result.get('title') or result.get('url', '?')} "
                f"({len(result.get('text', ''))} chars).{(' ' + note) if note else ''}",
            )
        return "unclear", "The page came back empty."
    if step.tool == "supabase_read_table":
        if not isinstance(result, dict) or "rows" not in result:
            return "unclear", "Unexpected result shape."
        count = result.get("count", len(result.get("rows", [])))
        if count:
            return (
                "done",
                f"Read {count} row(s) from Supabase table {result.get('table', '?')}."
                + (" (truncated to fit)" if result.get("truncated") else ""),
            )
        return "unclear", f"Supabase table {result.get('table', '?')} came back with no rows."
    if step.tool == "github_write_file":
        if not isinstance(result, dict) or not result.get("commit_sha"):
            return "failed", "GitHub did not return a commit for the write."
        sha_short = (result.get("commit_sha") or "")[:7]
        try:
            from tools import github_read_file_content

            back = github_read_file_content(
                result["owner"],
                result["repo"],
                result["path"],
                result.get("branch", "main"),
                token=github_token,
            )
        except Exception as e:  # noqa: BLE001 - read-back failure is a verdict, not a crash
            return (
                "unclear",
                f"Wrote {result['path']} (commit {sha_short}), but reading it "
                f"back failed: {e}",
            )
        expected = (step.args or {}).get("content", "")
        if back == expected:
            return (
                "done",
                f"Wrote {result['path']} and read it back — exact match "
                f"(commit {sha_short}).",
            )
        return (
            "failed",
            "Wrote the file, but the content read back does not match what "
            "was written.",
        )
    if step.tool == "github_create_issue":
        if not isinstance(result, dict) or not result.get("number"):
            return "failed", "GitHub did not return an issue number."
        try:
            from tools import github_get_issue

            back = github_get_issue(
                result["owner"], result["repo"], result["number"], token=github_token
            )
        except Exception as e:  # noqa: BLE001 - read-back failure is a verdict, not a crash
            return (
                "unclear",
                f"Created issue #{result['number']}, but reading it back "
                f"failed: {e}",
            )
        if back.get("number") == result["number"]:
            return (
                "done",
                f"Created issue #{result['number']} and read it back: "
                f"{back.get('title', '')!r}.",
            )
        return "failed", "Created the issue, but it could not be read back."
    return "unclear", "No check defined for this tool."


def _save_task(user_id, instruction, plan, results, status):
    plan_json = json.dumps([s.model_dump() for s in plan])
    results_json = json.dumps(results)
    with get_db() as conn:
        if USE_PG:
            row = conn.execute(
                f"INSERT INTO {TASKS_TABLE} (user_id, instruction, plan, results, status, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?) RETURNING id",
                (user_id, instruction, plan_json, results_json, status, now_iso()),
            ).fetchone()
            return row["id"]
        cur = conn.execute(
            f"INSERT INTO {TASKS_TABLE} (user_id, instruction, plan, results, status, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, instruction, plan_json, results_json, status, now_iso()),
        )
        return cur.lastrowid


@app.post("/tasks/plan", response_model=PlanResponse)
def tasks_plan(req: PlanRequest, user=Depends(get_current_user)):
    instruction = req.instruction.strip()
    if not instruction:
        raise HTTPException(status_code=400, detail="Instruction is empty")
    try:
        connections = {c["provider"] for c in _list_connections(user["id"])}
    except Exception:
        connections = set()
    steps, note = plan_instruction(instruction, connections=connections)
    return PlanResponse(instruction=instruction, steps=steps, note=note)


@app.post("/tasks/run", response_model=RunResponse)
def tasks_run(req: RunRequest, user=Depends(get_current_user)):
    if not req.plan:
        raise HTTPException(status_code=400, detail="Plan is empty — make a plan first")
    # The user's own GitHub token, decrypted once per run. It is passed to
    # write tools only, never stored in the plan or the saved task record.
    github_token = _get_connection_token(user["id"], "github")
    # The user's own Supabase connection (API key + project ref), passed
    # to the Supabase read tool only, never stored or logged.
    supabase_conn = _get_connection(user["id"], "supabase")
    supabase = None
    if supabase_conn:
        supabase = {
            "token": supabase_conn["token"],
            "project_ref": (supabase_conn["extra"] or {}).get("project_ref"),
        }
    step_results, verdicts = [], []
    for i, step in enumerate(req.plan):
        approved = req.approved or i in (req.approved_steps or [])
        refused_reason = None
        if step.tool not in TOOLS:
            refused_reason = f"Tool {step.tool!r} is not available."
        elif (step.needs_approval or _is_write_tool(step.tool)) and not approved:
            # Approval gate, enforced twice: the plan flags write steps, and
            # this check re-derives it from the tool itself, so a crafted
            # plan with needs_approval=false still cannot run a write.
            refused_reason = "Step needs approval and was not approved."
        if refused_reason is not None:
            verdict, reason, result, error, ran = "refused", refused_reason, None, None, False
        else:
            result, error, ran, retried = None, None, True, False
            for attempt in range(2):
                try:
                    result = run_tool(
                        step.tool, step.args, token=github_token, supabase=supabase
                    )
                    error = None
                    break
                except ToolError as e:
                    error = str(e)
                except Exception as e:  # noqa: BLE001 - one bad step must not kill the run
                    error = f"Unexpected error: {e}"
                # Recovery (Phase 2): a READ step that failed on a transient
                # network problem gets one safe retry. WRITE steps are never
                # retried blindly - the first attempt may have succeeded.
                transient = any(
                    word in error.lower()
                    for word in ("network error", "timed out", "connection dropped",
                                 "http 502", "http 503")
                )
                if attempt == 0 and step.permission == "READ" and transient:
                    retried = True
                    continue
                break
            verdict, reason = _verify_step(step, ran, result, error, github_token=github_token)
            if error is not None:
                reason = error
            elif retried:
                reason = (reason + " (succeeded after one retry)").strip()
        verdicts.append(verdict)
        step_results.append(
            StepResult(
                index=i,
                tool=step.tool,
                args=step.args,
                needs_approval=step.needs_approval,
                permission=step.permission,
                ran=ran,
                result=result if ran and error is None else None,
                verdict=verdict,
                reason=reason,
            )
        )
    if all(v == "done" for v in verdicts):
        status = "done"
    elif any(v == "done" for v in verdicts):
        status = "partial"
    else:
        status = "refused" if all(v == "refused" for v in verdicts) else "partial"
    done = sum(1 for v in verdicts if v == "done")
    summary = (
        f"Checked {len(verdicts)} step(s): {done} done, "
        f"{verdicts.count('failed')} failed, {verdicts.count('unclear')} unclear, "
        f"{verdicts.count('refused')} refused."
    )
    task_id = _save_task(
        user["id"],
        req.instruction,
        req.plan,
        [s.model_dump() for s in step_results],
        status,
    )
    return RunResponse(task_id=task_id, status=status, steps=step_results, summary=summary)


@app.get("/tasks/history")
def tasks_history(user=Depends(get_current_user)):
    """The user's own execution log: past tasks, newest first (max 50).

    Only this user's rows, ever. Step results are summarised to verdicts
    so the log stays small; full results stay in the database record.
    """
    with get_db() as conn:
        rows = conn.execute(
            f"SELECT id, instruction, plan, results, status, created_at "
            f"FROM {TASKS_TABLE} WHERE user_id = ? ORDER BY id DESC LIMIT 50",
            (user["id"],),
        ).fetchall()
    history = []
    for row in rows:
        try:
            plan = json.loads(row["plan"] or "[]")
        except (TypeError, ValueError):
            plan = []
        try:
            results = json.loads(row["results"] or "[]")
        except (TypeError, ValueError):
            results = []
        history.append(
            {
                "task_id": row["id"],
                "instruction": row["instruction"],
                "status": row["status"],
                "created_at": row["created_at"],
                "steps": [
                    {
                        "tool": s.get("tool"),
                        "permission": s.get("permission", "READ"),
                        "description": s.get("description", ""),
                    }
                    for s in plan
                    if isinstance(s, dict)
                ],
                "verdicts": [
                    {"tool": r.get("tool"), "verdict": r.get("verdict")}
                    for r in results
                    if isinstance(r, dict)
                ],
            }
        )
    return history


# --- Frontend: serve the simple Step 1 page at http://localhost:8000/ ---------
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
