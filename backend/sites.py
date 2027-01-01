"""NOAH Step 2c — site registry (data, not code that calls anything).

Every site NOAH might act on, and how. The planner consults this before
planning: if a task names a site that needs a connection the user has not
made, or a site with no supported way to act, the plan says so instead of
inventing a tool.

Rules this registry encodes (agreed with the user):
- NOAH never signs in with a password, and never asks for one. A site is
  only usable if it has an official API key / token / OAuth connection
  that the user creates and connects themselves.
- Login-gated sites (OTP, CAPTCHA, 2FA, bot checks) are NOT doable by
  giving NOAH "every detail" — the lock is on the site's side.
- `tools` lists the NOAH tools that cover the site today (empty = no tool
  yet, even if the site has an API).
- `needs_connection_for` lists the tools that need the user's own token.
  Read-only public tools need no connection.
"""

# Sites with a real public/official API. `needs` is what the user must
# connect (the name of the connection in NOAH's Connections); "none"
# means the site is usable without connecting anything.
SITES = {
    "github": {
        "name": "GitHub",
        "keywords": ["github", "gh repo", "my repo", "my repos"],
        "method": "api",
        "needs": "github",
        "tools": ["github_list_repos", "github_read_file", "github_write_file", "github_create_issue"],
        "needs_connection_for": ["github_write_file", "github_create_issue"],
        "status": "ready",
        "connect_how": (
            "GitHub Settings -> Developer settings -> Personal access tokens "
            "-> fine-grained token, Contents read+write, only the repos you choose."
        ),
        "notes": "Public repos/files need no connection. Writing needs your token.",
    },
    "supabase": {
        "name": "Supabase",
        "keywords": ["supabase"],
        "method": "api",
        "needs": "supabase",
        "tools": ["supabase_read_table", "supabase_insert_row"],
        "needs_connection_for": ["supabase_read_table", "supabase_insert_row"],
        "status": "ready",
        "connect_how": (
            "Supabase dashboard -> your project -> Project Settings -> API: "
            "copy the project ref (the 20-character part of the project URL) "
            "and the anon public key (or the service_role key if you want to "
            "bypass row-level security). Save both in NOAH's Connections."
        ),
        "notes": "Reading a table and inserting a new row (with your "
                 "approval) need your Supabase connection (project "
                 "ref + API key). Updating or deleting existing rows, "
                 "listing projects or tables, storage, and "
                 "database status are not built yet. NOAH's own database "
                 "runs on Supabase, but that is not the same as acting on "
                 "YOUR Supabase account — that needs your token.",
    },
    "notion": {
        "name": "Notion",
        "keywords": ["notion"],
        "method": "api",
        "needs": "notion",
        "tools": [],
        "needs_connection_for": [],
        "status": "needs_tool",
        "connect_how": (
            "Notion Settings -> My connections -> Develop or manage integrations "
            "-> New integration, then share the pages it may touch. API: "
            "api.notion.com, Bearer token, Notion-Version header."
        ),
        "notes": "Official API, needs an integration token the user creates.",
    },
    "todoist": {
        "name": "Todoist",
        "keywords": ["todoist"],
        "method": "api",
        "needs": "todoist",
        "tools": [],
        "needs_connection_for": [],
        "status": "needs_tool",
        "connect_how": (
            "Todoist Settings -> Integrations -> API token. API: "
            "api.todoist.com/rest/v2, Bearer personal token."
        ),
        "notes": "Official REST API, needs a personal token the user creates.",
    },
    "trello": {
        "name": "Trello",
        "keywords": ["trello"],
        "method": "api",
        "needs": "trello",
        "tools": [],
        "needs_connection_for": [],
        "status": "needs_tool",
        "connect_how": (
            "trello.com/app-key for the API key, then authorise a token for it. "
            "API: api.trello.com/1, key + token as query params."
        ),
        "notes": "Official REST API, needs a key + token the user creates.",
    },
    "google": {
        "name": "Google (Gmail / Drive)",
        "keywords": ["google", "gmail", "google drive", "drive"],
        "method": "api",
        "needs": "google",
        "tools": [],
        "needs_connection_for": [],
        "status": "needs_tool",
        "connect_how": (
            "'Sign in with Google' (OAuth) on Google's own sign-in page. "
            "NOAH never sees your Google password."
        ),
        "notes": "Official Google APIs exist, but the OAuth connection is not built yet.",
    },
}

# Sites the user may name that NOAH has no supported way to act on.
# The reason is always about the site, not about missing details.
UNSUPPORTED_SITES = {
    "instagram": "Instagram needs a login and blocks automation; posting needs a business account and an official connection NOAH does not have.",
    "facebook": "Facebook needs a login and blocks automation; NOAH never signs in with passwords.",
    "whatsapp": "WhatsApp has no public API for personal accounts; NOAH cannot send messages as you.",
    "twitter": "Posting on X/Twitter needs a paid API plan and a login; not connected.",
    "x.com": "Posting on X/Twitter needs a paid API plan and a login; not connected.",
    "telegram": "Telegram needs a bot token and a login-gated setup; not connected.",
    "linkedin": "LinkedIn needs a login and blocks automation; NOAH never signs in with passwords.",
    "youtube": "Uploading or commenting on YouTube needs a Google sign-in (OAuth); not connected.",
    "netflix": "Netflix has no public API and needs a login; nothing to act on.",
    # Round 22 (daily mirror training 2026-12-22): "spotify gaana
    # chalao" got the generic note — name the site honestly.
    "spotify": "Spotify playback needs a login and a connected account; NOAH cannot play music as you.",
    "bank": "Banks block automation by design; NOAH can never act on a bank account.",
    # Round 22: coding-profile / dashboard sites named in asks
    # got the generic note — name the limit honestly.
    "leetcode": "LeetCode profiles need your username and a tool that is not built yet; NOAH cannot sign in as you.",
    "codeforces": "Codeforces ratings need your handle and a tool that is not built yet.",
    "hackerrank": "HackerRank profiles need a login and a tool that is not built yet; NOAH cannot sign in as you.",
    "geeksforgeeks": "GeeksforGeeks reading is not built yet; ask the topic in chat and I will explain it.",
    "stackoverflow": "Stack Overflow search is not built yet; paste the error in chat and I will explain it.",
    "vercel": "The Vercel dashboard needs your login; NOAH cannot open it as you.",
    "render": "The Render dashboard needs your login; NOAH cannot open it as you.",
}

# tool -> (site key, connection needed to run it). None = no site/connection.
TOOL_SITE = {
    "github_list_repos": ("github", None),
    "github_read_file": ("github", None),
    "web_fetch": (None, None),
    "browser_read": (None, None),
    "github_write_file": ("github", "github"),
    "github_create_issue": ("github", "github"),
    "supabase_read_table": ("supabase", "supabase"),
    "supabase_insert_row": ("supabase", "supabase"),
}


def detect_sites(instruction):
    """Site keys mentioned in the instruction (supported + unsupported)."""
    low = instruction.lower()
    found = []
    for key, site in SITES.items():
        if any(kw in low for kw in site["keywords"]):
            found.append(key)
    for key in UNSUPPORTED_SITES:
        if key in low and key not in found:
            found.append(key)
    return found


def needs_tool_note(instruction):
    """A clear note if the instruction asks a site for data whose tool is
    not built yet (Supabase, Notion, Todoist, Trello, Google), else ''.

    Only fires for the site's own words — bare "google" does not count
    (a "Google repos" ask is a GitHub job, not a Google-data job).
    """
    low = instruction.lower()
    triggers = {
        "supabase": ["supabase"],
        "notion": ["notion"],
        "todoist": ["todoist"],
        "trello": ["trello"],
        "google": ["gmail", "google drive", "my google", "google docs", "google sheets"],
    }
    for key, site in SITES.items():
        if site.get("status") != "needs_tool":
            continue
        if any(t in low for t in triggers.get(key, [])):
            return (
                f"{site['name']} needs a connection and a tool that is not "
                f"built yet. {site.get('connect_how', '')} The tool comes "
                "in a later step — for now I can only tell you what "
                "connecting takes."
            )
    return ""


def unsupported_note(instruction):
    """A clear note if the instruction names an unsupported site, else ''."""
    low = instruction.lower()
    for key, reason in UNSUPPORTED_SITES.items():
        if key in low:
            return (
                f"That site ({key}) has no supported way for NOAH to act yet: "
                f"{reason} If you want it, it needs its official connection "
                "built first — tell me which site and I can say what that takes."
            )
    return ""


def check_steps(steps, connections):
    """Drop planned steps whose site connection the user has not made.

    `steps` is a list of TaskStep-like objects (with .tool and .args).
    `connections` is a set of connection names the user has made
    (e.g. {"github_token"}). Returns (kept_steps, note).
    """
    kept, notes = [], []
    for step in steps:
        _site, needed = TOOL_SITE.get(step.tool, (None, None))
        if needed and needed not in (connections or set()):
            site = SITES.get(_site or "", {})
            notes.append(
                f"{site.get('name', _site or 'That site')} is not connected yet — "
                "connect it in Connections first. "
                f"{site.get('connect_how', '')}"
            )
            continue
        kept.append(step)
    return kept, " ".join(notes)
