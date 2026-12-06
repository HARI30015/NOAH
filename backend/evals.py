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
]
