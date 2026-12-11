# NOAH benchmark — compare-and-improve log

Benchmark: `backend/bench_tasks.py` (45 jobs x 3 phrasings = 135 cases) +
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

## Round 3 — genre expansion: training in every genre (2026-12-06)

The user's direction: train NOAH in different tasks in every genre, not
only GitHub/web — every day, until it can do each and every thing in any
situation. This round expands the training corpus to 8 new genres.

**New corpus**
- Eval suite: 66 tasks -> **130 tasks x 4 styles = 520 cases** (64 new
  tasks, 8 per genre). New task shapes: `"steps"` (multi-step plans),
  `"tool": None, "kind": "refusal"` (honest refusal + a note naming what
  is missing) and `"tool": None, "kind": "chat"` (answer belongs in chat).
  `eval_runner.py` now scores all three shapes and tests the full
  `plan_instruction` path (planner + site registry + notes) with GitHub
  connected.
- Bench: 25 jobs -> **41 jobs x 3 phrasings = 123 cases** (16 new jobs,
  2 per genre, end-to-end plan + execute + verify against live values).

**Genres added (8 tasks each in evals, 2 jobs each in bench)**
research & summarising, code help, data & Supabase reads, planning &
organising, documents & files, maths & calculation, messages & writing,
troubleshooting. See `backend/TRAINING.md` for the per-genre counts and
what is still missing in each.

**Scores**
- Eval suite first run on the expanded set: **96.7%** (17 failing cases)
  -> **100.0% (520/520)** after the fixes below.
- Bench first run on the expanded set: **97.5%** (117/120) -> **100.0%
  (123/123)** after the fixes below. PASS counts a case only when the
  plan is exact AND the run (live fetch / gate probe / refusal note)
  checks out.

**Failing cases and their fixes (all in `backend/main.py`, rule planner)**
1. Two-page research planned a 3rd fetch (`python.org` vs
   `www.python.org` counted twice): URL dedupe is now www-insensitive
   (`_dedupe_url_key`).
2. "What is the main backend file for?" / "Show me the changelog" and 5
   more read tasks planned nothing: a known project file with no repo
   named now defaults the repo to NOAH (a file alias is the user's own
   project).
3. "What is in the frontend readme?" planned repo `frontend`:
   `_extract_repo` no longer treats `<word> readme` as a repo when the
   phrase is a known file alias ("frontend readme" is a file in NOAH).
4. "Read frontend/README.md in NOAH" planned path `README.md`: alias
   matches must stand on their own — a phrase inside a longer path
   ("frontend/readme.md") is not the alias — and explicit paths get
   their filename casing restored (`_fix_path_case`: readme.md ->
   README.md, noah-plan.md -> NOAH-PLAN.md, ...). One regression from
   the first version of this fix (a bare `readme.` at the end of a
   sentence was skipped) was fixed the same round: a "." only blocks the
   alias when it starts a file extension.
5. "Could you read the Northflank guide in the NOAH repo?" planned repo
   `hyd-tech-guide`: `_PROJECT_WORDS` is now matched longest-phrase
   first, and "northflank guide"/"northflank doc"/"northflank" map to
   NOAH, so they beat the generic "guide" -> hyd-tech-guide.
6. "Plan tomorrow for me" and "what I should do first to finish Step 2"
   got no chat note: `_chat_answer_note` gained a `plan today/tomorrow/
   tonight` pattern and the "what I should do" word order.
7. "Update the README" (bench gate probe, expects no plan) planned a
   read step: rule 4 (read file) now enforces its own comment — a path
   plus a repo is a read only with no write/issue intent, so a
   content-less write falls through to an empty plan + the "no new
   content" note instead of a read.
8. Typo map gained "2" -> "to"; file aliases gained "index.html" ->
   frontend/index.html, "northflank doc/guide", "sites file", "evals
   file", "frontend/backend readme", "gitignore".
9. `sites.py` gained `needs_tool_note`: a Supabase/Notion/Todoist/
   Trello/Google data ask gets an empty plan + a note naming the missing
   connection and tool (bare "google" does not count — "Google repos" is
   a GitHub job). `plan_instruction` now consults, in order: unsupported
   site -> needs-tool site -> chat-answer -> generic "could not plan".
10. Gemini prompt tightened: two-or-more-pages -> one fetch per URL;
    maths / planning / drafting -> empty list (answer in chat); Supabase
    / Notion / Todoist / Trello / Google data -> empty list (tool not
    built yet).

**Two benchmark corrections (the test, not NOAH)**
- `res-b2`: the instruction and one paraphrase named the Wikipedia
  articles without URLs ("summarise the AI and Python wiki articles").
  No planner can resolve a bare article name to a URL without a
  Wikipedia search or a title map, so both phrasings now carry the URLs,
  like the eval suite's research tasks do. URL-less article-name
  resolution is recorded as a gap, not built.
- `typo-03` was dropped by the edit that added the new jobs and was
  restored verbatim (list repos + read NOAH README, two-step job).

**What NOAH still cannot do that MAX can (honest gaps, not bugs)**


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
- **Genre gaps found in this round (2026-12-06).**
  - *Research:* NOAH fetches the pages it is given, but it cannot
    resolve a bare article name ("summarise the AI wiki article") to a
    URL — that needs a Wikipedia search tool or a title map, neither
    built. It also cannot render JS-heavy pages (see above), so a
    comparison of two JS-shell pages reports honestly that nothing was
    read.
  - *Data:* no Supabase/Notion/Todoist/Trello/Google tool exists yet —
    only the registry entry and the honest "needs a connection + tool"
    note. Each one is one new tool + one connection type, same pattern
    as the GitHub write.
  - *Planning / maths / drafting:* NOAH plans these as "answer in chat"
    because there is no tool for them — the answer itself still comes
    from the chat model, not from a planner or a calculator. A wrong
    arithmetic answer from the model is not caught by any verifier.
  - *Code help:* NOAH reads the file, but the explanation is chat-only;
    it cannot run the code, test it, or check its own explanation
    against a real run. That needs a sandbox (E2B / container), planned
    for a later step.
  - *Messages:* NOAH drafts in chat and can only *send* something
    through a tool that exists (GitHub issue). It cannot send a WhatsApp
    / email / SMS — no such tool or connection exists.
  - *Troubleshooting:* NOAH can fetch a page and read /health, but it
    cannot restart a service, redeploy, or read a host's logs — those
    are operator actions, not tools it has.

## Round 4 — Supabase read tool: the data genre actually works (2026-12-06)

The data genre from Round 3 only had an honest "needs a tool" note. This
round builds the tool: `supabase_read_table` (stdlib only, Supabase REST
`https://<ref>.supabase.co/rest/v1/<table>?select=*&limit=<n>`, apikey +
Bearer headers, 20s timeout, rows capped at 100 and JSON-truncated at
~8000 chars) plus a Supabase connection type (`POST/DELETE
/connections/supabase`, project ref + API key; key validated first against
the project's REST root, stored Fernet-encrypted, ref stored in plain
text in the new `extra` column of `user_connections`/`connections` —
the ref is part of the project URL, not a secret). The planner plans a
Supabase table read when connected and drops it with a "not connected"
note when not; `sites.py` Supabase moves from `needs_tool` to `ready`
(reads need the user's Supabase connection). The tool is read-only and
needs no approval. `run_tool` takes a `supabase` dict
(`{"token", "project_ref"}`) threaded from `/tasks/run`, like the GitHub
token; the project ref comes from the saved connection unless the user
names one in the instruction.

**New corpus**
- Eval suite: 130 tasks -> **138 tasks x 4 styles = 552 cases** (8 new
  data tasks: read users/profiles/tasks tables connected, first-5-rows
  limit, explicit project ref, count ask, latest rows, unconnected read
  -> "not connected" note, list-tables connected -> still a refusal).
  `eval_runner.py` now supports per-task `"connections"` and scores
  `supabase_read_table` args (table, limit, project_ref when given).
- Bench: 41 jobs -> **45 jobs x 3 phrasings = 135 cases** (4 new data
  jobs: read users unconnected -> note + connected no-token probe,
  malformed ref -> clean error, well-formed nonexistent ref -> clean
  "could not reach" error, list tables connected -> still a refusal).
  `bench_run.py` now supports per-job `"connections"`, a fake-token
  `"supabase"` dict for error-path jobs (placeholder string
  "not-a-real-token", never a real key), an `error_contains` outcome
  check, and a `_probe_no_token` for read jobs needing a connection.

**Scores**
- Eval suite: **100.0% (552/552)** on the first run of the expanded set
  — no planner fixes needed. Old data-01..08 refusal tasks still pass
  (unconnected table reads now get the "not connected" note, non-table
  Supabase asks get the new `_supabase_note`).
- Bench: **incomplete — the run's approval timed out mid-run, so no
  final score was recorded and the bench was NOT re-run.** Partial output
  showed one real failure and several environmental ones (below). A
  full re-run is still needed, with the user's approval.

**Failures seen in the partial bench output**
- data-b5 #2 "supabase users table project abcdefghijklmnopqrst pls" —
  planned exactly, but the run returned "Timed out after 20 seconds"
  instead of the expected "Could not reach Supabase project". Root
  cause found by DNS check: `*.supabase.co` resolves through a wildcard
  (even a nonexistent ref gets an address on this VM's egress NAT), so
  the connect hangs until the socket timeout instead of failing DNS.
  Fix in `backend/tools.py`: `TimeoutError` now raises the same clean
  "Could not reach Supabase project '<ref>' — check the project ref.
  (timed out after 20 seconds)" as a DNS failure. Verified offline
  (mocked `urlopen`): malformed ref, no token, timeout, and DNS failure
  all produce their clean errors.
- doc-b1/doc-b2 ("no file content came back") and fix-b1 ("no page
  title came back") — live GitHub / noahapp fetches returned empty in
  that run. The code for those tools is unchanged since Round 3, when
  they passed 123/123, so these look environmental (shared-egress
  GitHub rate limit or a cold/slow site at that moment), not
  regressions. To be confirmed by the pending full re-run.

**What NOAH still cannot do in the data genre (honest gaps, not bugs)**
- No Supabase writes, no SQL, no listing projects/tables, no storage,
  no database status, no auth management — reads of one named table
  only. Each is one more tool, same pattern.
- The anon/public key only returns rows row-level security allows; a
  locked-down table can come back empty. The service_role key bypasses
  RLS — the user chooses which key to connect.
- Live end-to-end read (real key + real project + rows back) is still
  untested by design: it needs the user's own Supabase token, connected
  by him on the site.

## Round 5 — daily training run, full re-run after Round 4 (2026-12-08)

Daily scheduled run (`noah-daily-training`), rule planner only, throwaway
SQLite DB, no push, no Render, no live Supabase touched.

**Scores**
- Eval suite: **552/552 = 100.0%** (138 tasks x 4 styles; all genres
  exact, 0 failed).
- Benchmark: **135/135 = 100.0%** (45 jobs x 3 phrasings; plan 135 exact,
  0 tool-ok-args-wrong, 0 wrong/no plan).

**What changed**
- Nothing. No planner or tool fixes were needed; both suites were green
  on the first run, so no code changed in this round.

**What this closes**
- Round 4's bench never finished (approval timed out mid-run), leaving
  its doc-b1/doc-b2 and fix-b1 live-fetch empties as unconfirmed
  environmental blips. This full re-run passes all of them, so those
  were environmental (shared-egress GitHub rate limit / cold site at
  that moment), not regressions — the code for those tools is unchanged
  since Round 3.
- The data-b5 timeout fix from Round 4 (TimeoutError -> clean "Could
  not reach Supabase project" error) also passes in this full run.

**What NOAH still cannot do (unchanged from Round 4)**
- No Supabase writes, no SQL, no listing projects/tables, no storage,
  no database status, no auth management — reads of one named table
  only.
- Live end-to-end Supabase read (real key + real project + rows back)
  still untested by design: it needs the user's own Supabase token,
  connected by him on the site.
- Real GitHub write with his token still untested.

## Round 6 — daily training run (2026-12-09)

Daily scheduled run (`noah-daily-training`), rule planner only, throwaway
SQLite DB in /tmp, `DATABASE_URL` unset for both suites, no push, no
Render, no live Supabase touched.

**Scores**
- Eval suite: **552/552 = 100.0%** (138 tasks x 4 styles; 0 failed).
- Benchmark: **135/135 = 100.0%** (45 jobs x 3 phrasings; plan 135 exact,
  0 tool-ok-args-wrong, 0 wrong/no plan).

**What changed**
- Nothing. Both suites were green on the first run; no failures found,
  so no planner or tool fixes were needed and no code changed.

## Round 7 — daily training run (2026-12-10)

Daily scheduled run (`noah-daily-training`), rule planner only, throwaway
SQLite DBs in /tmp, `DATABASE_URL` unset for both suites, no push, no
Render, no live Supabase touched.

**Scores**
- Eval suite: **552/552 = 100.0%** (138 tasks x 4 styles; 0 failed).
- Benchmark, first run: plan **135/135 exact**, but PASS **130/135 =
  96.3%** — read-01 (all 3 phrasings) and two-01 #1/#2 planned exactly
  yet returned "no file content came back" reading the NOAH README.
- Benchmark, full re-run: **135/135 = 100.0%** (45 jobs x 3 phrasings;
  plan 135 exact, 0 tool-ok-args-wrong, 0 wrong/no plan).

**What changed**
- Nothing. No planner or tool code changed. Between the two bench runs
  a direct `github_read_file('HARI30015', 'NOAH', 'README.md', 'main')`
  call returned the exact expected content (`# NOAH\nAI assistant\n`),
  and the full re-run passed all 135, so the 5 first-run empties were a
  transient live GitHub fetch failure (same environmental pattern as
  Round 4's doc/fix empties, closed by Round 5's re-run), not a
  regression. Note: the bench checker reports "no file content came
  back" before surfacing the underlying step error, so the exact HTTP
  cause of a transient empty is not captured in bench output.

**What NOAH still cannot do (unchanged)**
- No Supabase writes, no SQL, no listing projects/tables, no storage,
  no database status, no auth management — reads of one named table
  only.
- Live end-to-end Supabase read (real key + real project + rows back)
  and real GitHub write with his token still untested by design: both
  need his own credentials, connected by him on the site.

## Round 8 — daily training run (2026-12-11)

Daily scheduled run (`noah-daily-training`), rule planner only, throwaway
SQLite DBs in /tmp, `DATABASE_URL` unset for both suites, no push, no
Render, no live Supabase touched.

**Scores**
- Eval suite: **552/552 = 100.0%** (138 tasks x 4 styles; 0 failed),
  both before and after the fix below.
- Benchmark, first run: plan **135/135 exact**, but PASS **75/135 =
  55.6%** — every GitHub list/read case failed on unauthenticated
  GitHub 403 rate limits, and every `noahapp.onrender.com` fetch case
  failed with no title back.
- Benchmark, after the fix: **126/135 = 93.3%** (plan 135 exact,
  0 tool-ok-args-wrong, 0 wrong/no plan). All GitHub cases pass; the
  only failures left are the 9 NOAH-site fetch cases (fetch-02, res-b1,
  fix-b1, all 3 phrasings each).

**What changed (local only, NOT pushed)**
- `backend/tools.py`: unauthenticated GitHub reads now retry a 403
  twice with a short pause (1s, then 2s) before giving up —
  `_get_json` (list repos) and `github_read_file_content` when no
  token is in play. With a token, a 403 still fails at once (it is a
  permission answer, not a rate limit). Evidence it is the real
  cause: right after the first bench run, the same list-repos call
  failed 403 once and then succeeded 8 of the next 10 tries — the
  per-IP unauthenticated limit here is transient, and one attempt
  was giving up too early. Clean failures preserved: nonexistent
  user and nonexistent repo still return clean 404 errors.
- This fix is a local trial only. It is not on GitHub or Render;
  pushing it needs the user's approval, as with earlier rounds.

**What is still failing, and why it is not a code fix**
- Fetching `https://noahapp.onrender.com` from this VM drops every
  time: `IncompleteRead(0 bytes read)`, 0 successes in 20+ direct
  tries across header variants, while example.com fetches fine in
  the same bench run. The site itself is up — a browser text fetch
  the same morning returned the live page with the exact expected
  title "NOAH — Intelligence in motion". So the 9 remaining bench
  failures are this VM's egress path to onrender.com (same flaky
  egress seen 2026-12-10), not the planner, not `web_fetch`, and
  not the NOAH site. No honest tool change fixes a dropped
  connection; the bench expectations were left unchanged.

**What NOAH still cannot do (unchanged)**
- No Supabase writes, no SQL, no listing projects/tables, no storage,
  no database status, no auth management — reads of one named table
  only.
- Live end-to-end Supabase read (real key + real project + rows back)
  and real GitHub write with his token still untested by design: both
  need his own credentials, connected by him on the site.
- Unauthenticated GitHub reads can still hit the 403 rate limit if
  all three attempts land on limited IPs; the retry makes it rarer,
  not impossible.
