# NOAH backend — Step 1 (done)

Python + FastAPI. Login + chat, with chat history saved per user.

## How to run locally

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Open http://localhost:8000/ — the simple chat page is served there.
Or open `../frontend/index.html` in a browser (it calls http://localhost:8000).

## Gemini key (needed for real answers)

Get a free key at Google AI Studio (aistudio.google.com) — never paste
a key in chat and never commit one in a file. Set it in your shell:

```bash
export GEMINI_API_KEY="your-key-here"
export GEMINI_MODEL="gemini-2.5-flash"   # optional, this is the default
```

Without a key, `/chat` still works but replies with a clear "no key set"
message instead of a Gemini answer. That is on purpose.

For production, also set a long random `NOAH_JWT_SECRET`. Locally the
default dev secret is fine for testing only.

## Endpoints

| Method | Path | What it does |
|---|---|---|
| GET | `/health` | `{"status": "ok", ...}` |
| POST | `/auth/signup` | `{email, password}` → `{token, email}` |
| POST | `/auth/login` | `{email, password}` → `{token, email}` |
| GET | `/auth/me` | Needs `Authorization: Bearer <token>` |
| POST | `/chat` | Needs token. `{message}` → `{reply, model}` |
| GET | `/chat/history` | Needs token. Your saved messages. |

## Data

SQLite file `backend/noah.db` (created on first run). It holds users
(salted + hashed passwords, never plain text) and chat messages.
It is in `.gitignore` — never commit it.
