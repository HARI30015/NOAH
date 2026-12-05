"""NOAH - Step 1 backend: login + chat.

Small and readable on purpose. Three ideas only:
  1. Auth - email + password, hashed, JWT token. Stored in SQLite.
  2. Chat - asks Gemini (free tier) if a key is set, else says so clearly.
  3. History - every chat message is saved per user in SQLite.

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
import hashlib
import os
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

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


def get_db():
    """Open a fresh connection. Each request gets its own."""
    if USE_PG:
        raw = psycopg.connect(DATABASE_URL, row_factory=dict_row)
        return _Conn(raw, True)
    raw = sqlite3.connect(DB_PATH)
    raw.row_factory = sqlite3.Row
    return _Conn(raw, False)


def init_db():
    id_col = "id SERIAL PRIMARY KEY" if USE_PG else "id INTEGER PRIMARY KEY AUTOINCREMENT"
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


init_db()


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
    return {"status": "ok", "service": "NOAH", "step": "1-login-chat"}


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


# --- Frontend: serve the simple Step 1 page at http://localhost:8000/ ---------
if FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIR), html=True), name="frontend")
