# NOAH frontend — Step 1 (done, simple version)

Plain HTML/CSS/JS in `index.html` — login / sign up, chat, history,
token saved in localStorage. It talks to the backend at
http://localhost:8000 (or the same server when served from the backend).

This simple page is on purpose for Step 1. It is replaced by a
Next.js + TypeScript app later — the backend API (`/auth/*`, `/chat`,
`/chat/history`) stays the same, so the frontend can be swapped
without touching the backend.
