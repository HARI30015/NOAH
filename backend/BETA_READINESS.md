# NOAH — public beta readiness

Written 2026-12-27 (Phase 10). Local only, NOT pushed, NOT live.
Honest go / no-go per gate. A gate is GO only when it is true today,
not when it will be true after a push or a deploy.

## Gates

| Gate | Status | Evidence / what is left |
|---|---|---|
| Code pushed to GitHub | **NO-GO** | All of Phases 2–10 are local only. Push needs his explicit yes per push. |
| Site live on Render | **NO-GO** | noahapp.onrender.com suspended for billing since 2026-12-17; returns by itself 2027-01-01. |
| Gemini key works | **NO-GO** | Key invalid since 2026-12-11. He must create a new key in Google AI Studio and set GEMINI_API_KEY on the Render service himself, never typing it in chat. Until then chat answers from the rule planner + memory only. |
| Sign-up / log-in works | GO (local) | Email + password, JWT, tested locally every phase. Live re-check needed 2027-01-01. |
| Approval gate holds | GO (local) | Writes / HIGH-IMPACT / DELETE gated, re-derived server-side; 174 hard cases + 467-variant adversarial prober green. |
| Rate limits | GO (local) | Per-minute limits on auth/chat/tasks/connections + GET reads (Phase 8), 429s verified. Per-process memory — fine on one free-tier instance. |
| Beta fair-use daily caps | GO (local) | Phase 10: 100 chats + 50 task runs per user per day, counted in the DB, honest 429 naming the limit and the reset. test_phase10.py G7–G9. |
| Beta feedback channel | GO (local) | Phase 10: POST/GET /feedback, per-user only, secrets refused, chat-page box. test_phase10.py G5–G6. |
| Landing page says "beta" honestly | GO (local) | Phase 10: #beta section + nav link, names the limits and the feedback box. test_phase10.py G3. |
| Sandbox safe for strangers | GO (local) | bwrap + fresh network namespace, 15 s / 256 MB / 64→1024 procs; refuses honestly when bwrap is missing. Untested on Render's host — if bwrap cannot run there, run_code reports itself unavailable instead of running uncontained. |
| Browser rendering on the host | UNKNOWN | Playwright + Chromium/Firefox installed in the Dockerfile; whether a headless browser runs on Render's 512 MB free tier is untested. render_page reports itself unavailable if it cannot launch. |
| NOAH_JWT_SECRET set on Render | UNKNOWN | He must check. If unset, the next deploy still works (random per-process secret, Phase 8), but logins will not survive restarts until he sets it. |
| Real GitHub write with his token | UNTESTED | By design: needs his own token, connected by him on the site. |
| Real Supabase read/insert with his key | UNTESTED | By design: needs his own key, connected by him on the site. |
| MAX configuration wired in | NO | Built (21/21 self-tests) but not wired into planner/chat — awaiting his say-so. Beta ships without it. |

## Known beta issues to fix before opening

- "list my private repos" plans a plain public repo list with no note
  — the list tool only sees public repos, so the private half is
  silently answered with public data (open gap since 2026-12-27).
  A beta user will hit this. Fix: with no GitHub connected, say
  private repos need a connected token; with one connected, list
  private repos too or say so.
- No delete tool, no reminders, no changing a saved fact except
  "change my X to Y" — all honest refusals today, fine for a beta,
  but the beta page should not promise them (it does not).
- In-memory rate limits are per process; a chunked body with no
  Content-Length bypasses the size middleware (field caps still apply).
  Both recorded in Phase 8.

## Verdict

**NOT ready to open today.** The product side is ready locally —
feedback, caps, limits, gates, pages — but the beta cannot open
while the code is unpushed, the site is suspended, and the model key
is dead. The three opening moves, in order, are his: (1) approve the
push, (2) Render returns 2027-01-01, (3) set a new GEMINI_API_KEY
himself. After that, one live pass — sign up, chat, plan + approve +
run, feedback, cap message — and the beta opens.
