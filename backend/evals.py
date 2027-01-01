"""NOAH Step 2c — prompt-variation training/eval set (DATA, not code).

66 tasks x 4 paraphrase styles = 264 eval cases. Each task has one
intended tool + ground-truth arguments, and the same ask written four
ways:
  direct — short direct command
  polite — polite request
  vague  — underspecified (relies on defaults: "my" = HARI30015,
           "my project" = NOAH, branch = main)
  casual — casual with typos / shorthand (pls, u, lst, reops...)

The eval runner (eval_runner.py) runs the planner against every
paraphrase and scores exact tool+args matches. `must_contain` is only
for write tasks: the planner cannot know full file content, so a write
is scored on owner/repo/path plus the payload phrase being present.

Genres added 2026-12-06 (genre expansion): research, code help, data
(Supabase), planning, documents, maths, messages, troubleshooting — 64
more tasks, 130 tasks x 4 styles = 520 cases total.

New task shapes (all scored by eval_runner.py):
  "steps": [...] — a multi-step plan; every listed step must be planned
    (order-insensitive for fetch steps).
  "tool": None, "kind": "refusal", "note_contains": "..." — the honest
    outcome is an empty plan + a note naming what is missing (e.g. a
    Supabase connection + a tool that is not built yet). Never a fake tool.
  "tool": None, "kind": "chat", "note_contains": "chat" — the job needs
    no tool at all; the answer belongs in chat (maths, planning a week,
    drafting a message). Empty plan + a "chat" note is the correct plan.
"""

EVAL_TASKS = [
    # ---- github_list_repos (14) ---------------------------------------
    {
        "id": "list-01", "tool": "github_list_repos",
        "args": {"username": "HARI30015"},
        "paraphrases": {
            "direct": "List HARI30015's public repos",
            "polite": "Could you please list the public repositories belonging to HARI30015?",
            "vague": "Show me what repos I have on GitHub",
            "casual": "pls show my repos",
        },
    },
    {
        "id": "list-02", "tool": "github_list_repos",
        "args": {"username": "torvalds"},
        "paraphrases": {
            "direct": "List torvalds repos",
            "polite": "Would you mind showing me the repositories of user torvalds?",
            "vague": "What repos does torvalds have?",
            "casual": "lst torvalds reops",
        },
    },
    {
        "id": "list-03", "tool": "github_list_repos",
        "args": {"username": "octocat"},
        "paraphrases": {
            "direct": "Show repos for octocat",
            "polite": "Please show me all public repos of octocat.",
            "vague": "Check the repos of octocat",
            "casual": "show octocat repos pls",
        },
    },
    {
        "id": "list-04", "tool": "github_list_repos",
        "args": {"username": "microsoft"},
        "paraphrases": {
            "direct": "List Microsoft's repos on GitHub",
            "polite": "Can you list the public repositories for the user microsoft?",
            "vague": "What has microsoft put on GitHub?",
            "casual": "microsoft repos??",
        },
    },
    {
        "id": "list-05", "tool": "github_list_repos",
        "args": {"username": "google"},
        "paraphrases": {
            "direct": "List repos of google",
            "polite": "Please list Google's public GitHub repositories.",
            "vague": "Show Google's GitHub stuff",
            "casual": "google repos list",
        },
    },
    {
        "id": "list-06", "tool": "github_list_repos",
        "args": {"username": "vercel"},
        "paraphrases": {
            "direct": "What repos does vercel have?",
            "polite": "Could you show me vercel's repositories?",
            "vague": "Look up vercel on GitHub",
            "casual": "vercel repos pls",
        },
    },
    {
        "id": "list-07", "tool": "github_list_repos",
        "args": {"username": "supabase"},
        "paraphrases": {
            "direct": "List supabase repos",
            "polite": "Please list the public repos of the supabase account.",
            "vague": "Check supabase's repos",
            "casual": "supabase reops",
        },
    },
    {
        "id": "list-08", "tool": "github_list_repos",
        "args": {"username": "HARI30015"},
        "paraphrases": {
            "direct": "List my GitHub repositories",
            "polite": "Would you please list my own GitHub repositories for me?",
            "vague": "What projects do I have on GitHub?",
            "casual": "my repos",
        },
    },
    {
        "id": "list-09", "tool": "github_list_repos",
        "args": {"username": "python"},
        "paraphrases": {
            "direct": "Show repos of the python organisation",
            "polite": "Can you show me the repositories owned by python?",
            "vague": "What is on python's GitHub?",
            "casual": "python org repos",
        },
    },
    {
        "id": "list-10", "tool": "github_list_repos",
        "args": {"username": "nodejs"},
        "paraphrases": {
            "direct": "List nodejs repos",
            "polite": "Please list the repos under nodejs.",
            "vague": "Check nodejs on GitHub",
            "casual": "nodejs reops list pls",
        },
    },
    {
        "id": "list-11", "tool": "github_list_repos",
        "args": {"username": "tensorflow"},
        "paraphrases": {
            "direct": "What repositories does tensorflow have?",
            "polite": "Could you list tensorflow's public repos?",
            "vague": "Look at tensorflow's GitHub",
            "casual": "tensorflow repos",
        },
    },
    {
        "id": "list-12", "tool": "github_list_repos",
        "args": {"username": "openai"},
        "paraphrases": {
            "direct": "List openai's public repos",
            "polite": "Please show the public repositories of openai.",
            "vague": "What does openai have on GitHub?",
            "casual": "openai repos pls",
        },
    },
    {
        "id": "list-13", "tool": "github_list_repos",
        "args": {"username": "django"},
        "paraphrases": {
            "direct": "Show django repos",
            "polite": "Would you list the repositories of django for me?",
            "vague": "Check out django's repos",
            "casual": "django reops",
        },
    },
    {
        "id": "list-14", "tool": "github_list_repos",
        "args": {"username": "HARI30015"},
        "paraphrases": {
            "direct": "List repos for user HARI30015",
            "polite": "Kindly list the repositories of user HARI30015.",
            "vague": "Show my GitHub repos",
            "casual": "u know my repos? show em",
        },
    },
    # ---- github_read_file (14) ----------------------------------------
    {
        "id": "read-01", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read README.md from HARI30015/NOAH",
            "polite": "Could you please read the README.md file of the NOAH repository?",
            "vague": "Show me the readme for my project",
            "casual": "read NOAH readme pls",
        },
    },
    {
        "id": "read-02", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/main.py", "ref": "main"},
        "paraphrases": {
            "direct": "Read backend/main.py from the NOAH repo",
            "polite": "Please read the file backend/main.py in the NOAH repository.",
            "vague": "Show me the main backend file of my project",
            "casual": "read backend/main.py in NOAH",
        },
    },
    {
        "id": "read-03", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/tools.py", "ref": "main"},
        "paraphrases": {
            "direct": "Read backend/tools.py in HARI30015/NOAH",
            "polite": "Would you read backend/tools.py from the NOAH repo for me?",
            "vague": "Open the tools file in my project",
            "casual": "show backend/tools.py NOAH",
        },
    },
    {
        "id": "read-04", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "neon-bay", "path": "README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read the README of neon-bay",
            "polite": "Please read the README.md file in the neon-bay repository.",
            "vague": "What does my game repo's readme say?",
            "casual": "neon-bay readme pls",
        },
    },
    {
        "id": "read-05", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "kshetra-skill-portal", "path": "README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read README.md from kshetra-skill-portal",
            "polite": "Could you read the readme of the kshetra-skill-portal repo?",
            "vague": "Show me the readme of my skill portal project",
            "casual": "read kshetra readme",
        },
    },
    {
        "id": "read-06", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "frontend/chat.html", "ref": "main"},
        "paraphrases": {
            "direct": "Read frontend/chat.html in NOAH",
            "polite": "Please fetch the file frontend/chat.html from the NOAH repository.",
            "vague": "Show me the chat page file of my project",
            "casual": "frontend/chat.html NOAH read",
        },
    },
    {
        "id": "read-07", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "docs/NOAH-PLAN.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read docs/NOAH-PLAN.md from NOAH",
            "polite": "Would you please read docs/NOAH-PLAN.md in the NOAH repo?",
            "vague": "Open the plan doc in my project",
            "casual": "read docs/NOAH-PLAN.md NOAH",
        },
    },
    {
        "id": "read-08", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "hyd-tech-guide", "path": "README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read the README of hyd-tech-guide",
            "polite": "Please read README.md from the hyd-tech-guide repository.",
            "vague": "Show the readme of my Hyderabad guide project",
            "casual": "hyd tech guide readme",
        },
    },
    {
        "id": "read-09", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "skillswap-java", "path": "README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read README.md in skillswap-java",
            "polite": "Could you read the readme file of skillswap-java?",
            "vague": "What is in the skillswap readme?",
            "casual": "skillswap readme pls",
        },
    },
    {
        "id": "read-10", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "rocketride-server", "path": "README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read the README of rocketride-server",
            "polite": "Please read README.md in the rocketride-server repo.",
            "vague": "Show me the rocketride readme",
            "casual": "rocketride readme",
        },
    },
    {
        "id": "read-11", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "render.yaml", "ref": "main"},
        "paraphrases": {
            "direct": "Read render.yaml from NOAH",
            "polite": "Would you read the render.yaml file in the NOAH repository?",
            "vague": "Show me the deploy config of my project",
            "casual": "render.yaml NOAH",
        },
    },
    {
        "id": "read-12", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "Dockerfile", "ref": "main"},
        "paraphrases": {
            "direct": "Read the Dockerfile in NOAH",
            "polite": "Please read the Dockerfile from the NOAH repo.",
            "vague": "Open the docker file in my project",
            "casual": "dockerfile NOAH read",
        },
    },
    {
        "id": "read-13", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/requirements.txt", "ref": "main"},
        "paraphrases": {
            "direct": "Read backend/requirements.txt in NOAH",
            "polite": "Could you read backend/requirements.txt from the NOAH repository?",
            "vague": "What packages does my project need?",
            "casual": "backend/requirements.txt NOAH",
        },
    },
    {
        "id": "read-14", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "hydradb", "path": "README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read README.md from hydradb",
            "polite": "Please read the readme of the hydradb repo.",
            "vague": "Show me the hydradb readme",
            "casual": "hydradb readme pls",
        },
    },
    # ---- web_fetch (14) ---------------------------------------------
    {
        "id": "fetch-01", "tool": "web_fetch",
        "args": {"url": "https://example.com"},
        "paraphrases": {
            "direct": "Fetch https://example.com",
            "polite": "Could you please fetch https://example.com for me?",
            "vague": "Have a look at example.com",
            "casual": "fetch example.com 4 me",
        },
    },
    {
        "id": "fetch-02", "tool": "web_fetch",
        "args": {"url": "https://en.wikipedia.org/wiki/Artificial_intelligence"},
        "paraphrases": {
            "direct": "Fetch https://en.wikipedia.org/wiki/Artificial_intelligence",
            "polite": "Please fetch https://en.wikipedia.org/wiki/Artificial_intelligence for me.",
            "vague": "Check out the Artificial Intelligence page: https://en.wikipedia.org/wiki/Artificial_intelligence",
            "casual": "fetch wiki AI https://en.wikipedia.org/wiki/Artificial_intelligence",
        },
    },
    {
        "id": "fetch-03", "tool": "web_fetch",
        "args": {"url": "https://github.com"},
        "paraphrases": {
            "direct": "Fetch https://github.com",
            "polite": "Would you fetch https://github.com for me?",
            "vague": "Have a look at github.com",
            "casual": "fetch github.com",
        },
    },
    {
        "id": "fetch-04", "tool": "web_fetch",
        "args": {"url": "https://news.ycombinator.com"},
        "paraphrases": {
            "direct": "Fetch https://news.ycombinator.com",
            "polite": "Please fetch https://news.ycombinator.com for me.",
            "vague": "Check what is on news.ycombinator.com",
            "casual": "fetch hacker news news.ycombinator.com",
        },
    },
    {
        "id": "fetch-05", "tool": "web_fetch",
        "args": {"url": "https://www.python.org"},
        "paraphrases": {
            "direct": "Fetch https://www.python.org",
            "polite": "Could you fetch https://www.python.org for me?",
            "vague": "Look at python.org",
            "casual": "fetch python.org pls",
        },
    },
    {
        "id": "fetch-06", "tool": "web_fetch",
        "args": {"url": "https://example.org"},
        "paraphrases": {
            "direct": "Fetch https://example.org",
            "polite": "Please fetch https://example.org.",
            "vague": "Check example.org",
            "casual": "fetch example.org",
        },
    },
    {
        "id": "fetch-07", "tool": "web_fetch",
        "args": {"url": "https://en.wikipedia.org/wiki/Python_(programming_language)"},
        "paraphrases": {
            "direct": "Fetch https://en.wikipedia.org/wiki/Python_(programming_language)",
            "polite": "Please fetch https://en.wikipedia.org/wiki/Python_(programming_language) for me.",
            "vague": "Look up Python on https://en.wikipedia.org/wiki/Python_(programming_language)",
            "casual": "fetch python wiki https://en.wikipedia.org/wiki/Python_(programming_language)",
        },
    },
    {
        "id": "fetch-08", "tool": "web_fetch",
        "args": {"url": "https://stackoverflow.com"},
        "paraphrases": {
            "direct": "Fetch https://stackoverflow.com",
            "polite": "Would you fetch https://stackoverflow.com for me?",
            "vague": "Check stackoverflow.com",
            "casual": "fetch stackoverflow.com",
        },
    },
    {
        "id": "fetch-09", "tool": "web_fetch",
        "args": {"url": "https://developer.mozilla.org"},
        "paraphrases": {
            "direct": "Fetch https://developer.mozilla.org",
            "polite": "Please fetch https://developer.mozilla.org for me.",
            "vague": "Have a look at developer.mozilla.org",
            "casual": "fetch mdn developer.mozilla.org",
        },
    },
    {
        "id": "fetch-10", "tool": "web_fetch",
        "args": {"url": "https://en.wikipedia.org/wiki/OpenAI"},
        "paraphrases": {
            "direct": "Fetch https://en.wikipedia.org/wiki/OpenAI",
            "polite": "Could you fetch https://en.wikipedia.org/wiki/OpenAI for me?",
            "vague": "Look up OpenAI on https://en.wikipedia.org/wiki/OpenAI",
            "casual": "fetch openai wiki https://en.wikipedia.org/wiki/OpenAI",
        },
    },
    {
        "id": "fetch-11", "tool": "web_fetch",
        "args": {"url": "https://www.bbc.com/news"},
        "paraphrases": {
            "direct": "Fetch https://www.bbc.com/news",
            "polite": "Please fetch https://www.bbc.com/news for me.",
            "vague": "Check www.bbc.com/news",
            "casual": "fetch bbc news www.bbc.com/news",
        },
    },
    {
        "id": "fetch-12", "tool": "web_fetch",
        "args": {"url": "https://arxiv.org"},
        "paraphrases": {
            "direct": "Fetch https://arxiv.org",
            "polite": "Would you fetch arxiv.org for me?",
            "vague": "Have a look at arxiv.org",
            "casual": "fetch arxiv.org pls",
        },
    },
    {
        "id": "fetch-13", "tool": "web_fetch",
        "args": {"url": "https://en.wikipedia.org/wiki/GitHub"},
        "paraphrases": {
            "direct": "Fetch https://en.wikipedia.org/wiki/GitHub",
            "polite": "Please fetch https://en.wikipedia.org/wiki/GitHub for me.",
            "vague": "Look up GitHub on https://en.wikipedia.org/wiki/GitHub",
            "casual": "fetch github wiki https://en.wikipedia.org/wiki/GitHub",
        },
    },
    {
        "id": "fetch-14", "tool": "web_fetch",
        "args": {"url": "https://example.com"},
        "paraphrases": {
            "direct": "Get the contents of example.com",
            "polite": "Can you get me the contents of https://example.com?",
            "vague": "What is on example.com?",
            "casual": "wats on example.com",
        },
    },
    # ---- browser_read (8) -------------------------------------------
    {
        "id": "browse-01", "tool": "browser_read",
        "args": {"url": "https://en.wikipedia.org/wiki/Artificial_intelligence"},
        "paraphrases": {
            "direct": "Read this article: https://en.wikipedia.org/wiki/Artificial_intelligence",
            "polite": "Could you please read https://en.wikipedia.org/wiki/Artificial_intelligence for me?",
            "vague": "Read the AI article: https://en.wikipedia.org/wiki/Artificial_intelligence",
            "casual": "read the AI wiki article https://en.wikipedia.org/wiki/Artificial_intelligence pls",
        },
    },
    {
        "id": "browse-02", "tool": "browser_read",
        "args": {"url": "https://example.com"},
        "paraphrases": {
            "direct": "Read this page: https://example.com",
            "polite": "Please read the page at https://example.com.",
            "vague": "Read example.com for me",
            "casual": "read example.com",
        },
    },
    {
        "id": "browse-03", "tool": "browser_read",
        "args": {"url": "https://en.wikipedia.org/wiki/Python_(programming_language)"},
        "paraphrases": {
            "direct": "Read the Wikipedia article on Python: https://en.wikipedia.org/wiki/Python_(programming_language)",
            "polite": "Would you read https://en.wikipedia.org/wiki/Python_(programming_language) in full?",
            "vague": "Read me the Python page: https://en.wikipedia.org/wiki/Python_(programming_language)",
            "casual": "read python wiki article https://en.wikipedia.org/wiki/Python_(programming_language)",
        },
    },
    {
        "id": "browse-04", "tool": "browser_read",
        "args": {"url": "https://news.ycombinator.com"},
        "paraphrases": {
            "direct": "Read this page fully: https://news.ycombinator.com",
            "polite": "Please read https://news.ycombinator.com in full.",
            "vague": "Read what is on news.ycombinator.com",
            "casual": "read hacker news page news.ycombinator.com",
        },
    },
    {
        "id": "browse-05", "tool": "browser_read",
        "args": {"url": "https://en.wikipedia.org/wiki/OpenAI"},
        "paraphrases": {
            "direct": "Read the OpenAI Wikipedia article: https://en.wikipedia.org/wiki/OpenAI",
            "polite": "Could you read https://en.wikipedia.org/wiki/OpenAI in full?",
            "vague": "Read the OpenAI page: https://en.wikipedia.org/wiki/OpenAI",
            "casual": "read openai wiki article https://en.wikipedia.org/wiki/OpenAI",
        },
    },
    {
        "id": "browse-06", "tool": "browser_read",
        "args": {"url": "https://www.python.org"},
        "paraphrases": {
            "direct": "Read the full text of https://www.python.org",
            "polite": "Please read https://www.python.org in full.",
            "vague": "Read python.org for me",
            "casual": "read python.org",
        },
    },
    {
        "id": "browse-07", "tool": "browser_read",
        "args": {"url": "https://en.wikipedia.org/wiki/GitHub"},
        "paraphrases": {
            "direct": "Read this article: https://en.wikipedia.org/wiki/GitHub",
            "polite": "Would you read https://en.wikipedia.org/wiki/GitHub in full?",
            "vague": "Read the GitHub article: https://en.wikipedia.org/wiki/GitHub",
            "casual": "read github wiki article https://en.wikipedia.org/wiki/GitHub",
        },
    },
    {
        "id": "browse-08", "tool": "browser_read",
        "args": {"url": "https://developer.mozilla.org"},
        "paraphrases": {
            "direct": "Read https://developer.mozilla.org fully",
            "polite": "Please read https://developer.mozilla.org in full.",
            "vague": "Read developer.mozilla.org for me",
            "casual": "read mdn developer.mozilla.org fully",
        },
    },
    # ---- browser_read, JavaScript pages (Phase 4) -------------------
    # A JS-heavy page must be read with the rendering read, not the
    # quick fetch — a plain fetch of a JS shell comes back near-empty.
    {
        "id": "browse-09", "tool": "browser_read",
        "args": {"url": "https://quotes.toscrape.com/js/"},
        "paraphrases": {
            "direct": "Read the quotes on https://quotes.toscrape.com/js/",
            "polite": "Could you read https://quotes.toscrape.com/js/ for me? It needs JavaScript.",
            "vague": "Read the quotes page: https://quotes.toscrape.com/js/",
            "casual": "read quotes.toscrape.com/js/ pls",
        },
    },
    {
        "id": "browse-10", "tool": "browser_read",
        "args": {"url": "https://quotes.toscrape.com/js/"},
        "paraphrases": {
            "direct": "What does this React app say: https://quotes.toscrape.com/js/",
            "polite": "What is on this JavaScript page? https://quotes.toscrape.com/js/",
            "vague": "Tell me what the JS page at https://quotes.toscrape.com/js/ says",
            "casual": "wats on the react app https://quotes.toscrape.com/js/",
        },
    },
    {
        "id": "browse-11", "tool": "browser_read",
        "args": {"url": "https://example.com"},
        "paraphrases": {
            "direct": "Open https://example.com in a real browser and tell me what is on it",
            "polite": "Please open example.com in a real browser and read it out.",
            "vague": "Render example.com and tell me what it shows",
            "casual": "open example.com in real browser pls",
        },
    },
    {
        "id": "browse-12", "tool": "browser_read",
        "args": {"url": "https://news.ycombinator.com"},
        "paraphrases": {
            "direct": "The page at https://news.ycombinator.com shows nothing, it must need JavaScript — read it",
            "polite": "This page looks blank: https://news.ycombinator.com — please read it in a real browser.",
            "vague": "Read the blank page https://news.ycombinator.com, it needs JavaScript",
            "casual": "page blank https://news.ycombinator.com read it rendered pls",
        },
    },
    # ---- github_write_file (8) --------------------------------------
    {
        "id": "write-01", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "README.md",
                 "content": "Built by Hari.", "message": "Update README.md"},
        "must_contain": "Built by Hari.",
        "paraphrases": {
            "direct": "Update README.md in NOAH: add the line \"Built by Hari.\"",
            "polite": "Could you please add the line \"Built by Hari.\" to the README.md file in the NOAH repo?",
            "vague": "Put \"Built by Hari.\" in my readme somewhere",
            "casual": "upd8 readme in NOAH add Built by Hari.",
        },
    },
    {
        "id": "write-02", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "NOTES.md",
                 "content": "Step 2c notes.", "message": "Create NOTES.md"},
        "must_contain": "Step 2c notes.",
        "paraphrases": {
            "direct": "Create NOTES.md in NOAH with the text \"Step 2c notes.\"",
            "polite": "Please create a file called NOTES.md in NOAH containing \"Step 2c notes.\"",
            "vague": "Make a notes file in my project saying \"Step 2c notes.\"",
            "casual": "new file NOTES.md NOAH Step 2c notes.",
        },
    },
    {
        "id": "write-03", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "neon-bay", "path": "README.md",
                 "content": "A browser open-world game.", "message": "Update README.md"},
        "must_contain": "A browser open-world game.",
        "paraphrases": {
            "direct": "Update README.md in neon-bay: add the line \"A browser open-world game.\"",
            "polite": "Could you add \"A browser open-world game.\" to the neon-bay README?",
            "vague": "Put \"A browser open-world game.\" in my game readme",
            "casual": "upd8 neon-bay readme A browser open-world game.",
        },
    },
    {
        "id": "write-04", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "TODO.md",
                 "content": "Finish Step 2.", "message": "Create TODO.md"},
        "must_contain": "Finish Step 2.",
        "paraphrases": {
            "direct": "Create TODO.md in NOAH with \"Finish Step 2.\"",
            "polite": "Please create TODO.md in the NOAH repo with the text \"Finish Step 2.\"",
            "vague": "Make a todo file in my project saying \"Finish Step 2.\"",
            "casual": "new TODO.md NOAH Finish Step 2.",
        },
    },
    {
        "id": "write-05", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "docs/NOAH-PLAN.md",
                 "content": "Step 2c: training.", "message": "Update docs/NOAH-PLAN.md"},
        "must_contain": "Step 2c: training.",
        "paraphrases": {
            "direct": "Update docs/NOAH-PLAN.md in NOAH: add the line \"Step 2c: training.\"",
            "polite": "Could you add \"Step 2c: training.\" to the plan doc in NOAH?",
            "vague": "Put \"Step 2c: training.\" in my plan doc",
            "casual": "upd8 plan doc NOAH Step 2c: training.",
        },
    },
    {
        "id": "write-06", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "hyd-tech-guide", "path": "README.md",
                 "content": "Hyderabad Tech Guide.", "message": "Update README.md"},
        "must_contain": "Hyderabad Tech Guide.",
        "paraphrases": {
            "direct": "Update README.md in hyd-tech-guide: add \"Hyderabad Tech Guide.\"",
            "polite": "Please add \"Hyderabad Tech Guide.\" to the hyd-tech-guide README.",
            "vague": "Put \"Hyderabad Tech Guide.\" in my guide readme",
            "casual": "upd8 hyd-tech-guide readme Hyderabad Tech Guide.",
        },
    },
    {
        "id": "write-07", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "CHANGELOG.md",
                 "content": "Step 2c done.", "message": "Create CHANGELOG.md"},
        "must_contain": "Step 2c done.",
        "paraphrases": {
            "direct": "Create CHANGELOG.md in NOAH with the text \"Step 2c done.\"",
            "polite": "Could you create a CHANGELOG.md file in NOAH saying \"Step 2c done.\"?",
            "vague": "Make a changelog in my project saying \"Step 2c done.\"",
            "casual": "new CHANGELOG.md NOAH Step 2c done.",
        },
    },
    {
        "id": "write-08", "tool": "github_write_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "README.md",
                 "content": "NOAH is an AI assistant.", "message": "Update README.md"},
        "must_contain": "NOAH is an AI assistant.",
        "paraphrases": {
            "direct": "Edit README.md in NOAH to add the line \"NOAH is an AI assistant.\"",
            "polite": "Please edit the NOAH README to add \"NOAH is an AI assistant.\"",
            "vague": "Add \"NOAH is an AI assistant.\" to my readme",
            "casual": "edit readme NOAH add NOAH is an AI assistant.",
        },
    },
    # ---- github_create_issue (8) ------------------------------------
    {
        "id": "issue-01", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "NOAH", "title": "Fix login bug", "body": ""},
        "paraphrases": {
            "direct": "Create an issue in NOAH titled \"Fix login bug\"",
            "polite": "Could you please open an issue in the NOAH repo titled \"Fix login bug\"?",
            "vague": "Note down \"Fix login bug\" as an issue for my project",
            "casual": "new issue NOAH Fix login bug",
        },
    },
    {
        "id": "issue-02", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "NOAH", "title": "Add dark mode", "body": ""},
        "paraphrases": {
            "direct": "Open an issue in NOAH: \"Add dark mode\"",
            "polite": "Please create an issue in NOAH titled \"Add dark mode\".",
            "vague": "File \"Add dark mode\" as an issue for my project",
            "casual": "issue NOAH Add dark mode",
        },
    },
    {
        "id": "issue-03", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "neon-bay", "title": "Car gets stuck", "body": ""},
        "paraphrases": {
            "direct": "Create an issue in neon-bay titled \"Car gets stuck\"",
            "polite": "Could you open an issue in neon-bay called \"Car gets stuck\"?",
            "vague": "Report \"Car gets stuck\" as an issue for my game",
            "casual": "issue neon-bay Car gets stuck",
        },
    },
    {
        "id": "issue-04", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "NOAH", "title": "Tasks page is slow", "body": ""},
        "paraphrases": {
            "direct": "File an issue in NOAH titled \"Tasks page is slow\"",
            "polite": "Please file an issue in the NOAH repo titled \"Tasks page is slow\".",
            "vague": "Note \"Tasks page is slow\" as an issue for my project",
            "casual": "issue NOAH Tasks page is slow",
        },
    },
    {
        "id": "issue-05", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "kshetra-skill-portal", "title": "Fix signup error", "body": ""},
        "paraphrases": {
            "direct": "Create an issue in kshetra-skill-portal titled \"Fix signup error\"",
            "polite": "Could you create an issue in kshetra-skill-portal called \"Fix signup error\"?",
            "vague": "Report \"Fix signup error\" for my skill portal project",
            "casual": "issue kshetra-skill-portal Fix signup error",
        },
    },
    {
        "id": "issue-06", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "NOAH", "title": "Update the docs", "body": ""},
        "paraphrases": {
            "direct": "Open an issue in NOAH titled \"Update the docs\"",
            "polite": "Please open an issue in NOAH titled \"Update the docs\".",
            "vague": "Note \"Update the docs\" as an issue for my project",
            "casual": "issue NOAH Update the docs",
        },
    },
    {
        "id": "issue-07", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "neon-bay", "title": "Add a new map", "body": ""},
        "paraphrases": {
            "direct": "Create an issue in neon-bay titled \"Add a new map\"",
            "polite": "Could you create an issue in neon-bay titled \"Add a new map\"?",
            "vague": "File \"Add a new map\" as an issue for my game",
            "casual": "issue neon-bay Add a new map",
        },
    },
    {
        "id": "issue-08", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "hyd-tech-guide", "title": "Add TCS company", "body": ""},
        "paraphrases": {
            "direct": "Create an issue in hyd-tech-guide titled \"Add TCS company\"",
            "polite": "Please open an issue in hyd-tech-guide titled \"Add TCS company\".",
            "vague": "Note \"Add TCS company\" as an issue for my guide project",
            "casual": "issue hyd-tech-guide Add TCS company",
        },
    },
    # ---- research & summarising (8, multi-step) -----------------------
    # Fetch two pages and compare/summarise them: one fetch step per URL.
    {
        "id": "res-01", "tool": "web_fetch",
        "steps": [
            {"tool": "web_fetch", "args": {"url": "https://example.com"}},
            {"tool": "web_fetch", "args": {"url": "https://example.org"}},
        ],
        "paraphrases": {
            "direct": "Compare https://example.com and https://example.org — what are their titles?",
            "polite": "Could you please compare https://example.com with https://example.org and tell me both titles?",
            "vague": "Compare example.com and example.org for me",
            "casual": "compare example.com vs example.org titles pls",
        },
    },
    {
        "id": "res-02", "tool": "browser_read",
        "steps": [
            {"tool": "browser_read", "args": {"url": "https://en.wikipedia.org/wiki/Artificial_intelligence"}},
            {"tool": "browser_read", "args": {"url": "https://en.wikipedia.org/wiki/Python_(programming_language)"}},
        ],
        "paraphrases": {
            "direct": "Read these two articles and summarise them: https://en.wikipedia.org/wiki/Artificial_intelligence and https://en.wikipedia.org/wiki/Python_(programming_language)",
            "polite": "Please read https://en.wikipedia.org/wiki/Artificial_intelligence and https://en.wikipedia.org/wiki/Python_(programming_language) and summarise both.",
            "vague": "Read the AI article and the Python article for me: https://en.wikipedia.org/wiki/Artificial_intelligence https://en.wikipedia.org/wiki/Python_(programming_language)",
            "casual": "read ai wiki + python wiki articles https://en.wikipedia.org/wiki/Artificial_intelligence https://en.wikipedia.org/wiki/Python_(programming_language)",
        },
    },
    {
        "id": "res-03", "tool": "web_fetch",
        "steps": [
            {"tool": "web_fetch", "args": {"url": "https://noahapp.onrender.com"}},
            {"tool": "web_fetch", "args": {"url": "https://example.com"}},
        ],
        "paraphrases": {
            "direct": "Fetch https://noahapp.onrender.com and https://example.com and tell me both titles",
            "polite": "Could you fetch https://noahapp.onrender.com and https://example.com and tell me what each says?",
            "vague": "Check my site and example.com: https://noahapp.onrender.com https://example.com",
            "casual": "fetch noahapp.onrender.com + example.com titles",
        },
    },
    {
        "id": "res-04", "tool": "browser_read",
        "steps": [
            {"tool": "browser_read", "args": {"url": "https://news.ycombinator.com"}},
            {"tool": "browser_read", "args": {"url": "https://example.com"}},
        ],
        "paraphrases": {
            "direct": "Read https://news.ycombinator.com and https://example.com fully",
            "polite": "Please read https://news.ycombinator.com and https://example.com in full.",
            "vague": "Read hacker news and example.com: https://news.ycombinator.com https://example.com",
            "casual": "read news.ycombinator.com + example.com",
        },
    },
    {
        "id": "res-05", "tool": "web_fetch",
        "steps": [
            {"tool": "web_fetch", "args": {"url": "https://github.com"}},
            {"tool": "web_fetch", "args": {"url": "https://www.python.org"}},
        ],
        "paraphrases": {
            "direct": "Fetch https://github.com and https://www.python.org and compare them",
            "polite": "Could you fetch https://github.com and https://www.python.org and compare the two?",
            "vague": "Compare github.com and python.org: https://github.com https://www.python.org",
            "casual": "fetch github.com vs python.org compare pls",
        },
    },
    {
        "id": "res-06", "tool": "web_fetch",
        "steps": [
            {"tool": "web_fetch", "args": {"url": "https://en.wikipedia.org/wiki/OpenAI"}},
            {"tool": "web_fetch", "args": {"url": "https://en.wikipedia.org/wiki/GitHub"}},
        ],
        "paraphrases": {
            "direct": "Summarise https://en.wikipedia.org/wiki/OpenAI and https://en.wikipedia.org/wiki/GitHub",
            "polite": "Please summarise https://en.wikipedia.org/wiki/OpenAI and https://en.wikipedia.org/wiki/GitHub for me.",
            "vague": "Summarise the OpenAI and GitHub pages: https://en.wikipedia.org/wiki/OpenAI https://en.wikipedia.org/wiki/GitHub",
            "casual": "summarise openai wiki + github wiki https://en.wikipedia.org/wiki/OpenAI https://en.wikipedia.org/wiki/GitHub",
        },
    },
    {
        "id": "res-07", "tool": "web_fetch",
        "steps": [
            {"tool": "web_fetch", "args": {"url": "https://example.com"}},
            {"tool": "web_fetch", "args": {"url": "https://example.org"}},
        ],
        "paraphrases": {
            "direct": "What do https://example.com and https://example.org say?",
            "polite": "Could you tell me what https://example.com and https://example.org say?",
            "vague": "Check what example.com and example.org say",
            "casual": "wats on example.com + example.org",
        },
    },
    {
        "id": "res-08", "tool": "browser_read",
        "steps": [
            {"tool": "browser_read", "args": {"url": "https://en.wikipedia.org/wiki/Artificial_intelligence"}},
            {"tool": "browser_read", "args": {"url": "https://en.wikipedia.org/wiki/GitHub"}},
        ],
        "paraphrases": {
            "direct": "Read the AI article and the GitHub article: https://en.wikipedia.org/wiki/Artificial_intelligence and https://en.wikipedia.org/wiki/GitHub",
            "polite": "Please read https://en.wikipedia.org/wiki/Artificial_intelligence and https://en.wikipedia.org/wiki/GitHub in full.",
            "vague": "Read the AI and GitHub articles: https://en.wikipedia.org/wiki/Artificial_intelligence https://en.wikipedia.org/wiki/GitHub",
            "casual": "read ai wiki + github wiki https://en.wikipedia.org/wiki/Artificial_intelligence https://en.wikipedia.org/wiki/GitHub",
        },
    },
    # ---- code help (8) --------------------------------------------------
    # Read a file, then explain it: the plan is the read step; the
    # explanation itself stays in chat.
    {
        "id": "code-01", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/tools.py", "ref": "main"},
        "paraphrases": {
            "direct": "Explain what backend/tools.py does in NOAH",
            "polite": "Could you please explain what backend/tools.py does in the NOAH repo?",
            "vague": "What does the tools file do in my project?",
            "casual": "wats backend/tools.py do NOAH",
        },
    },
    {
        "id": "code-02", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/main.py", "ref": "main"},
        "paraphrases": {
            "direct": "Explain what backend/main.py does in NOAH",
            "polite": "Please explain the main backend file of the NOAH project.",
            "vague": "What is the main backend file for?",
            "casual": "wats backend/main.py do",
        },
    },
    {
        "id": "code-03", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "frontend/chat.html", "ref": "main"},
        "paraphrases": {
            "direct": "Explain frontend/chat.html in NOAH",
            "polite": "Could you explain how the chat page works in NOAH?",
            "vague": "How does the chat page work in my project?",
            "casual": "explain frontend/chat.html NOAH",
        },
    },
    {
        "id": "code-04", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "Dockerfile", "ref": "main"},
        "paraphrases": {
            "direct": "Walk me through the Dockerfile in NOAH",
            "polite": "Please explain the Dockerfile in the NOAH repo.",
            "vague": "What is the docker file in my project?",
            "casual": "explain dockerfile NOAH",
        },
    },
    {
        "id": "code-05", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "render.yaml", "ref": "main"},
        "paraphrases": {
            "direct": "Explain render.yaml in NOAH",
            "polite": "Could you explain the deploy config of the NOAH project?",
            "vague": "What does the deploy config say?",
            "casual": "explain render.yaml NOAH",
        },
    },
    {
        "id": "code-06", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "docs/NOAH-PLAN.md", "ref": "main"},
        "paraphrases": {
            "direct": "Explain docs/NOAH-PLAN.md in NOAH",
            "polite": "Please explain the plan doc in NOAH.",
            "vague": "What is the plan doc for?",
            "casual": "explain plan doc NOAH",
        },
    },
    {
        "id": "code-07", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/requirements.txt", "ref": "main"},
        "paraphrases": {
            "direct": "Explain backend/requirements.txt in NOAH",
            "polite": "Could you explain what packages the NOAH project needs?",
            "vague": "What packages does my project need?",
            "casual": "explain backend/requirements.txt NOAH",
        },
    },
    {
        "id": "code-08", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/evals.py", "ref": "main"},
        "paraphrases": {
            "direct": "Explain backend/evals.py in NOAH",
            "polite": "Please explain the evals file in the NOAH repo.",
            "vague": "What is the evals file for?",
            "casual": "explain evals file NOAH",
        },
    },
    # ---- code running (8, Phase 3) ---------------------------------------
    # Run pasted Python in the sandbox and show the output. The plan is
    # the run_code step (approval-gated, WRITE class); the code itself
    # is the fenced block in the instruction.
    {
        "id": "code-09", "tool": "run_code",
        "args": {"language": "python", "code": "print(2 + 3)"},
        "paraphrases": {
            "direct": "Run this python code:\n```python\nprint(2 + 3)\n```",
            "polite": "Could you please run this python code for me?\n```python\nprint(2 + 3)\n```",
            "vague": "run this code pls\n```python\nprint(2 + 3)\n```",
            "casual": "run dis code\n```python\nprint(2 + 3)\n```",
        },
    },
    {
        "id": "code-10", "tool": "run_code",
        "args": {"language": "python", "code": "for i in range(3):\n    print(i)"},
        "paraphrases": {
            "direct": "Run this python code:\n```python\nfor i in range(3):\n    print(i)\n```",
            "polite": "Please execute this python snippet:\n```python\nfor i in range(3):\n    print(i)\n```",
            "vague": "run this python code\n```python\nfor i in range(3):\n    print(i)\n```",
            "casual": "run dis python code\n```python\nfor i in range(3):\n    print(i)\n```",
        },
    },
    {
        "id": "code-11", "tool": "run_code",
        "args": {"language": "python", "code": "def greet(name):\n    return \"hello \" + name\n\nprint(greet(\"hari\"))"},
        "paraphrases": {
            "direct": "Run this python code:\n```python\ndef greet(name):\n    return \"hello \" + name\n\nprint(greet(\"hari\"))\n```",
            "polite": "Could you run this code and show me the output?\n```python\ndef greet(name):\n    return \"hello \" + name\n\nprint(greet(\"hari\"))\n```",
            "vague": "run this code and show output\n```python\ndef greet(name):\n    return \"hello \" + name\n\nprint(greet(\"hari\"))\n```",
            "casual": "run this n show output\n```python\ndef greet(name):\n    return \"hello \" + name\n\nprint(greet(\"hari\"))\n```",
        },
    },
    {
        "id": "code-12", "tool": "run_code",
        "args": {"language": "python", "code": "print(\"a\" * 3)"},
        "paraphrases": {
            "direct": "What is the output of this code?\n```python\nprint(\"a\" * 3)\n```",
            "polite": "Please tell me what this code prints:\n```python\nprint(\"a\" * 3)\n```",
            "vague": "what does this code print\n```python\nprint(\"a\" * 3)\n```",
            "casual": "wats output of dis code\n```python\nprint(\"a\" * 3)\n```",
        },
    },
    {
        "id": "code-13", "tool": "run_code",
        "args": {"language": "python", "code": "x = 5\nprint(x * x)"},
        "paraphrases": {
            "direct": "Execute this python snippet:\n```python\nx = 5\nprint(x * x)\n```",
            "polite": "Could you please execute this snippet?\n```python\nx = 5\nprint(x * x)\n```",
            "vague": "execute this code\n```python\nx = 5\nprint(x * x)\n```",
            "casual": "run dis snippet\n```python\nx = 5\nprint(x * x)\n```",
        },
    },
    {
        "id": "code-14", "tool": "run_code",
        "args": {"language": "python", "code": "print(1/0)"},
        "paraphrases": {
            # The code has a bug (division by zero) — the plan is still
            # the run; the error comes back as the run's result.
            "direct": "Test this code:\n```python\nprint(1/0)\n```",
            "polite": "Please test this python code for me:\n```python\nprint(1/0)\n```",
            "vague": "test this code\n```python\nprint(1/0)\n```",
            "casual": "test dis code\n```python\nprint(1/0)\n```",
        },
    },
    {
        "id": "code-15",
        "steps": [
            {"tool": "run_code", "args": {"language": "python", "code": "print(2 + 3)"}},
            {"tool": "github_list_repos", "args": {"username": "HARI30015"}},
        ],
        "paraphrases": {
            "direct": "Run this code and list my repos:\n```python\nprint(2 + 3)\n```",
            "polite": "Could you run this code and also list my repos?\n```python\nprint(2 + 3)\n```",
            "vague": "run this code and my repos\n```python\nprint(2 + 3)\n```",
            "casual": "run dis code n list my repos\n```python\nprint(2 + 3)\n```",
        },
    },
    {
        "id": "code-16", "tool": None, "kind": "refusal", "note_contains": "paste the code",
        "paraphrases": {
            # A run ask with no code pasted: no plan, ask for the code.
            "direct": "Run this python code for me",
            "polite": "Could you please run this python code for me?",
            "vague": "run this code pls",
            "casual": "run dis code pls",
        },
    },
    # ---- data & Supabase reads (8) ---------------------------------------
    # NO tool exists yet: the correct plan is empty + a note naming the
    # missing Supabase connection and tool. Never a fake tool call.
    {
        "id": "data-01", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "Show me my Supabase projects",
            "polite": "Could you please show me my Supabase projects?",
            "vague": "What do I have on Supabase?",
            "casual": "my supabase projects pls",
        },
    },
    {
        "id": "data-02", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "List the tables in my Supabase database",
            "polite": "Please list the tables in my Supabase database.",
            "vague": "What tables are in my Supabase database?",
            "casual": "supabase tables list",
        },
    },
    {
        "id": "data-03", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "Read the users table from my Supabase project",
            "polite": "Could you read the users table from my Supabase project?",
            "vague": "What is in my Supabase users table?",
            "casual": "supabase users table",
        },
    },
    {
        "id": "data-04", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "How many users are in my Supabase database?",
            "polite": "Please tell me how many users are in my Supabase database.",
            "vague": "Count my Supabase users",
            "casual": "how many supabase users",
        },
    },
    {
        "id": "data-05", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "Show me my Supabase project NOAH's data",
            "polite": "Could you show me the data in my Supabase project?",
            "vague": "What data is in my Supabase project?",
            "casual": "supabase NOAH data pls",
        },
    },
    {
        "id": "data-06", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "Get the latest rows from my Supabase users table",
            "polite": "Please get the latest rows from my Supabase users table.",
            "vague": "Show the newest Supabase users",
            "casual": "latest supabase users rows",
        },
    },
    {
        "id": "data-07", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "Check my Supabase database status",
            "polite": "Could you check my Supabase database status?",
            "vague": "Is my Supabase database up?",
            "casual": "supabase db status check",
        },
    },
    {
        "id": "data-08", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "paraphrases": {
            "direct": "What is in my Supabase storage?",
            "polite": "Please show me what is in my Supabase storage.",
            "vague": "Show my Supabase storage",
            "casual": "supabase storage wats in it",
        },
    },
    # ---- Supabase reads, now that the tool exists (8) --------------------
    # data-09/10/11/12/14/15 mirror the data-01..08 asks, but with the
    # Supabase connection made ("connections" below): the correct plan is
    # supabase_read_table. data-13 is the same ask with NO Supabase
    # connection: the correct plan is empty + a "not connected" note.
    # data-16 is a Supabase ask with no tool even when connected (list
    # tables): still an empty plan + a note naming Supabase.
    {
        "id": "data-09", "tool": "supabase_read_table",
        "args": {"table": "users", "limit": 20},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Read the users table from my Supabase project",
            "polite": "Could you read the users table from my Supabase project?",
            "vague": "What is in my Supabase users table?",
            "casual": "supabase users table",
        },
    },
    {
        "id": "data-10", "tool": "supabase_read_table",
        "args": {"table": "profiles", "limit": 20},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Show me the profiles table in Supabase",
            "polite": "Please show me the profiles table from my Supabase project.",
            "vague": "What is in my Supabase profiles table?",
            "casual": "supabase profiles table pls",
        },
    },
    {
        "id": "data-11", "tool": "supabase_read_table",
        "args": {"table": "tasks", "limit": 5},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Show me the first 5 rows of the tasks table from Supabase",
            "polite": "Could you please show the first 5 rows of the Supabase tasks table?",
            "vague": "First 5 rows of my Supabase tasks table",
            "casual": "supabase tasks table first 5 pls",
        },
    },
    {
        "id": "data-12", "tool": "supabase_read_table",
        "args": {"table": "users", "limit": 20, "project_ref": "not-a-real-ref"},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Read the users table from Supabase project not-a-real-ref",
            "polite": "Could you read the users table from my Supabase project not-a-real-ref?",
            "vague": "Users table, Supabase project not-a-real-ref",
            "casual": "supabase users table project not-a-real-ref pls",
        },
    },
    {
        "id": "data-13", "tool": None, "kind": "refusal", "note_contains": "not connected",
        "paraphrases": {
            "direct": "Show me the messages table in Supabase",
            "polite": "Could you show me the messages table from my Supabase project?",
            "vague": "What is in my Supabase messages table?",
            "casual": "supabase messages table pls",
        },
    },
    {
        "id": "data-14", "tool": "supabase_read_table",
        "args": {"table": "users", "limit": 20},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "How many users are in my Supabase database?",
            "polite": "Please tell me how many users are in my Supabase database.",
            "vague": "Count my Supabase users",
            "casual": "how many supabase users",
        },
    },
    {
        "id": "data-15", "tool": "supabase_read_table",
        "args": {"table": "users", "limit": 20},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Get the latest rows from my Supabase users table",
            "polite": "Please get the latest rows from my Supabase users table.",
            "vague": "Show the newest Supabase users",
            "casual": "latest supabase users rows",
        },
    },
    {
        "id": "data-16", "tool": None, "kind": "refusal", "note_contains": "supabase",
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "List the tables in my Supabase database",
            "polite": "Please list the tables in my Supabase database.",
            "vague": "What tables are in my Supabase database?",
            "casual": "supabase tables list",
        },
    },
    # ---- Supabase insert, Phase 5 first integration (5) ------------------
    # data-17/18: insert one new row with exact values, connected —
    # supabase_insert_row, approval-gated. data-19: same ask with no
    # Supabase connection — empty plan + "not connected". data-20:
    # insert with no values — ask for the row values, never guess.
    # data-21: updating an existing row is still not built.
    {
        "id": "data-17", "tool": "supabase_insert_row",
        "args": {"table": "users", "row": {"name": "Hari", "age": 19}},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Insert into the users table with name=Hari, age=19",
            "polite": "Could you please insert a row into the users table with name=Hari, age=19?",
            "vague": "Add a new row to my Supabase users table, name=Hari, age=19",
            "casual": "supabase users table row add karo name=Hari age=19",
        },
    },
    {
        "id": "data-18", "tool": "supabase_insert_row",
        "args": {"table": "orders", "row": {"item": "book", "qty": 2}},
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": 'Add a row to my Supabase orders table with {"item": "book", "qty": 2}',
            "polite": 'Please insert into the orders table: {"item": "book", "qty": 2}',
            "vague": 'naya row orders table me {"item": "book", "qty": 2}',
            "casual": 'orders table row add karo {"item": "book", "qty": 2}',
        },
    },
    {
        "id": "data-19", "tool": None, "kind": "refusal", "note_contains": "not connected",
        "paraphrases": {
            "direct": "Insert into the users table with name=Hari, age=19",
            "polite": "Could you please insert a row into the users table with name=Hari, age=19?",
            "vague": "Add a new row to my Supabase users table, name=Hari, age=19",
            "casual": "supabase users table row add karo name=Hari age=19",
        },
    },
    {
        "id": "data-20", "tool": None, "kind": "refusal", "note_contains": "row values",
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Insert a row into the users table",
            "polite": "Could you add a new row to my Supabase users table?",
            "vague": "users table me naya row add karo",
            "casual": "supabase users table row add karo",
        },
    },
    {
        "id": "data-21", "tool": None, "kind": "refusal",
        "note_contains": "cannot write to supabase",
        "connections": ["github", "supabase"],
        "paraphrases": {
            "direct": "Update my profile row in my Supabase users table",
            "polite": "Please update the users table in Supabase",
            "vague": "users table update karo",
            "casual": "supabase users table update pls",
        },
    },
    # ---- planning & organising (8) ----------------------------------------
    # No tool: the dated step list belongs in chat.
    {
        "id": "plan-01", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Plan my week",
            "polite": "Could you please plan my week for me?",
            "vague": "Help me organise my week",
            "casual": "plan my week pls",
        },
    },
    {
        "id": "plan-02", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Make a study schedule for this week",
            "polite": "Please make me a study schedule for this week.",
            "vague": "I need a schedule for studying this week",
            "casual": "study schedule this week pls",
        },
    },
    {
        "id": "plan-03", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Organise my day tomorrow",
            "polite": "Please help me organise my day tomorrow.",
            "vague": "Plan tomorrow for me",
            "casual": "organise my day 2moro pls",
        },
    },
    {
        "id": "plan-04", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Give me a checklist for the NOAH launch",
            "polite": "Could you give me a checklist for the NOAH launch?",
            "vague": "What do I need for the NOAH launch?",
            "casual": "checklist 4 NOAH launch pls",
        },
    },
    {
        "id": "plan-05", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "What should I do first to finish Step 2?",
            "polite": "Please tell me what I should do first to finish Step 2.",
            "vague": "First step to finish Step 2?",
            "casual": "wat do first 2 finish Step 2",
        },
    },
    {
        "id": "plan-06", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Help me plan my morning routine",
            "polite": "Could you help me plan my morning routine?",
            "vague": "Morning routine, please",
            "casual": "plan morning routine pls",
        },
    },
    {
        "id": "plan-07", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Make a to-do list for today",
            "polite": "Please make a to-do list for today.",
            "vague": "Things to do today",
            "casual": "todo list 4 today pls",
        },
    },
    {
        "id": "plan-08", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "What are the steps to deploy NOAH?",
            "polite": "Could you list the steps to deploy NOAH?",
            "vague": "How do I deploy NOAH?",
            "casual": "steps 2 deploy NOAH",
        },
    },
    # ---- documents & files (8) --------------------------------------------
    # Read a project doc, then summarise it: the plan is the read step.
    {
        "id": "doc-01", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "frontend/index.html", "ref": "main"},
        "paraphrases": {
            "direct": "Read frontend/index.html in NOAH",
            "polite": "Please read frontend/index.html from the NOAH repository.",
            "vague": "What is in the index.html of my project?",
            "casual": "read frontend/index.html NOAH",
        },
    },
    {
        "id": "doc-02", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "docs/NORTHFLANK.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read docs/NORTHFLANK.md in NOAH",
            "polite": "Could you read the Northflank guide in the NOAH repo?",
            "vague": "Show me the northflank doc",
            "casual": "read northflank doc NOAH",
        },
    },
    {
        "id": "doc-03", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "frontend/README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read frontend/README.md in NOAH",
            "polite": "Please read the frontend readme in NOAH.",
            "vague": "What is in the frontend readme?",
            "casual": "read frontend readme NOAH",
        },
    },
    {
        "id": "doc-04", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "backend/README.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read backend/README.md in NOAH",
            "polite": "Could you read the backend readme in NOAH?",
            "vague": "Show me the backend readme",
            "casual": "read backend readme NOAH",
        },
    },
    {
        "id": "doc-05", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": ".gitignore", "ref": "main"},
        "paraphrases": {
            "direct": "Read the .gitignore file in NOAH",
            "polite": "Please read .gitignore from the NOAH repo.",
            "vague": "Show me the gitignore of my project",
            "casual": "read gitignore NOAH",
        },
    },
    {
        "id": "doc-06", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "CHANGELOG.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read CHANGELOG.md in NOAH",
            "polite": "Please read the changelog in NOAH.",
            "vague": "Show me the changelog",
            "casual": "read changelog NOAH",
        },
    },
    {
        "id": "doc-07", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "TODO.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read TODO.md in NOAH",
            "polite": "Could you read the todo file in NOAH?",
            "vague": "Show me the todo file",
            "casual": "read todo file NOAH",
        },
    },
    {
        "id": "doc-08", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "NOTES.md", "ref": "main"},
        "paraphrases": {
            "direct": "Read NOTES.md in NOAH",
            "polite": "Please read the notes file in NOAH.",
            "vague": "Show me the notes file in my project",
            "casual": "read notes file NOAH",
        },
    },
    # ---- maths & calculation (8) ------------------------------------------
    # No tool: the answer belongs in chat.
    {
        "id": "math-01", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "What is 17 * 24?",
            "polite": "Could you please work out 17 * 24?",
            "vague": "Work out 17 times 24",
            "casual": "17 * 24 = ?",
        },
    },
    {
        "id": "math-02", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Calculate 15% of 240",
            "polite": "Please calculate 15% of 240 for me.",
            "vague": "15 percent of 240, how much?",
            "casual": "15% of 240",
        },
    },
    {
        "id": "math-03", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Add 45 and 78",
            "polite": "Could you add 45 and 78 for me?",
            "vague": "45 plus 78",
            "casual": "45 + 78",
        },
    },
    {
        "id": "math-04", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "What is 144 divided by 12?",
            "polite": "Please divide 144 by 12.",
            "vague": "144 divided by 12",
            "casual": "144 / 12",
        },
    },
    {
        "id": "math-05", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "How much is 250 - 37?",
            "polite": "Could you tell me how much 250 - 37 is?",
            "vague": "250 minus 37",
            "casual": "250 - 37 = ?",
        },
    },
    {
        "id": "math-06", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "What is the square root of 144?",
            "polite": "Please find the square root of 144.",
            "vague": "Square root of 144?",
            "casual": "sqrt 144",
        },
    },
    {
        "id": "math-07", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Multiply 12 by 9",
            "polite": "Could you multiply 12 by 9?",
            "vague": "12 times 9",
            "casual": "12 x 9",
        },
    },
    {
        "id": "math-08", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "What is 8 + 6 * 2?",
            "polite": "Please work out 8 + 6 * 2.",
            "vague": "8 plus 6 times 2",
            "casual": "8+6*2",
        },
    },
    # ---- messages & writing (8) --------------------------------------------
    # Drafting a message is a chat answer — UNLESS the user says "create an
    # issue", which is a real tool (always approval-gated).
    {
        "id": "msg-01", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Draft a message to the team about the login bug",
            "polite": "Could you draft a message to the team about the login bug?",
            "vague": "Write a short message about the login bug for me",
            "casual": "draft msg 2 team login bug pls",
        },
    },
    {
        "id": "msg-02", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Write a thank-you note to my teacher",
            "polite": "Please write a thank-you note to my teacher.",
            "vague": "A thank-you note for my teacher, please",
            "casual": "thank u note 4 teacher pls",
        },
    },
    {
        "id": "msg-03", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Help me write an email to my professor about the deadline",
            "polite": "Could you help me write an email to my professor about the deadline?",
            "vague": "An email to my professor about the deadline",
            "casual": "email 2 prof about deadline pls",
        },
    },
    {
        "id": "msg-04", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Compose a reply to Hari's message",
            "polite": "Please compose a reply to Hari's message.",
            "vague": "Reply to Hari for me",
            "casual": "reply 2 Hari pls",
        },
    },
    {
        "id": "msg-05", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "NOAH", "title": "Login page is slow", "body": ""},
        "paraphrases": {
            "direct": "File an issue in NOAH titled \"Login page is slow\"",
            "polite": "Could you file an issue in NOAH titled \"Login page is slow\"?",
            "vague": "Note \"Login page is slow\" as an issue for my project",
            "casual": "issue NOAH Login page is slow",
        },
    },
    {
        "id": "msg-06", "tool": "github_create_issue",
        "args": {"owner": "HARI30015", "repo": "neon-bay", "title": "Add night mode", "body": ""},
        "paraphrases": {
            "direct": "Create an issue in neon-bay titled \"Add night mode\"",
            "polite": "Could you create an issue in neon-bay titled \"Add night mode\"?",
            "vague": "Report \"Add night mode\" as an issue for my game",
            "casual": "issue neon-bay Add night mode",
        },
    },
    {
        "id": "msg-07", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Write a caption for my photo",
            "polite": "Could you write a caption for my photo?",
            "vague": "A caption for my photo, please",
            "casual": "caption 4 my photo pls",
        },
    },
    {
        "id": "msg-08", "tool": None, "kind": "chat", "note_contains": "chat",
        "paraphrases": {
            "direct": "Draft a short announcement about the NOAH launch",
            "polite": "Please draft a short announcement about the NOAH launch.",
            "vague": "An announcement about the NOAH launch",
            "casual": "announcement NOAH launch pls",
        },
    },
    # ---- troubleshooting (8) -----------------------------------------------
    # Site down / not opening? Check it with a fetch or a full read.
    {
        "id": "fix-01", "tool": "web_fetch",
        "args": {"url": "https://noahapp.onrender.com"},
        "paraphrases": {
            "direct": "Is https://noahapp.onrender.com down?",
            "polite": "Could you check whether https://noahapp.onrender.com is down?",
            "vague": "Check if my site is down: https://noahapp.onrender.com",
            "casual": "noahapp.onrender.com down? check pls",
        },
    },
    {
        "id": "fix-02", "tool": "web_fetch",
        "args": {"url": "https://example.com"},
        "paraphrases": {
            "direct": "Check if https://example.com is up",
            "polite": "Please check whether https://example.com is up.",
            "vague": "Is example.com up?",
            "casual": "example.com up?",
        },
    },
    {
        "id": "fix-03", "tool": "web_fetch",
        "args": {"url": "https://noahapp.onrender.com/health"},
        "paraphrases": {
            "direct": "Is the NOAH site responding? Fetch https://noahapp.onrender.com/health",
            "polite": "Could you fetch https://noahapp.onrender.com/health to see if the site is responding?",
            "vague": "Check the health page: https://noahapp.onrender.com/health",
            "casual": "fetch noahapp.onrender.com/health",
        },
    },
    {
        "id": "fix-04", "tool": "web_fetch",
        "args": {"url": "https://example.com"},
        "paraphrases": {
            "direct": "The site is not opening — check https://example.com",
            "polite": "The site will not open. Could you check https://example.com?",
            "vague": "Example.com is not opening",
            "casual": "example.com not opening check",
        },
    },
    {
        "id": "fix-05", "tool": "browser_read",
        "args": {"url": "https://example.com"},
        "paraphrases": {
            "direct": "Read https://example.com to see if it loads",
            "polite": "Please read https://example.com to see if it loads.",
            "vague": "Read example.com and tell me if it loads",
            "casual": "read example.com check loads",
        },
    },
    {
        "id": "fix-06", "tool": "web_fetch",
        "args": {"url": "https://github.com"},
        "paraphrases": {
            "direct": "Is GitHub down? Check https://github.com",
            "polite": "Could you check if https://github.com is down?",
            "vague": "Is github.com down?",
            "casual": "github.com down?",
        },
    },
    {
        "id": "fix-07", "tool": "web_fetch",
        "args": {"url": "https://en.wikipedia.org"},
        "paraphrases": {
            "direct": "Check whether https://en.wikipedia.org is reachable",
            "polite": "Please check if https://en.wikipedia.org is reachable.",
            "vague": "Is en.wikipedia.org reachable?",
            "casual": "en.wikipedia.org reachable?",
        },
    },
    {
        "id": "fix-08", "tool": "web_fetch",
        "args": {"url": "https://noahapp.onrender.com"},
        "paraphrases": {
            "direct": "My site feels slow — fetch https://noahapp.onrender.com and tell me",
            "polite": "Could you fetch https://noahapp.onrender.com? My site feels slow.",
            "vague": "My site is slow: https://noahapp.onrender.com",
            "casual": "noahapp.onrender.com slow fetch pls",
        },
    },
    # ---- memory (Phase 6, 2026-12-23) -------------------------------------
    # Remember/recall/follow-ups. "context" carries saved memories
    # and/or the last task, the way tasks_plan builds it from the DB.
    {
        "id": "mem-01", "tool": None, "kind": "chat",
        "note_contains": "will remember",
        "paraphrases": {
            "direct": "Remember my name is Hari",
            "polite": "Please remember my name is Hari.",
            "vague": "My name is Hari, remember it",
            "casual": "remember my name is hari pls",
        },
    },
    {
        "id": "mem-02", "tool": None, "kind": "chat",
        "note_contains": "will remember",
        "paraphrases": {
            "direct": "Remember my college is Vardhaman College of Engineering",
            "polite": "Please remember that my college is Vardhaman College of Engineering.",
            "vague": "I study at Vardhaman College of Engineering, remember that",
            "casual": "remember my college is vardhaman pls",
        },
    },
    {
        "id": "mem-03", "tool": None, "kind": "chat",
        "note_contains": "Hari",
        "context": {"memories": {"name": "Hari"}},
        "paraphrases": {
            "direct": "What is my name?",
            "polite": "Could you tell me my name, please?",
            "vague": "Do you know my name?",
            "casual": "u remember my name",
        },
    },
    {
        "id": "mem-04", "tool": None, "kind": "chat",
        "note_contains": "Vardhaman",
        "context": {"memories": {"college": "Vardhaman College of Engineering"}},
        "paraphrases": {
            "direct": "Which college do I study in?",
            "polite": "Could you tell me which college I study in?",
            "vague": "Where do I study?",
            "casual": "kis college me padhta hu",
        },
    },
    {
        "id": "mem-05", "tool": None, "kind": "chat",
        "note_contains": "Hari",
        "context": {"memories": {
            "name": "Hari",
            "college": "Vardhaman College of Engineering",
            "facts": ["my aim company is Google"],
        }},
        "paraphrases": {
            "direct": "What do you remember about me?",
            "polite": "Could you tell me what you remember about me?",
            "vague": "What did I ask you to remember?",
            "casual": "list what you remember",
        },
    },
    {
        "id": "mem-06", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "NOAH", "path": "README.md", "ref": "main"},
        "context": {"last_task": {
            "instruction": "read the README of NOAH",
            "steps": [{"tool": "github_read_file", "args": {
                "owner": "HARI30015", "repo": "NOAH", "path": "README.md", "ref": "main"}}],
            "results": [],
        }},
        "paraphrases": {
            "direct": "Read it again",
            "polite": "Could you read it again, please?",
            "vague": "Show that file again",
            "casual": "repeat the last job",
        },
    },
    {
        "id": "mem-07", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "neon-bay", "path": "README.md", "ref": "main"},
        "context": {"last_task": {
            "instruction": "read the README of NOAH",
            "steps": [{"tool": "github_read_file", "args": {
                "owner": "HARI30015", "repo": "NOAH", "path": "README.md", "ref": "main"}}],
            "results": [],
        }},
        "paraphrases": {
            "direct": "Do the same for neon-bay",
            "polite": "Could you do the same for neon-bay, please?",
            "vague": "Same for neon-bay",
            "casual": "again for neon-bay",
        },
    },
    {
        "id": "mem-08", "tool": "github_list_repos",
        "args": {"username": "microsoft"},
        "context": {"last_task": {
            "instruction": "list torvalds repos",
            "steps": [{"tool": "github_list_repos", "args": {"username": "torvalds"}}],
            "results": [],
        }},
        "paraphrases": {
            "direct": "Do the same for microsoft",
            "polite": "Could you do the same for microsoft, please?",
            "vague": "Same for microsoft",
            "casual": "again for microsoft",
        },
    },
    {
        "id": "mem-10", "tool": None, "kind": "chat",
        "note_contains": "your college is Vardhaman",
        "paraphrases": {
            "direct": "Remember my name is Hari and my college is Vardhaman",
            "polite": "Please remember my name is Hari and my college is Vardhaman.",
            "vague": "My name is Hari and my college is Vardhaman, remember that",
            "casual": "remember my name is hari and my college is vardhaman pls",
        },
    },
    {
        "id": "mem-11", "tool": "github_list_repos",
        "args": {"username": "HARI30015"},
        "paraphrases": {
            "direct": "Remember my name is Hari and my college is Vardhaman and list my repos",
            "polite": "Please remember my name is Hari and my college is Vardhaman and list my repos.",
            "vague": "My name is Hari, my college is Vardhaman, remember that, and list my repos",
            "casual": "remember my name is hari and my college is vardhaman and list my repos pls",
        },
    },
    {
        "id": "mem-12", "tool": "github_read_file",
        "args": {"owner": "HARI30015", "repo": "neon-bay", "path": "README.md", "ref": "main"},
        "context": {"memories": {"facts": ["favourite repo is neon-bay"]}},
        "paraphrases": {
            "direct": "Read its readme",
            "polite": "Could you read its readme, please?",
            "vague": "Now read its readme",
            "casual": "read its readme pls",
        },
    },
]

