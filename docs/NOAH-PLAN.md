# NOAH — plan (best picks, 2026-11-30)

NOAH is a separate public AI assistant. Muse is the helper to build it,
not NOAH's backend.

## Best-pick stack
- Frontend: Next.js + TypeScript
- Backend: Python + FastAPI + Pydantic AI
- Model first: Gemini free tier, stronger paid model later only for hard jobs
- Auth/data: Appwrite for login, PostgreSQL for data
- Tools: MCP for all tools
- Code running: safe sandbox (E2B), never on the main server
- Hosting: Render, web + worker separate
- Watching: Langfuse

## Steps
1. Login + chat (this starter) — 3-5 days
2. Manual execution — GitHub, projects, websites — tools + approval gate
3. 24-hour engine — last, needs an always-on host (paid Render ~$7/month,
   free hosting sleeps after 15 minutes)

## Manual execution rule
Planner understands what the user said, typed tools do it, risky steps
ask the user first, then a verifier checks the work before saying "done".
No big model is trained from scratch.

## GitHub
- Repo: HARI30015/NOAH, public, main branch
- Issues: Login + chat, Manual execution, 24-hour engine
