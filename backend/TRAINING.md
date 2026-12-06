# NOAH training — every genre, every day

NOAH is trained the way the user asked: in different tasks in every
genre, not only GitHub/web, re-run every day until it can do each and
every thing in any situation. Training here does **not** mean training a
model from scratch — it means giving NOAH tools, clear rules, example
tasks in many phrasings, and a test that catches every failure, then
fixing the failures. The two suites are the training loop.

## The two suites

| Suite | What it tests | Size (2026-12-06) |
|---|---|---|
| `eval_runner.py` (planner-only) | `plan_instruction` — does the planner pick the right tool, args, or the right honest note, for each phrasing? | **138 tasks x 4 styles = 552 cases** |
| `bench_run.py` (end-to-end) | plan + execute + verify against live reference values (or gate probes / refusal notes) | **45 jobs x 3 phrasings = 135 cases** |

Run them from `backend/` with the venv, no live `DATABASE_URL`:

```bash
.venv/bin/python eval_runner.py        # 552 cases, rule planner
.venv/bin/python bench_run.py --rule   # 135 cases, live calls cached per run
```

Both print a pass rate and the failing cases. Fix the planner
(`backend/main.py`) the same way the earlier rounds did — parsing,
defaults, refusal notes — and re-run until both are green. The bench
also has a `--gemini` mode (needs `GEMINI_API_KEY`); the Gemini planner
is the one that generalises to unseen phrasings, the rule planner is
the fallback.

## Genres covered

Original genres (2026-12-06, rounds 0–2): GitHub list/read/write/issue,
web fetch / browser read, unsupported-site refusal, vague jobs, typos.

Genre expansion (2026-12-06, round 3) — 8 new genres, 8 eval tasks and
2 bench jobs each:

| Genre | Eval tasks (cases) | Bench jobs (cases) | What NOAH does today |
|---|---|---|---|
| Research & summarising | 8 (32) | 2 (6) | Fetches 2 pages (one `web_fetch`/`browser_read` step per URL) so the chat can compare/summarise them |
| Code help | 8 (32) | 2 (6) | Reads the file (`github_read_file`); the explanation itself stays in chat |
| Data & Supabase reads | 16 (64) | 6 (18) | Reads one table (`supabase_read_table`, needs the user's Supabase connection: project ref + API key); listing projects/tables, storage and status still only get the honest note |
| Planning & organising | 8 (32) | 2 (6) | **No tool** — empty plan + note: the plan belongs in chat |
| Documents & files | 8 (32) | 2 (6) | Reads a project doc (`github_read_file`, e.g. `docs/NOAH-PLAN.md`); summary stays in chat |
| Maths & calculation | 8 (32) | 2 (6) | **No tool** — empty plan + note: the answer belongs in chat |
| Messages & writing | 8 (32) | 2 (6) | Drafts in chat; `github_create_issue` only when the user says "create an issue" |
| Troubleshooting | 8 (32) | 2 (6) | Checks a site with `web_fetch`/`browser_read` (page title proves it is up; `/health` the same way) |

Totals: eval 138 tasks / 552 cases (66 original + 64 genre + 8 Supabase-read), bench 45 jobs / 135 cases (25 original + 16 genre + 4 Supabase-read). Eval 100% on 2026-12-06 (552/552, rule planner); bench re-run pending — the Round 4 run's approval timed out mid-run, see `BENCH_RESULTS.md`.

## What is still missing, per genre

- **Research:** cannot resolve a bare article name ("summarise the AI
  wiki article") to a URL — needs a Wikipedia search tool or a title
  map. Cannot render JavaScript-heavy pages — `browser_read` is plain
  HTTP only, so JS-shell pages report honestly that nothing was read.
  Real rendering needs Playwright (not installed) and a bigger host
  than free Render.
- **Code help:** reads the file but cannot run it, test it, or check
  its explanation against a real run. That needs a code sandbox (E2B /
  container), planned for a later step.
- **Data:** reads one Supabase table (`supabase_read_table`, needs the
  user's Supabase connection). No writes, no SQL, no listing projects or
  tables, no storage, no database status, no auth management. Notion /
  Todoist / Trello / Google still have no tool at all — only registry
  entries in `sites.py` and the honest note. Each one is one new tool +
  one connection type, the same pattern as the GitHub write.
- **Planning:** the plan is chat-only — no calendar, no dates saved,
  no reminders. A dated plan is words, not a scheduled thing.
- **Documents:** only GitHub-hosted project docs can be read. Local
  files, private drives, and PDFs the user has not uploaded are not
  reachable.
- **Maths:** no calculator tool — the answer comes from the chat model
  and no verifier checks the arithmetic.
- **Messages:** drafting is chat-only; the only thing NOAH can actually
  *send* is a GitHub issue (through the existing tool). No WhatsApp,
  email, or SMS tool or connection exists.
- **Troubleshooting:** can check a site is up, but cannot restart a
  service, redeploy it, or read its logs — those are operator actions,
  not tools NOAH has.

And the standing limits, in every genre: no password/OTP/CAPTCHA
sign-ins, no unconnected accounts, no login-gated / bank / payment
sites, no "did you mean" for typo'd repo names yet, repo lists stop at
the first 100 for huge accounts, and vague jobs get an empty plan + a
note asking for the missing detail instead of a guessed tool.

## Daily training (the idea)

1. Re-run both suites every day. New failures are the training signal.
2. When a failure appears, fix the planner (or add the missing note /
   tool), never the test — unless the test itself was unfair (a
   paraphrase no planner could answer, e.g. a URL-less article name),
   in which case fix the test and record the gap here.
3. When the user asks NOAH something new in any genre, add it as a task
   (4 paraphrase styles) and a bench job (3 phrasings) before fixing —
   the corpus grows with real use, and the suites stop regressions.
4. Keep every expected outcome honest about what NOAH can actually do
   today. A refusal note naming what it would take is a pass; a fake
   tool call is a failure.
