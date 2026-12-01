# NOAH frontend

- `index.html` — opening page (user-supplied, 2026-12-01): NOAH wordmark,
  "Make it *real.*", prompt box "What should NOAH make real?", 3D horse
  scene. Prompt posts to `/chat` with the saved `noah_token`; if not
  logged in it asks you to log in first.
- `chat.html` — Step 1 login + chat page (sign up / log in, history).
  Linked from the opening page nav as Login.

Next.js replaces these later; the API (`/auth/*`, `/chat`) stays the same.
