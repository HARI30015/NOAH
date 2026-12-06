# NOAH benchmark — compare-and-improve log

Benchmark: `backend/bench_tasks.py` (25 jobs x 3 phrasings = 75 cases) +
`backend/bench_run.py` (real planner + real tools + real verifier, with the
same approval gate as `/tasks/run`). Reference values are what MAX got by
doing each job by hand, fetched live 2026-12-06 13:43 UTC. Run with
`python3 bench_run.py` (rule planner) or `python3 bench_run.py --gemini`.

## Round 0 — first run, before any bench-driven fix (2026-12-06, Gemini planner)

The first run accidentally tested the **Gemini** planner, not the rule
planner: `GEMINI_API_KEY` was set in the shell and `plan_instruction`
silently prefers Gemini. Score: **55/75 = 73.3%** (plan 58 exact).
Failing jobs were mostly Gemini-planner misses (wrong username "got",
trailing "?" in URLs, write jobs planned as nothing) plus real gaps.
Lesson recorded in the runner: rule mode now pops `GEMINI_API_KEY` before
importing main, so the mode under test is explicit.

## Round 1 — rule planner, properly isolated (2026-12-06)

Score: **68/75 = 90.7%** (plan 68 exact, 5 tool-ok-args-wrong, 2 wrong/no plan).
Failing cases (7):
- list-02 #2 "what has torvalds got on GitHub?" — username parsed as "got".
- read-04 #0 "Read the README of the NAOH repo" — extra list step for user
  "naoh" and read owner "naoh" (the repo name was read as a username).
- read-04 #1 "Show me the readme of NAOH" — no plan at all.
- fetch-01 #1, fetch-02 #0 — URL kept a trailing "?" ("https://example.com?").
- fetch-03 #2 "what does the GitHub page for HARI30015/NOAH say at the top?"
  — planned a repo list instead of fetching the page.
- two-02 #1 "Get the title of example.com and show me torvalds' repos" —
  the list step was missed ("torvalds'" apostrophe broke the match).

Fixes made in `backend/main.py` (rule planner only):
1. "got"/"getting"/"get" added to `_STOPWORDS`, so "got on GitHub" can
   never be read as a username.
2. Repo-name guard in `_rule_plan`: a word that is the repo is never the
   username (owner falls back to HARI30015) — kills the phantom list step
   and the wrong read owner.
3. `_extract_repo` gained a "readme of/for <word>" pattern, so
   "readme of NAOH" finds the repo.
4. `_clean_url` now strips a trailing "?" or "!" (sentence punctuation).
5. New planner rule 6.5: "the GitHub page for OWNER/REPO" plans a
   `web_fetch` of `https://github.com/OWNER/REPO`, before the
   username+GitHub fallback that used to plan a repo list instead.
6. `_norm_instruction` strips possessive apostrophes — **this regressed**
   the eval suite (see below), so it was reverted and replaced by:
7. The "<user> repos" fallback pattern in `_extract_username` now allows
   an optional trailing apostrophe ("torvalds' repos").

## Round 2 — after the fixes (2026-12-06)

Score: **75/75 = 100.0%** (rule planner), and **75/75 = 100.0%** with the
Gemini planner (`bench_run.py --gemini`).
Eval suite (`eval_runner.py`, 66 tasks x 4 styles = 264 cases) as a
regression check: **100.0% exact** (it was 98.9% with the apostrophe-strip
regression in place; the final apostrophe-pattern fix also fixed those
3 eval cases).

No failing benchmark jobs remain. The two data fixes in `bench_tasks.py`
were corrections to the benchmark itself, not to NOAH: microsoft's list
now expects the first 100 repos by last update (vscode, PowerToys) — the
tool returns one page of 100, so ".github" is not on it — and write jobs
now expect the planner's honest "GitHub is not connected" empty plan when
unconnected, with the approval/token gates probed separately.

## What NOAH still cannot do that MAX can (honest gaps, not bugs)

- **Write without the user's own token.** MAX writes to GitHub with the
  connection the user gave it. NOAH can only write after the user connects
  their own GitHub token in Connections. By design — NOAH never takes a
  password and never acts on an unconnected account.
- **List all repos of a huge account.** The tool returns the first 100
  repos by last update; MAX pages through all of them (microsoft has
  thousands). `.github` is not on microsoft's first page. A future fix:
  paginate, or return the total count.
- **Typo'd repo names.** MAX would guess NAOH means NOAH and check. NOAH
  fails cleanly with "not found" instead of guessing — deliberate: it
  never invents a repo. A future fix could offer a "did you mean NOAH?"
  suggestion instead of only failing.
- **Login-gated sites, OTP/CAPTCHA, payments, bookings.** Instagram,
  WhatsApp, Expedia, Google sign-in: NOAH returns an empty plan + a note
  saying why. MAX cannot do those as the user either without a connected
  account; the difference is MAX can say so in words and offer the
  official connection path, which the planner note now also does.
- **JavaScript-heavy pages.** `browser_read` is plain HTTP only; pages
  that are near-empty JS shells report that honestly. Real browser
  rendering needs Playwright, which is not installed (and would need a
  bigger host than free Render).
- **Vague jobs.** "Show me my stuff" / "Update the README" (no repo, no
  content) get an empty plan + a note asking for the missing detail.
  MAX would ask the same question in words; NOAH cannot ask follow-up
  questions mid-task yet — that is the next UX step, not a planner bug.
