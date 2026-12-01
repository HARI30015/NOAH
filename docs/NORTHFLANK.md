# NOAH on Northflank — free, always on

Northflank Sandbox is free, no card needed, services do not sleep.
It gives up to $20 of resources a month, 2 services, 2 jobs, 1 database.

Use one small service only: nf-compute-50 (0.5 vCPU, 1 GB) is about
$12/month, so it fits inside the free $20. Do NOT add a second service
or a database yet — that would go over the free credit.

## Deploy taps (you do these in your browser, I cannot sign in as you)

1. Go to northflank.com, sign up / sign in, create a project.
2. Create a Service > from GitHub repo HARI30015/NOAH, branch main.
3. Build: Dockerfile at the repo root (`Dockerfile`). No other build file needed.
4. Port: 8000. Health check path: `/health`
5. Compute: nf-compute-50 (0.5 vCPU, 1 GB).
6. Environment variables — set these in Northflank, never in a file:
   - `GEMINI_MODEL` = `gemini-2.5-flash`
   - `GEMINI_API_KEY` = your free Gemini key from Google AI Studio
   - `NOAH_JWT_SECRET` = a long random value (make one, keep it secret)
   - Optional: `NOAH_DB` = `/app/backend/noah.db` (default already)
7. Deploy. Open the service URL Northflank gives you.
   `/health` should say `{"status":"ok","service":"NOAH",...}`
   The opening page is at `/`, login/chat at `/chat.html`.

## Limits to know

- Free Sandbox is for hobby/demo, no uptime SLA.
- SQLite lives inside the container: accounts + chat history can reset
  if the service is rebuilt/redeployed. A real database (Postgres) is
  a later step, not needed for this first live version.
- Free Render (`render.yaml` in this repo) is the fallback: it sleeps
  after 15 minutes idle. Northflank Sandbox does not sleep.
