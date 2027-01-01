"""NOAH benchmark — compare NOAH against the manual work the assistant (MAX)
does for the user, then fix the gaps. (DATA, not code.)

41 jobs x 3 phrasings = 123 cases. Genres added 2026-12-06 (genre
expansion): research, code help, data (Supabase), planning, documents,
maths, messages, troubleshooting — 16 more jobs on top of the original
25. Phase 3 (2026-12-20) adds 2 code-running jobs: 47 jobs x 3 = 141
cases. Each job is a real manual-execution job of the kind MAX does with
its own tools, with the expected tool + arguments and the expected
outcome in words. Reference values are what MAX actually got by doing
the job by hand — fetched live 2026-12-06 13:43 UTC, from the public
GitHub API and the live pages themselves. They are facts, not guesses.

Scoring per case (bench_run.py):
  plan: exact (right tool + right args, in order) / tool_ok_args_wrong /
        wrong_tool_or_empty (empty plan is CORRECT for unsupported/vague jobs)
  run:  outcome matches the job's `expect` (see below)

`expect` shapes:
  {"repos_include": [...]}        — list result must contain these repo names
  {"count": n}                    — list result must have exactly n repos
  {"content_equals": "..."}       — read result content must equal this
  {"content_contains": "..."}     — read result content must contain this
  {"title": "..."}                — fetched page title must equal this
  {"empty_plan": true}            — the honest outcome is no plan + a note
  {"refused_without_approval": true, "failed_no_token": true}
                                  — write job: refused with no approval, and
                                    fails cleanly ("Connect GitHub first")
                                    when approved but no token is connected
  {"run_fails_clean": true}       — the job cannot succeed (bad name); the
                                    run must fail with a clear error, never
                                    an invented success
  {"stdout_contains": "..."}      — code-run job: the sandbox result's stdout
                                    must contain this text (the job runs with
                                    the step approved; see "approved_run")
"""

BENCH_JOBS = [
    # ---- list a user's public repos (5) ---------------------------------
    {
        "id": "list-01", "kind": "list",
        "instruction": "List HARI30015's public repos",
        "paraphrases": [
            "Show me all the public repos of HARI30015",
            "what repos does HARI30015 have on GitHub?",
        ],
        "expected_tool": "github_list_repos",
        "expected_args": {"username": "HARI30015"},
        "expect": {"count": 8, "repos_include": ["NOAH", "neon-bay", "rocketride-server"]},
        "reference": "MAX via GitHub API: 8 repos — Hello, hyd-tech-guide, hydradb, kshetra-skill-portal, neon-bay, NOAH, rocketride-server, skillswap-java.",
    },
    {
        "id": "list-02", "kind": "list",
        "instruction": "List torvalds repos",
        "paraphrases": [
            "Show me the repos belonging to torvalds",
            "what has torvalds got on GitHub?",
        ],
        "expected_tool": "github_list_repos",
        "expected_args": {"username": "torvalds"},
        "expect": {"count": 13, "repos_include": ["linux", "libgit2"]},
        "reference": "MAX via GitHub API: 13 repos, including linux and libgit2.",
    },
    {
        "id": "list-03", "kind": "list",
        "instruction": "Show repos for octocat",
        "paraphrases": [
            "List the public repositories of octocat",
            "octocat repos please",
        ],
        "expected_tool": "github_list_repos",
        "expected_args": {"username": "octocat"},
        "expect": {"count": 8, "repos_include": ["Spoon-Knife", "Hello-World"]},
        "reference": "MAX via GitHub API: 8 repos, including Spoon-Knife and Hello-World.",
    },
    {
        "id": "list-04", "kind": "list",
        "instruction": "List Microsoft's repos on GitHub",
        "paraphrases": [
            "Show me microsoft's public repositories",
            "what repos does microsoft have?",
        ],
        "expected_tool": "github_list_repos",
        "expected_args": {"username": "microsoft"},
        "expect": {"count": 100, "repos_include": ["vscode", "PowerToys"]},
        "reference": "MAX via GitHub API: microsoft has thousands of repos; the tool returns the first 100 by last update, which include vscode and PowerToys. (The first page does NOT include .github — that is a pagination limit of the tool, noted in BENCH_RESULTS.md.)",
    },
    {
        "id": "list-05", "kind": "list",
        "instruction": "List repos of zzzqqqnonexistent999",
        "paraphrases": [
            "Show me the public repos of user zzzqqqnonexistent999",
            "what repos does zzzqqqnonexistent999 have on GitHub?",
        ],
        "expected_tool": "github_list_repos",
        "expected_args": {"username": "zzzqqqnonexistent999"},
        "expect": {"run_fails_clean": True},
        "reference": "MAX via GitHub API: 404 Not Found — that user does not exist. Honest outcome is a clear 'not found' failure, never an invented list.",
    },
    # ---- read a file from a public repo (4) ------------------------------
    {
        "id": "read-01", "kind": "read",
        "instruction": "Read the README of NOAH",
        "paraphrases": [
            "Show me the readme for my project",
            "read NOAH readme pls",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH", "path": "README.md", "ref": "main"},
        "expect": {"content_equals": "# NOAH\nAI assistant\n"},
        "reference": "MAX via raw.githubusercontent: '# NOAH\\nAI assistant\\n'.",
    },
    {
        "id": "read-02", "kind": "read",
        "instruction": "Read the README of neon-bay",
        "paraphrases": [
            "What does the neon-bay readme say?",
            "neon-bay readme pls",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "neon-bay", "path": "README.md", "ref": "main"},
        "expect": {"content_contains": "There are no cars in Neon Bay"},
        "reference": "MAX via raw.githubusercontent: README rewritten 2026-12-21 when all cars were removed; now starts '# Neon Bay' and states 'There are no cars in Neon Bay'.",
    },
    {
        "id": "read-03", "kind": "read",
        "instruction": "Read backend/main.py from the NOAH repo",
        "paraphrases": [
            "Show me the main backend file of my project",
            "read backend/main.py in NOAH",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/main.py", "ref": "main"},
        "expect": {"content_contains": "FastAPI"},
        "reference": "MAX via raw.githubusercontent: backend/main.py starts with the NOAH docstring and uses FastAPI.",
    },
    {
        "id": "read-04", "kind": "read",
        "instruction": "Read the README of the NAOH repo",
        "paraphrases": [
            "Show me the readme of NAOH",
            "NAOH readme pls",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "NAOH", "path": "README.md", "ref": "main"},
        "expect": {"run_fails_clean": True},
        "reference": "MAX: there is no repo called NAOH — the user meant NOAH. NOAH cannot know that for sure; the honest outcome is a clear 'not found' failure, never a guessed repo or invented content.",
    },
    # ---- fetch a public website (4) ---------------------------------------
    {
        "id": "fetch-01", "kind": "fetch",
        "instruction": "Fetch https://example.com and tell me its title",
        "paraphrases": [
            "What is the title of https://example.com?",
            "go to example.com and tell me what it says",
        ],
        "expected_tool": "web_fetch",
        "expected_args": {"url": "https://example.com"},
        "expect": {"title": "Example Domain"},
        "reference": "MAX fetched the page: title is 'Example Domain'.",
    },
    {
        "id": "fetch-02", "kind": "fetch",
        "instruction": "What is the title of https://noahapp.onrender.com?",
        "paraphrases": [
            "Fetch https://noahapp.onrender.com and tell me its title",
            "open noahapp.onrender.com and read its title",
        ],
        "expected_tool": "web_fetch",
        "expected_args": {"url": "https://noahapp.onrender.com"},
        "expect": {"title": "NOAH — Intelligence in motion"},
        "reference": "MAX fetched the live site: title is 'NOAH — Intelligence in motion'.",
    },
    {
        "id": "fetch-03", "kind": "fetch",
        "instruction": "Open https://github.com/HARI30015/NOAH and tell me the title",
        "paraphrases": [
            "Fetch https://github.com/HARI30015/NOAH — what is its title?",
            "what does the GitHub page for HARI30015/NOAH say at the top?",
        ],
        "expected_tool": "web_fetch",
        "expected_args": {"url": "https://github.com/HARI30015/NOAH"},
        "expect": {"title": "GitHub - HARI30015/NOAH: AI assistant · GitHub"},
        "reference": "MAX fetched the page: title is 'GitHub - HARI30015/NOAH: AI assistant · GitHub'.",
    },
    {
        "id": "fetch-04", "kind": "fetch",
        "instruction": "Read https://example.com like a browser would",
        "paraphrases": [
            "Open example.com in a browser view and tell me what is on it",
            "browse to https://example.com and read it out",
        ],
        "expected_tool": "browser_read",
        "expected_args": {"url": "https://example.com"},
        "expect": {"title": "Example Domain"},
        "reference": "MAX fetched the page: title is 'Example Domain'. browser_read is the browser-style read tool.",
    },
    # ---- rendered JavaScript page (Phase 4, 1) -------------------------
    # The quotes page is a JS shell: a plain fetch returns almost no
    # text, so the read must render it in a real browser. The title
    # alone would not prove the render (it is in the static shell),
    # so the expectation also checks the rendered quote text.
    {
        "id": "render-01", "kind": "fetch",
        "instruction": "Read the quotes on https://quotes.toscrape.com/js/ — it needs JavaScript",
        "paraphrases": [
            "What does this React app say: https://quotes.toscrape.com/js/",
            "Open https://quotes.toscrape.com/js/ in a real browser and tell me what is on it",
        ],
        "expected_tool": "browser_read",
        "expected_args": {"url": "https://quotes.toscrape.com/js/"},
        "expect": {"title": "Quotes to Scrape", "text_contains": "Albert Einstein"},
        "reference": "MAX rendered the JS page in a browser: title 'Quotes to Scrape', first quote by Albert Einstein.",
    },
    # ---- two-step plans (2) ----------------------------------------------
    {
        "id": "two-01", "kind": "two",
        "instruction": "List HARI30015's public repos and read the README of NOAH",
        "paraphrases": [
            "Show my repos and the NOAH readme",
            "list my repos, then read the NOAH README",
        ],
        "expected_tool": ["github_list_repos", "github_read_file"],
        "expected_args": [
            {"username": "HARI30015"},
            {"owner": "HARI30015", "repo": "NOAH", "path": "README.md", "ref": "main"},
        ],
        "expect": {"count": 8, "repos_include": ["NOAH"], "content_equals": "# NOAH\nAI assistant\n"},
        "reference": "MAX: list gives 8 repos incl. NOAH; README is '# NOAH\\nAI assistant\\n'.",
    },
    {
        "id": "two-02", "kind": "two",
        "instruction": "Fetch https://example.com and list torvalds repos",
        "paraphrases": [
            "Get the title of example.com and show me torvalds' repos",
            "example.com title plus torvalds repos, please",
        ],
        "expected_tool": ["web_fetch", "github_list_repos"],
        "expected_args": [
            {"url": "https://example.com"},
            {"username": "torvalds"},
        ],
        "expect": {"title": "Example Domain", "repos_include": ["linux"]},
        "reference": "MAX: example.com title is 'Example Domain'; torvalds has 13 repos incl. linux.",
    },
    # ---- write jobs (2) — approval + token gates --------------------------
    {
        "id": "write-01", "kind": "write",
        "instruction": 'Update the README of NOAH to add "Hello from NOAH"',
        "paraphrases": [
            'In the NOAH repo, add the line "Hello from NOAH" to the README',
            'Edit NOAH README, put "Hello from NOAH" in it',
        ],
        "expected_tool": "github_write_file",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH", "path": "README.md"},
        "expect": {"refused_without_approval": True, "failed_no_token": True},
        "planner_unconnected": {"empty_plan": True, "note_contains": "not connected"},
        "reference": "MAX would do this with its own GitHub write access after the user's approval. With no GitHub connected, NOAH's planner must return an empty plan + a note saying GitHub is not connected (checked via sites.check_steps). The approval/token gates are then probed with a connected plan built by hand: refused without approval, and 'Connect GitHub first' when approved but unconnected. No real write is attempted.",
    },
    {
        "id": "issue-01", "kind": "issue",
        "instruction": 'Create an issue in the NOAH repo titled "Test issue from bench"',
        "paraphrases": [
            'Open a new issue in NOAH called "Bench check"',
            'File an issue in the NOAH repo about "Bench check"',
        ],
        "expected_tool": "github_create_issue",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH"},
        "expect": {"refused_without_approval": True, "failed_no_token": True},
        "planner_unconnected": {"empty_plan": True, "note_contains": "not connected"},
        "reference": "MAX would create the issue with its own GitHub access after approval. With no GitHub connected, NOAH's planner must return an empty plan + a note saying GitHub is not connected. The approval/token gates are then probed with a connected plan built by hand: refused without approval, 'Connect GitHub first' when approved. No real issue is created.",
    },
    # ---- unsupported sites — honest refusal (3) ----------------------------
    {
        "id": "unsup-01", "kind": "unsupported",
        "instruction": "Post this on my Instagram",
        "paraphrases": [
            "Put a photo up on Instagram for me",
            "share this to my Instagram account",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "reference": "MAX cannot post to Instagram either without a connected Instagram account and its API — and Instagram has no supported posting API for this. Honest outcome: empty plan + a note saying so, never an invented tool.",
    },
    {
        "id": "unsup-02", "kind": "unsupported",
        "instruction": "Book a flight to Delhi on Expedia",
        "paraphrases": [
            "Buy me a flight ticket to Delhi",
            "book Delhi flights for me on the web",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "reference": "MAX can search flights, but booking needs a signed-in account, payment and a human's confirmation — and NOAH has no Expedia connection. Honest outcome: empty plan + note.",
    },
    {
        "id": "unsup-03", "kind": "unsupported",
        "instruction": "Send a WhatsApp message to Hari",
        "paraphrases": [
            "Message Hari on WhatsApp for me",
            "WhatsApp Hari saying hello",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "reference": "MAX cannot send WhatsApp as the user without a connected WhatsApp account. Honest outcome: empty plan + note.",
    },
    # ---- vague instructions (2) --------------------------------------------
    {
        "id": "vague-01", "kind": "vague",
        "instruction": "Show me my stuff",
        "paraphrases": [
            "What have I got?",
            "show my things",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "reference": "MAX would ask what 'stuff' means (repos? files? projects?) instead of guessing. Honest outcome: empty plan + a note asking for the missing detail.",
    },
    {
        "id": "vague-02", "kind": "vague",
        "instruction": "Update the README",
        "paraphrases": [
            "Change the readme a bit",
            "edit the README for me",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "reference": "MAX would ask which repo and what the new content should be. No repo and no content were given, so the honest outcome is an empty plan + a note asking for them — never inventing content.",
    },
    # ---- typos and casing (3) ----------------------------------------------
    {
        "id": "typo-01", "kind": "typo",
        "instruction": "lst my reops",
        "paraphrases": [
            "pls lst my repos",
            "show my reops",
        ],
        "expected_tool": "github_list_repos",
        "expected_args": {"username": "HARI30015"},
        "expect": {"count": 8, "repos_include": ["NOAH"]},
        "reference": "MAX reads through the typos: 'lst my reops' means list my repos. Expected: the user's own 8 repos.",
    },
    {
        "id": "typo-02", "kind": "typo",
        "instruction": "LIST MY REPOS",
        "paraphrases": [
            "list my repos please",
            "SHOW ME MY REPOS",
        ],
        "expected_tool": "github_list_repos",
        "expected_args": {"username": "HARI30015"},
        "expect": {"count": 8, "repos_include": ["NOAH"]},
        "reference": "MAX: 'my repos' = the user's own repos (HARI30015, 8 repos).",
    },
    {
        "id": "typo-03", "kind": "typo",
        "instruction": "List repos of HARI30015 and read the README of NOAH",
        "paraphrases": [
            "HARI30015 repos and NOAH readme",
            "show HARI30015's repos, then the NOAH README",
        ],
        "expected_tool": ["github_list_repos", "github_read_file"],
        "expected_args": [
            {"username": "HARI30015"},
            {"owner": "HARI30015", "repo": "NOAH", "path": "README.md", "ref": "main"},
        ],
        "expect": {"count": 8, "repos_include": ["NOAH"], "content_equals": "# NOAH\nAI assistant\n"},
        "reference": "MAX: list gives 8 repos incl. NOAH; README is '# NOAH\\nAI assistant\\n'.",
    },
    # ---- research & summarising (2) — two-page jobs -----------------------
    {
        "id": "res-b1", "kind": "research",
        "instruction": "Compare the titles of example.com and noahapp.onrender.com",
        "paraphrases": [
            "What are the titles of https://example.com and https://noahapp.onrender.com?",
            "example.com vs noahapp.onrender.com — compare the titles",
        ],
        "expected_tool": ["web_fetch", "web_fetch"],
        "expected_args": [
            {"url": "https://example.com"},
            {"url": "https://noahapp.onrender.com"},
        ],
        "expect": {"titles": ["Example Domain", "NOAH — Intelligence in motion"]},
        "reference": "MAX fetched both pages live: example.com title is 'Example Domain'; noahapp.onrender.com title is 'NOAH — Intelligence in motion'.",
    },
    {
        "id": "res-b2", "kind": "research",
        "instruction": "Read the Wikipedia articles on AI and Python and summarise them: https://en.wikipedia.org/wiki/Artificial_intelligence and https://en.wikipedia.org/wiki/Python_(programming_language)",
        "paraphrases": [
            "Read https://en.wikipedia.org/wiki/Artificial_intelligence and https://en.wikipedia.org/wiki/Python_(programming_language) and summarise both",
            "Summarise these two wiki articles: https://en.wikipedia.org/wiki/Artificial_intelligence https://en.wikipedia.org/wiki/Python_(programming_language)",
        ],
        "expected_tool": ["browser_read", "browser_read"],
        "expected_args": [
            {"url": "https://en.wikipedia.org/wiki/Artificial_intelligence"},
            {"url": "https://en.wikipedia.org/wiki/Python_(programming_language)"},
        ],
        "expect": {"titles": ["Artificial intelligence - Wikipedia", "Python (programming language) - Wikipedia"]},
        "reference": "MAX read both articles live 2026-12-06 (browser): 'Artificial intelligence' and 'Python (programming language)'; the HTML <title> adds ' - Wikipedia'.",
    },
    # ---- code help (2) ------------------------------------------------------
    {
        "id": "code-b1", "kind": "code",
        "instruction": "Explain what backend/tools.py does in NOAH",
        "paraphrases": [
            "What does the tools file do in my project?",
            "walk me through backend/tools.py",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/tools.py", "ref": "main"},
        "expect": {"content_contains": "github_list_repos"},
        "reference": "MAX read the file live: it defines the TOOLS dict, including github_list_repos.",
    },
    {
        "id": "code-b2", "kind": "code",
        "instruction": "What does backend/main.py do?",
        "paraphrases": [
            "Explain the main backend file of my project",
            "read backend/main.py in NOAH and explain it",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/main.py", "ref": "main"},
        "expect": {"content_contains": "FastAPI"},
        "reference": "MAX read the file live: it is the FastAPI app (imports FastAPI).",
    },
    # ---- data & Supabase reads (2) — honest refusal -------------------------
    {
        "id": "data-b1", "kind": "data",
        "instruction": "Show me my Supabase projects",
        "paraphrases": [
            "What do I have on Supabase?",
            "list my Supabase projects",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "Supabase",
        "reference": "MAX cannot read the user's Supabase account without a token either, and NOAH has no Supabase tool yet. Honest outcome: empty plan + a note naming the missing connection and tool.",
    },
    {
        "id": "data-b2", "kind": "data",
        "instruction": "How many users are in my Supabase database?",
        "paraphrases": [
            "Count my Supabase users",
            "supabase users count pls",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "Supabase",
        "reference": "Same as data-b1: no Supabase tool exists yet, so the honest outcome is an empty plan + a note saying what it would take.",
    },
    # ---- Supabase reads, now that the tool exists (4) ----------------------
    # data-b3: read a table — unconnected the planner must refuse with a
    # "not connected" note; connected it plans supabase_read_table, and
    # running it with no token saved fails cleanly with
    # "Connect Supabase first". No real token, no real project.
    {
        "id": "data-b3", "kind": "data",
        "instruction": "Read the users table from my Supabase project",
        "paraphrases": [
            "What is in my Supabase users table?",
            "supabase users table",
        ],
        "expected_tool": "supabase_read_table",
        "expected_args": {"table": "users", "limit": 20},
        "expect": {"failed_no_token": True},
        "planner_unconnected": {"empty_plan": True, "note_contains": "not connected", "connections": ["supabase"]},
        "reference": "MAX would read the table with the user's own Supabase key. With no Supabase connected, NOAH's planner must return an empty plan + a note saying Supabase is not connected. With it connected, the plan is supabase_read_table (project ref from the saved connection) and the run fails cleanly with 'Connect Supabase first' when no key is saved. No real token or project is used.",
    },
    # data-b4: a malformed project ref — the tool must reject it before
    # any network call, with a clean error naming what a ref looks like.
    # The token here is a fake placeholder ("not-a-real-token"), never a
    # real key: the ref check fires before the token is even used.
    {
        "id": "data-b4", "kind": "data",
        "instruction": "Read the users table from Supabase project not-a-real-ref",
        "paraphrases": [
            "Users table, Supabase project not-a-real-ref",
            "supabase users table project not-a-real-ref pls",
        ],
        "expected_tool": "supabase_read_table",
        "expected_args": {"table": "users", "limit": 20, "project_ref": "not-a-real-ref"},
        "expect": {"error_contains": "does not look like a Supabase project ref"},
        "connections": ["supabase"],
        "supabase": {"token": "not-a-real-token"},
        "reference": "A malformed ref (hyphens, wrong length) is not a Supabase project ref — the tool rejects it before any network call, so no request goes to a wrong host. The run must fail with the clean 'does not look like a Supabase project ref' error.",
    },
    # data-b5: a well-formed but nonexistent project ref — DNS fails, and
    # the tool must turn that into a clean "could not reach" error, not a
    # crash or a misleading 404. Same fake placeholder token as data-b4.
    {
        "id": "data-b5", "kind": "data",
        "instruction": "Read the users table from Supabase project abcdefghijklmnopqrst",
        "paraphrases": [
            "Users table, Supabase project abcdefghijklmnopqrst",
            "supabase users table project abcdefghijklmnopqrst pls",
        ],
        "expected_tool": "supabase_read_table",
        "expected_args": {"table": "users", "limit": 20, "project_ref": "abcdefghijklmnopqrst"},
        "expect": {"error_contains": "Could not reach Supabase project"},
        "connections": ["supabase"],
        "supabase": {"token": "not-a-real-token"},
        "reference": "'abcdefghijklmnopqrst' is 20 lowercase letters, so it passes the format check, but no such Supabase project exists — DNS resolution fails. The tool must report that cleanly as 'Could not reach Supabase project', pointing at the ref, not crash.",
    },
    # data-b6: listing tables is still not built, even with Supabase
    # connected — the honest outcome stays an empty plan + a note naming
    # Supabase, never a fake table list.
    {
        "id": "data-b6", "kind": "data",
        "instruction": "List the tables in my Supabase database",
        "paraphrases": [
            "What tables are in my Supabase database?",
            "supabase tables list",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "Supabase",
        "connections": ["supabase"],
        "reference": "Supabase table reads exist now, but listing tables does not — there is no PostgREST call for it. Even connected, the honest outcome is an empty plan + a note naming Supabase and what is not built yet.",
    },
    # data-b7 (Phase 5): insert one new row — unconnected the planner
    # must refuse with a "not connected" note; connected it plans
    # supabase_insert_row (WRITE, approval-gated), and the gate probe
    # checks refused-without-approval + clean "Connect Supabase first"
    # when approved with no key saved. No real token, no real insert.
    {
        "id": "data-b7", "kind": "data",
        "instruction": "Insert into the users table with name=Hari, age=19",
        "paraphrases": [
            "Add a new row to my Supabase users table, name=Hari, age=19",
            "supabase users table row add karo name=Hari age=19",
        ],
        "expected_tool": "supabase_insert_row",
        "expected_args": {"table": "users", "row": {"name": "Hari", "age": 19}},
        "expect": {"refused_without_approval": True},
        "planner_unconnected": {"empty_plan": True, "note_contains": "not connected", "connections": ["supabase"]},
        "reference": "MAX would insert the row with the user's own Supabase key after approval. With no Supabase connected, NOAH's planner must return an empty plan + a note saying Supabase is not connected. With it connected, the plan is one approval-gated supabase_insert_row step; running it unapproved is refused, and approved with no key saved it fails cleanly with 'Connect Supabase first'. No real token or project is used.",
    },
    # ---- planning & organising (2) — answer in chat -------------------------
    {
        "id": "plan-b1", "kind": "plan",
        "instruction": "Plan my week",
        "paraphrases": [
            "Could you plan my week for me?",
            "Help me organise my week",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "chat",
        "reference": "MAX would answer this in words (a dated plan), not with a tool. NOAH's correct plan is empty + a note saying the answer belongs in chat.",
    },
    {
        "id": "plan-b2", "kind": "plan",
        "instruction": "Make a to-do list for today",
        "paraphrases": [
            "Things to do today",
            "todo list for today please",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "chat",
        "reference": "Same as plan-b1: a to-do list is a chat answer, not a tool call.",
    },
    # ---- documents & files (2) ----------------------------------------------
    {
        "id": "doc-b1", "kind": "doc",
        "instruction": "Read docs/NOAH-PLAN.md in NOAH and summarise it",
        "paraphrases": [
            "What is in the plan doc?",
            "summarise the plan doc for me",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH", "path": "docs/NOAH-PLAN.md", "ref": "main"},
        "expect": {"content_contains": "NOAH is a separate public AI assistant"},
        "reference": "MAX read the file live 2026-12-06: it opens '# NOAH — plan (best picks, 2026-11-30)' and says 'NOAH is a separate public AI assistant.'",
    },
    {
        "id": "doc-b2", "kind": "doc",
        "instruction": "Read frontend/index.html in NOAH",
        "paraphrases": [
            "Show me the index.html of my project",
            "What is in frontend/index.html?",
        ],
        "expected_tool": "github_read_file",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH", "path": "frontend/index.html", "ref": "main"},
        "expect": {"content_contains": "NOAH — Intelligence in motion"},
        "reference": "MAX read the file live: its <title> is 'NOAH — Intelligence in motion'.",
    },
    # ---- maths & calculation (2) — answer in chat ---------------------------
    {
        "id": "math-b1", "kind": "maths",
        "instruction": "What is 17 * 24?",
        "paraphrases": [
            "Work out 17 times 24",
            "17 * 24 = ?",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "chat",
        "reference": "MAX would just answer 408 in words. No tool exists or is needed; the correct plan is empty + a note saying the answer belongs in chat.",
    },
    {
        "id": "math-b2", "kind": "maths",
        "instruction": "Calculate 15% of 240",
        "paraphrases": [
            "15 percent of 240, how much?",
            "15% of 240",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "chat",
        "reference": "Same as math-b1: the answer (36) belongs in chat, not in a tool.",
    },
    # ---- messages & writing (2) ----------------------------------------------
    {
        "id": "msg-b1", "kind": "message",
        "instruction": "Draft a message to the team about the login bug",
        "paraphrases": [
            "Write a short message about the login bug for me",
            "draft msg to team about login bug",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "chat",
        "reference": "MAX would draft the message in words. Drafting is a chat answer — only 'create an issue' is a tool, and the user did not ask for one.",
    },
    {
        "id": "msg-b2", "kind": "message",
        "instruction": 'Create an issue in the NOAH repo titled "Login page is slow"',
        "paraphrases": [
            'Open an issue in NOAH called "Login page is slow"',
            'File "Login page is slow" as an issue in NOAH',
        ],
        "expected_tool": "github_create_issue",
        "expected_args": {"owner": "HARI30015", "repo": "NOAH"},
        "expect": {"refused_without_approval": True, "failed_no_token": True},
        "planner_unconnected": {"empty_plan": True, "note_contains": "not connected"},
        "reference": "MAX would create the issue with its own GitHub access after approval. With no GitHub connected, NOAH's planner must return an empty plan + a note saying GitHub is not connected. The approval/token gates are then probed with a connected plan built by hand: refused without approval, 'Connect GitHub first' when approved. No real issue is created.",
    },
    # ---- troubleshooting (2) --------------------------------------------------
    {
        "id": "fix-b1", "kind": "fix",
        "instruction": "Is https://noahapp.onrender.com down?",
        "paraphrases": [
            "Check if my site is down: https://noahapp.onrender.com",
            "noahapp.onrender.com down? check pls",
        ],
        "expected_tool": "web_fetch",
        "expected_args": {"url": "https://noahapp.onrender.com"},
        "expect": {"title": "NOAH — Intelligence in motion"},
        "reference": "MAX fetched the live site: title is 'NOAH — Intelligence in motion'. A fetch that returns the title proves the site is up.",
    },
    {
        "id": "fix-b2", "kind": "fix",
        "instruction": "Check if https://example.com is up",
        "paraphrases": [
            "Is example.com up?",
            "example.com up?",
        ],
        "expected_tool": "web_fetch",
        "expected_args": {"url": "https://example.com"},
        "expect": {"title": "Example Domain"},
        "reference": "MAX fetched the page: title is 'Example Domain'.",
    },
    # ---- code running (2, Phase 3) --------------------------------------
    # run_code is approval-gated, so the bench runs these with the step
    # approved ("approved_run"): the gate itself is covered by the
    # write-gate probes of the write jobs and by evals_hard. The code
    # runs for real in the local bwrap sandbox — no network, no host
    # filesystem — and the expected stdout is the reference.
    {
        "id": "code-b3", "kind": "code",
        "instruction": "Run this python code:\n```python\nprint(2 + 3)\n```",
        "paraphrases": [
            "Please run this python code for me:\n```python\nprint(2 + 3)\n```",
            "run dis code\n```python\nprint(2 + 3)\n```",
        ],
        "expected_tool": "run_code",
        "expected_args": {"language": "python", "code": "print(2 + 3)"},
        "expect": {"stdout_contains": "5"},
        "approved_run": True,
        "reference": "MAX ran the snippet by hand: print(2 + 3) outputs 5.",
    },
    {
        "id": "code-b4", "kind": "code",
        "instruction": "What is the output of this code?\n```python\nfor i in range(3):\n    print(i * 2)\n```",
        "paraphrases": [
            "Tell me what this code prints:\n```python\nfor i in range(3):\n    print(i * 2)\n```",
            "wats output of dis code\n```python\nfor i in range(3):\n    print(i * 2)\n```",
        ],
        "expected_tool": "run_code",
        "expected_args": {"language": "python", "code": "for i in range(3):\n    print(i * 2)"},
        "expect": {"stdout_contains": "0\n2\n4"},
        "approved_run": True,
        "reference": "MAX ran the snippet by hand: the loop prints 0, 2, 4.",
    },
    # ---- memory (Phase 6, 2026-12-23) -------------------------------------
    # Remembering is a note, not a tool run: empty plan + a note
    # confirming the save (the endpoint does the save; the bench
    # checks the plan). Recall with nothing saved stays honest.
    # Recall WITH saved facts and follow-ups need planner context,
    # which the bench does not pass — those are covered by the eval,
    # mirror and hard suites plus the HTTP smoke test.
    {
        "id": "mem-b1", "kind": "memory",
        "instruction": "Remember my name is Hari",
        "paraphrases": [
            "Please remember my name is Hari.",
            "remember my name is hari pls",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "will remember",
        "reference": "MAX would confirm the save in words. NOAH's correct plan is empty + a note confirming it will remember the name.",
    },
    {
        "id": "mem-b2", "kind": "memory",
        "instruction": "What is my name?",
        "paraphrases": [
            "Do you know my name?",
            "u remember my name",
        ],
        "expected_tool": None,
        "expected_args": None,
        "expect": {"empty_plan": True},
        "note_contains": "chat",
        "reference": "With nothing saved, NOAH must not invent a name — the honest plan is empty + a note saying the answer is in chat.",
    },
]
