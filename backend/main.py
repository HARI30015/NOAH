"""NOAH - Step 1 backend: login + chat. Step 2b: GitHub write.

Step 1: auth, Gemini chat, history. Step 2a adds a planner (/tasks/plan),
read-only tools (/tasks/run) behind an approval gate, a verifier, and a
tasks table. Step 2b adds GitHub write: per-user GitHub tokens, stored
encrypted (Fernet, key from NOAH_JWT_SECRET), plus github_write_file and
github_create_issue — both always approval-gated and verified by reading
back. A token is never returned by any endpoint and never logged.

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
import json
import logging
import os
import re
import secrets
import socket
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from tools import TOOLS, ToolError, run_tool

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
        connections_table = "user_connections" if USE_PG else "connections"
        conn.execute(
            f"""CREATE TABLE IF NOT EXISTS {connections_table} (
                   {id_col},
                   user_id INTEGER NOT NULL,
                   provider TEXT NOT NULL,
                   token_enc TEXT NOT NULL,
                   created_at TEXT NOT NULL,
                   FOREIGN KEY (user_id) REFERENCES users (id),
                   UNIQUE (user_id, provider))"""
        )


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


def _save_connection(user_id, provider, token):
    token_enc = _encrypt_token(token)
    with get_db() as conn:
        existing = conn.execute(
            f"SELECT id FROM {CONNECTIONS_TABLE} WHERE user_id = ? AND provider = ?",
            (user_id, provider),
        ).fetchone()
        if existing:
            conn.execute(
                f"UPDATE {CONNECTIONS_TABLE} SET token_enc = ?, created_at = ? WHERE id = ?",
                (token_enc, now_iso(), existing["id"]),
            )
        else:
            conn.execute(
                f"INSERT INTO {CONNECTIONS_TABLE} (user_id, provider, token_enc, created_at) "
                "VALUES (?, ?, ?, ?)",
                (user_id, provider, token_enc, now_iso()),
            )


def _get_connection_token(user_id, provider):
    """Decrypted token for this user, or None when not connected."""
    with get_db() as conn:
        row = conn.execute(
            f"SELECT token_enc FROM {CONNECTIONS_TABLE} WHERE user_id = ? AND provider = ?",
            (user_id, provider),
        ).fetchone()
    if row is None:
        return None
    return _decrypt_token(row["token_enc"])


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
    with get_db() as conn:
        row = conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()
    if row is None or not check_password(req.password, row["salt"], row["password_hash"]):
        raise HTTPException(status_code=401, detail="Wrong email or password")
    return AuthResponse(token=make_token(row["id"], email), email=email)


class ConnectionRequest(BaseModel):
    token: str


class ConnectionResponse(BaseModel):
    provider: str
    created_at: str
    github_login: str | None = None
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
    except Exception as e:  # noqa: BLE001 - show the real error, don't crash
        reply = f"Gemini call failed: {e}. Check the key and try again."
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
    description: str = ""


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


def _rule_plan(instruction):
    """Deterministic planner used when no Gemini key is set (local tests)."""
    text = instruction.strip()
    low = text.lower()
    steps, notes = [], []

    url_match = re.search(r"https?://\S+", text)
    user_match = re.search(r"(?:user|of|for)\s+([A-Za-z0-9][A-Za-z0-9-]{0,38})", text)
    username = None
    if "hari" in low:
        username = "HARI30015"
    elif user_match and user_match.group(1).lower() != "noah":
        # "of NOAH" names the repo, not a user — never treat the repo name
        # as a GitHub username, or every step points at NOAH/NOAH.
        username = user_match.group(1)
    repo_match = re.search(r"\b([A-Za-z0-9_.-]+)\s+repo\b", text, re.IGNORECASE)
    repo = None
    if "noah" in low:
        repo = "NOAH"
    elif repo_match:
        repo = repo_match.group(1)

    if re.search(r"\b(list|show|what)\b.*\brepos?\b", low) or (
        re.search(r"\brepos?\b", low) and username
    ):
        if username:
            steps.append(
                TaskStep(
                    tool="github_list_repos",
                    args={"username": username},
                    description=_describe_step("github_list_repos", {"username": username}),
                )
            )
    if "readme" in low:
        if repo:
            args = {
                "owner": username or "HARI30015",
                "repo": repo,
                "path": "README.md",
                "ref": "main",
            }
            steps.append(
                TaskStep(
                    tool="github_read_file", args=args, description=_describe_step("github_read_file", args)
                )
            )
    if url_match:
        args = {"url": url_match.group(0).rstrip(".,)")}
        steps.append(
            TaskStep(tool="web_fetch", args=args, description=_describe_step("web_fetch", args))
        )

    # Step 2b (write tools): always approval-gated. Content comes from a
    # quoted string in the instruction; without one the step is still
    # planned (needs_approval=true) but the tool refuses at run time and
    # says what to add — the planner never invents file content.
    quoted = re.search(r'"([^"]+)"', text)
    if repo and "issue" in low and re.search(r"\b(create|open|file|new)\b", low):
        if quoted:
            title = quoted.group(1)
        else:
            title = re.sub(
                r"(?i)^.*?\bissue\b\s*(in|on|for|to|about)?\s*", "", text
            ).strip() or text
        args = {
            "owner": username or "HARI30015",
            "repo": repo,
            "title": title,
            "body": "",
        }
        steps.append(
            TaskStep(
                tool="github_create_issue",
                args=args,
                needs_approval=True,
                description=_describe_step("github_create_issue", args),
            )
        )
    if repo and "readme" in low and re.search(r"\b(update|write|edit|change|add)\b", low):
        args = {
            "owner": username or "HARI30015",
            "repo": repo,
            "path": "README.md",
            "content": quoted.group(1) if quoted else None,
            "message": "Update README via NOAH",
            "branch": "main",
        }
        steps.append(
            TaskStep(
                tool="github_write_file",
                args=args,
                needs_approval=True,
                description=_describe_step("github_write_file", args),
            )
        )
        if not quoted:
            notes.append(
                "No new content was given for the README write — put the exact "
                'line in quotes, e.g. update the README to add "Hello from NOAH".'
            )

    if not steps:
        notes.append(
            "I can't do that with the tools I have yet. This slice has "
            "read-only GitHub (list public repos, read a file from a public repo), "
            "fetching a public web page, and — with GitHub connected and your "
            "approval — writing a file or creating an issue in a repo."
        )
    return steps, " ".join(notes)


def plan_instruction(instruction):
    """Ask Gemini for a plan; fall back to rules when no key is set."""
    if not os.environ.get("GEMINI_API_KEY", ""):
        return _rule_plan(instruction)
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
        "Reply with JSON ONLY: a list of objects, each with keys "
        '"tool", "args" (object), "needs_approval" (true for github_write_file '
        'and github_create_issue, false for the read-only tools), '
        '"description" (one short line). For github_write_file, "content" must '
        "be the FULL new file content and \"message\" a short commit message. "
        "If the instruction needs anything else, return an empty list. "
        "Do not invent tools.\n\n"
        f"Instruction: {instruction}"
    )
    try:
        reply, _model = ask_gemini(prompt)
    except Exception as e:  # noqa: BLE001 - planner must not crash the request
        steps, notes = _rule_plan(instruction)
        notes.append(f"Gemini planner failed ({e}); used the rule planner instead.")
        return steps, " ".join(notes)
    reply = reply.strip()
    if reply.startswith("```"):
        reply = re.sub(r"^```[a-zA-Z]*\n?", "", reply)
        reply = re.sub(r"\n?```$", "", reply)
    try:
        raw = json.loads(reply)
    except json.JSONDecodeError:
        steps, notes = _rule_plan(instruction)
        notes.append("Gemini did not return a JSON plan; used the rule planner instead.")
        return steps, " ".join(notes)
    steps, notes = _validate_steps(raw)
    if not steps and not notes:
        notes.append("No usable steps could be planned from that instruction.")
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
    steps, note = plan_instruction(instruction)
    return PlanResponse(instruction=instruction, steps=steps, note=note)


@app.post("/tasks/run", response_model=RunResponse)
def tasks_run(req: RunRequest, user=Depends(get_current_user)):
    if not req.plan:
        raise HTTPException(status_code=400, detail="Plan is empty — make a plan first")
    # The user's own GitHub token, decrypted once per run. It is passed to
    # write tools only, never stored in the plan or the saved task record.
    github_token = _get_connection_token(user["id"], "github")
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
            try:
                result, error, ran = run_tool(step.tool, step.args, token=github_token), None, True
            except ToolError as e:
                result, error, ran = None, str(e), True
            except Exception as e:  # noqa: BLE001 - one bad step must not kill the run
                result, error, ran = None, f"Unexpected error: {e}", True
            verdict, reason = _verify_step(step, ran, result, error, github_token=github_token)
            if error is not None:
                reason = error
        verdicts.append(verdict)
        step_results.append(
            StepResult(
                index=i,
                tool=step.tool,
                args=step.args,
                needs_approval=step.needs_approval,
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


# --- Frontend: serve the simple Step 1 page at http://localhost:8000/ ---------
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
