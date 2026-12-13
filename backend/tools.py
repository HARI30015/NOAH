"""NOAH Step 2b tools — read-only tools plus GitHub write tools.

Read tools (2a): github_list_repos, github_read_file, web_fetch — no auth.
Write tools (2b): github_write_file, github_create_issue — these NEED the
calling user's own GitHub token, passed in as `token` (never stored in a
plan, never logged). Without a token they fail with "Connect GitHub first".
Write tools are always approval-gated by the caller (see main.py).

Every tool runs with a 20-second timeout. Write tools use the GitHub REST
API with the user's token; read-back verification helpers live here too.
"""

import base64
import html
import http.client
import ipaddress
import json
import re
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 20
MAX_BODY = 200_000  # bytes read from a fetched page, at most
USER_AGENT = "NOAH/2b (task tools)"

TOOLS = {
    "github_list_repos": {
        "description": "List a GitHub user's public repositories.",
        "args": {"username": "GitHub username, e.g. HARI30015"},
        "read_only": True,
        "permission": "READ",
    },
    "github_read_file": {
        "description": "Read one file from a public GitHub repository.",
        "args": {
            "owner": "repo owner",
            "repo": "repo name",
            "path": "file path inside the repo, e.g. README.md",
            "ref": "branch or tag, default main",
        },
        "read_only": True,
        "permission": "READ",
    },
    "web_fetch": {
        "description": "Fetch a public web page; returns its title and text.",
        "args": {"url": "public http(s) URL"},
        "read_only": True,
        "permission": "READ",
    },
    "browser_read": {
        "description": (
            "Read a public web page like a browser would: title plus the full "
            "readable text (up to ~5000 chars). Plain HTTP only — no login, "
            "no clicking, no JavaScript rendering in this slice."
        ),
        "args": {"url": "public http(s) URL"},
        "read_only": True,
        "permission": "READ",
    },
    "supabase_read_table": {
        "description": (
            "Read rows from one table in the user's Supabase project "
            "(needs the user's connected Supabase project ref + API key)."
        ),
        "args": {
            "project_ref": "Supabase project ref (20 lowercase letters/digits); omit to use the saved connection",
            "table": "table name, e.g. users",
            "limit": "max rows, default 20",
        },
        "read_only": True,
        "permission": "READ",
    },
    "github_write_file": {
        "description": "Create or update a file in a GitHub repo (needs the user's connected GitHub token, and approval).",
        "args": {
            "owner": "repo owner",
            "repo": "repo name",
            "path": "file path inside the repo, e.g. README.md",
            "content": "full new file content",
            "message": "commit message",
            "branch": "branch, default main",
        },
        "read_only": False,
        "permission": "WRITE",
        "needs_approval": True,
    },
    "github_create_issue": {
        "description": "Create an issue in a GitHub repo (needs the user's connected GitHub token, and approval).",
        "args": {
            "owner": "repo owner",
            "repo": "repo name",
            "title": "issue title",
            "body": "issue body, optional",
        },
        "read_only": False,
        "permission": "WRITE",
        "needs_approval": True,
    },
}


class ToolError(Exception):
    """A tool ran but could not produce a result (bad args, 404, timeout…)."""


def _get_json(url):
    # Unauthenticated GitHub reads are rate-limited per IP (403), and that
    # limit is often transient — seen 2026-12-11: the same list-repos call
    # failed 403, then succeeded 8 of the next 10 tries. Retry a 403 twice
    # with a short pause before giving up; every other error fails at once.
    for attempt in range(3):
        req = urllib.request.Request(
            url,
            headers={"Accept": "application/vnd.github+json", "User-Agent": USER_AGENT},
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ToolError(f"Not found (404): {url}")
            if e.code == 403:
                if attempt < 2:
                    time.sleep(1 + attempt)
                    continue
                raise ToolError("GitHub rate limit reached (403). Try again later.")
            raise ToolError(f"GitHub returned HTTP {e.code}")
        except urllib.error.URLError as e:
            raise ToolError(f"Network error: {e.reason}")
        except TimeoutError:
            raise ToolError("Timed out after 20 seconds")


def _get_text(url, accept):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": USER_AGENT})
    last_error = None
    for _attempt in range(2):
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                body = resp.read(MAX_BODY).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ToolError(f"Not found (404): {url}")
            raise ToolError(f"HTTP {e.code} fetching {url}")
        except (http.client.IncompleteRead, http.client.RemoteDisconnected) as e:
            # Truncated/chunked reads happen intermittently (seen against
            # Render's free tier through this VM's egress proxy): the body
            # just stops mid-stream. One retry is safe — read-only GET.
            last_error = e
            continue
        except urllib.error.URLError as e:
            raise ToolError(f"Network error: {e.reason}")
        except TimeoutError:
            raise ToolError("Timed out after 20 seconds")
        if not body.strip():
            # A 200 with an empty body is the same dropped connection in
            # another shape — retry once, then fail honestly.
            last_error = "empty response"
            continue
        return body
    raise ToolError(f"Network error: connection dropped while fetching {url} ({last_error})")


def _require_token(token):
    """Write tools need the user's own GitHub token. No token, no call."""
    if not token or not isinstance(token, str) or not token.strip():
        raise ToolError(
            "Connect GitHub first — save a GitHub token in Connections, "
            "then try again. NOAH never asks for your GitHub password."
        )
    return token.strip()


def _require_supabase_token(token):
    """Supabase reads need the user's own Supabase API key. No key, no call."""
    if not token or not isinstance(token, str) or not token.strip():
        raise ToolError(
            "Connect Supabase first — save your Supabase project ref and "
            "API key in Connections, then try again. NOAH never asks for "
            "your Supabase password."
        )
    return token.strip()


def _validate_supabase_ref(project_ref):
    """A Supabase project ref is 20 lowercase letters/digits.

    Anything else is rejected before any network call, so a typo'd or
    made-up ref fails cleanly instead of hitting a wrong host.
    """
    if not project_ref or not isinstance(project_ref, str):
        raise ToolError(
            "supabase_read_table needs a project_ref — connect Supabase in "
            "Connections, or name the project ref in the instruction."
        )
    ref = project_ref.strip().lower()
    if not re.fullmatch(r"[a-z0-9]{20}", ref):
        raise ToolError(
            f"That does not look like a Supabase project ref: {project_ref!r}. "
            "A project ref is 20 lowercase letters and digits, from your "
            "Supabase dashboard (Project Settings -> General)."
        )
    return ref


def _validate_supabase_table(table):
    if not table or not isinstance(table, str):
        raise ToolError("supabase_read_table needs a table name")
    name = table.strip()
    if not re.fullmatch(r"[A-Za-z0-9_]{1,63}", name):
        raise ToolError(f"Not a valid Supabase table name: {table!r}")
    return name


def supabase_read_table(project_ref, table, limit=20, token=None):
    """Read rows from one table via the Supabase REST API (PostgREST).

    SSRF safety: the host is always `<ref>.supabase.co` over https, and
    the ref is format-checked above, so no user input can steer the
    request at any other host. The token is the user's own Supabase API
    key (anon/public, or service_role to bypass row-level security);
    it is sent only to that project's Supabase host, never logged.
    Returns the rows (capped at 100, JSON-truncated at ~8000 chars).
    """
    # Token first: with nothing connected at all, the honest failure is
    # "Connect Supabase first", not a complaint about a missing ref.
    token = _require_supabase_token(token)
    ref = _validate_supabase_ref(project_ref)
    name = _validate_supabase_table(table)
    try:
        limit = int(limit or 20)
    except (TypeError, ValueError):
        raise ToolError(f"supabase_read_table limit must be a number, got {limit!r}")
    limit = max(1, min(100, limit))
    url = (
        f"https://{ref}.supabase.co/rest/v1/{urllib.parse.quote(name)}"
        f"?select=*&limit={limit}"
    )
    req = urllib.request.Request(
        url,
        headers={
            "apikey": token,
            "Authorization": f"Bearer {token}",
            "Accept": "application/json",
            "User-Agent": USER_AGENT,
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            raise ToolError(
                "Supabase rejected the saved key (401/403). Reconnect "
                "Supabase with a fresh key in Connections."
            )
        if e.code == 404:
            raise ToolError(
                f"Table {name!r} was not found in that Supabase project "
                "(404). Check the table name."
            )
        raise ToolError(f"Supabase returned HTTP {e.code} reading {name!r}.")
    except urllib.error.URLError as e:
        raise ToolError(
            f"Could not reach Supabase project {ref!r} — check the project "
            f"ref. ({e.reason})"
        )
    except (http.client.RemoteDisconnected, ConnectionError):
        # Same wildcard-DNS case as the timeout below: a nonexistent ref
        # gets an address and the far end just closes the connection.
        raise ToolError(
            f"Could not reach Supabase project {ref!r} — check the project "
            "ref. (connection closed)"
        )
    except TimeoutError:
        # *.supabase.co resolves through a wildcard, so even a nonexistent
        # project ref gets an address and the connect hangs until the
        # timeout instead of failing DNS. A timeout is still "unreachable".
        raise ToolError(
            f"Could not reach Supabase project {ref!r} — check the project "
            "ref. (timed out after 20 seconds)"
        )
    if not isinstance(data, list):
        raise ToolError(f"Supabase returned an unexpected result reading {name!r}.")
    rows = data
    text = json.dumps(rows)
    if len(text) > 8000:
        # Keep the first rows that fit, and say so — never silently cut a row.
        kept = []
        for row in rows:
            if len(json.dumps(kept + [row])) > 8000:
                break
            kept.append(row)
        rows = kept
    return {
        "project_ref": ref,
        "table": name,
        "limit": limit,
        "count": len(rows),
        "rows": rows,
        "truncated": len(rows) < len(data),
    }


def _gh_request(method, url, token, body=None):
    """One authenticated GitHub API call. Never logs the token."""
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": USER_AGENT,
        "Authorization": f"Bearer {token}",
    }
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            raw = resp.read().decode("utf-8", "replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError as e:
        try:
            detail = json.loads(e.read().decode("utf-8", "replace")).get("message", "")
        except Exception:
            detail = ""
        if e.code == 401:
            raise ToolError(
                "GitHub rejected the saved token (401). Reconnect GitHub "
                "with a fresh token in Connections."
            )
        if e.code == 403:
            raise ToolError(
                f"GitHub refused this action (403). {detail or 'The token may lack permission for this repo.'}"
            )
        if e.code == 404:
            raise ToolError(f"Not found on GitHub (404). {detail}")
        if e.code == 422:
            raise ToolError(f"GitHub rejected the request (422). {detail}")
        raise ToolError(f"GitHub returned HTTP {e.code}. {detail}")
    except urllib.error.URLError as e:
        raise ToolError(f"Network error: {e.reason}")
    except TimeoutError:
        raise ToolError("Timed out after 20 seconds")


def _validate_repo(owner, repo):
    for name, value in (("owner", owner), ("repo", repo)):
        if not value or not isinstance(value, str):
            raise ToolError(f"Need a {name} for the GitHub repo")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,99}", value.strip()):
            raise ToolError(f"Not a valid GitHub {name}: {value!r}")
    return owner.strip(), repo.strip()


def _gh_contents_url(owner, repo, path, ref="main"):
    return (
        "https://api.github.com/repos/"
        f"{urllib.parse.quote(owner)}/{urllib.parse.quote(repo)}/contents/"
        f"{urllib.parse.quote(path)}?ref={urllib.parse.quote(ref)}"
    )


def github_read_file_content(owner, repo, path, ref="main", token=None):
    """Full file text from GitHub (no truncation). Used by the verifier."""
    owner, repo = _validate_repo(owner, repo)
    if not path or not isinstance(path, str):
        raise ToolError("github_read_file needs a path")
    path = path.strip().lstrip("/")
    headers = {"Accept": "application/vnd.github.raw", "User-Agent": USER_AGENT}
    if token:
        headers["Authorization"] = f"Bearer {token.strip()}"
    # Same transient unauthenticated 403 as _get_json: retry twice when no
    # token is in play. With a token, a 403 is a permission answer — fail
    # at once instead of repeating it.
    for attempt in range(3):
        req = urllib.request.Request(
            _gh_contents_url(owner, repo, path, ref or "main"), headers=headers
        )
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                return resp.read(MAX_BODY).decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise ToolError(f"File not found on GitHub (404): {owner}/{repo}/{path}")
            if e.code == 401:
                raise ToolError("GitHub rejected the saved token (401). Reconnect GitHub.")
            if e.code == 403 and not token and attempt < 2:
                time.sleep(1 + attempt)
                continue
            raise ToolError(f"GitHub returned HTTP {e.code} reading {path}")
        except urllib.error.URLError as e:
            raise ToolError(f"Network error: {e.reason}")
        except TimeoutError:
            raise ToolError("Timed out after 20 seconds")


def github_write_file(owner, repo, path, content, message, branch="main", token=None):
    """Create or update one file via the GitHub contents API.

    Reads the file first for its SHA (404 = new file), then PUTs the new
    content (base64). Returns the commit SHA and the file URL.
    """
    token = _require_token(token)
    owner, repo = _validate_repo(owner, repo)
    if not path or not isinstance(path, str):
        raise ToolError("github_write_file needs a path")
    if content is None or not isinstance(content, str) or not content.strip():
        raise ToolError(
            "github_write_file needs content — say what should go in the file."
        )
    if not message or not isinstance(message, str) or not message.strip():
        raise ToolError("github_write_file needs a commit message")
    path = path.strip().lstrip("/")
    branch = (branch or "main").strip()
    url = _gh_contents_url(owner, repo, path, branch)
    # Existing file? Its SHA is required to update it; 404 means new file.
    sha = None
    try:
        current = _gh_request("GET", url, token)
        sha = current.get("sha")
    except ToolError as e:
        if "404" not in str(e):
            raise
    body = {
        "message": message.strip(),
        "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
        "branch": branch,
    }
    if sha:
        body["sha"] = sha
    result = _gh_request("PUT", url, token, body)
    commit = result.get("commit", {}) or {}
    content_info = result.get("content", {}) or {}
    return {
        "owner": owner,
        "repo": repo,
        "path": path,
        "branch": branch,
        "created": bool(sha is None),
        "commit_sha": commit.get("sha"),
        "url": content_info.get("html_url") or content_info.get("url"),
    }


def github_create_issue(owner, repo, title, body="", token=None):
    """Create an issue. Returns its number and URL."""
    token = _require_token(token)
    owner, repo = _validate_repo(owner, repo)
    if not title or not isinstance(title, str) or not title.strip():
        raise ToolError("github_create_issue needs a title")
    result = _gh_request(
        "POST",
        f"https://api.github.com/repos/{urllib.parse.quote(owner)}/{urllib.parse.quote(repo)}/issues",
        token,
        {"title": title.strip(), "body": (body or "") if isinstance(body, str) else ""},
    )
    return {
        "owner": owner,
        "repo": repo,
        "number": result.get("number"),
        "url": result.get("html_url"),
        "title": result.get("title"),
    }


def github_get_issue(owner, repo, number, token=None):
    """Fetch one issue back by number (verifier)."""
    owner, repo = _validate_repo(owner, repo)
    url = (
        f"https://api.github.com/repos/{urllib.parse.quote(owner)}/"
        f"{urllib.parse.quote(repo)}/issues/{int(number)}"
    )
    if token:
        return _gh_request("GET", url, token)
    return _get_json(url)


def github_list_repos(username):
    """List a user's public repos. Returns a list of small repo dicts."""
    if not username or not isinstance(username, str):
        raise ToolError("github_list_repos needs a username")
    username = username.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", username):
        raise ToolError(f"Not a valid GitHub username: {username!r}")
    data = _get_json(
        f"https://api.github.com/users/{username}/repos?per_page=100&sort=updated"
    )
    if isinstance(data, dict) and data.get("message"):
        raise ToolError(f"GitHub error: {data['message']}")
    return [
        {
            "name": r.get("name"),
            "full_name": r.get("full_name"),
            "description": r.get("description"),
            "url": r.get("html_url"),
            "language": r.get("language"),
            "stars": r.get("stargazers_count"),
        }
        for r in data
    ]


def github_read_file(owner, repo, path, ref="main"):
    """Read one file from a public repo. Returns the file text (truncated)."""
    for name, value in (("owner", owner), ("repo", repo), ("path", path)):
        if not value or not isinstance(value, str):
            raise ToolError(f"github_read_file needs a {name}")
    owner, repo, path = owner.strip(), repo.strip(), path.strip().lstrip("/")
    ref = (ref or "main").strip()
    text = github_read_file_content(owner, repo, path, ref)
    if len(text) > 8000:
        text = text[:8000] + "\n…(truncated to 8000 chars)"
    return {"owner": owner, "repo": repo, "path": path, "ref": ref, "content": text}


def _is_public_host(hostname):
    """Resolve a hostname and refuse private/loopback/reserved addresses.

    Uses explicit private ranges, not `is_global`: this VM's egress NAT
    resolves public hosts to shared 198.18.x.x addresses, which are not
    global per ipaddress but are not local targets either — refusing them
    would break every fetch here while still working on Render.
    """
    private_nets = [
        ipaddress.ip_network("0.0.0.0/8"),
        ipaddress.ip_network("10.0.0.0/8"),
        ipaddress.ip_network("172.16.0.0/12"),
        ipaddress.ip_network("192.168.0.0/16"),
        ipaddress.ip_network("169.254.0.0/16"),
        ipaddress.ip_network("::1/128"),
        ipaddress.ip_network("fc00::/7"),
        ipaddress.ip_network("fe80::/10"),
    ]
    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror:
        raise ToolError(f"Could not resolve host: {hostname}")
    for _family, _type, _proto, _canon, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_loopback or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise ToolError(f"Refused non-public address for {hostname}: {ip}")
        if any(ip in net for net in private_nets):
            raise ToolError(f"Refused non-public address for {hostname}: {ip}")
    return True


def web_fetch(url):
    """Fetch a public URL. Returns title + first ~2000 chars of text."""
    if not url or not isinstance(url, str):
        raise ToolError("web_fetch needs a url")
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ToolError(f"Only http(s) URLs are allowed, not {parsed.scheme!r}")
    if not parsed.hostname:
        raise ToolError("That URL has no host")
    _is_public_host(parsed.hostname)
    raw = _get_text(url.strip(), "text/html,application/xhtml+xml,text/plain,*/*")
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL)
    if m:
        title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
    # Strip scripts/styles/tags, then collapse whitespace.
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    return {"url": url.strip(), "title": title, "text": text[:2000]}


def browser_read(url):
    """Read a public page like a browser would (plain HTTP, no JS rendering).

    Same SSRF guard and 20s timeout as web_fetch. Returns more readable
    text than web_fetch (~5000 chars) for "read this page/article" tasks.
    If the page is a near-empty JavaScript shell, say so honestly instead
    of pretending the content was read — rendering needs Playwright, which
    is not installed in this slice.
    """
    if not url or not isinstance(url, str):
        raise ToolError("browser_read needs a url")
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ToolError(f"Only http(s) URLs are allowed, not {parsed.scheme!r}")
    if not parsed.hostname:
        raise ToolError("That URL has no host")
    _is_public_host(parsed.hostname)
    raw = _get_text(url.strip(), "text/html,application/xhtml+xml,text/plain,*/*")
    title = ""
    m = re.search(r"<title[^>]*>(.*?)</title>", raw, re.IGNORECASE | re.DOTALL)
    if m:
        title = html.unescape(re.sub(r"\s+", " ", m.group(1))).strip()
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(re.sub(r"\s+", " ", text)).strip()
    if len(text) < 100:
        return {
            "url": url.strip(),
            "title": title,
            "text": text,
            "note": (
                "This page returned almost no readable text — it probably "
                "needs JavaScript rendering, which is not available in this "
                "slice (Playwright is not installed)."
            ),
        }
    return {"url": url.strip(), "title": title, "text": text[:5000]}


def run_tool(name, args, token=None, supabase=None):
    """Dispatch one planned step. Raises ToolError for unknown tools.

    `token` is the calling user's own GitHub token (when they connected
    GitHub). `supabase` is the calling user's Supabase connection as a
    dict {"token": ..., "project_ref": ...} (when they connected
    Supabase); it is only used for the Supabase read tool. Both are
    never stored in a plan or logged.
    """
    if name not in TOOLS:
        raise ToolError(
            f"Unknown tool {name!r}. Available tools: {', '.join(sorted(TOOLS))}."
        )
    if not isinstance(args, dict):
        raise ToolError(f"Tool {name} needs arguments as an object, got {type(args).__name__}")
    if name == "supabase_read_table":
        sb = supabase or {}
        return supabase_read_table(
            args.get("project_ref") or sb.get("project_ref"),
            args.get("table"),
            args.get("limit", 20),
            token=sb.get("token"),
        )
    if name == "github_list_repos":
        return github_list_repos(args.get("username"))
    if name == "github_read_file":
        return github_read_file(
            args.get("owner"), args.get("repo"), args.get("path"), args.get("ref", "main")
        )
    if name == "web_fetch":
        return web_fetch(args.get("url"))
    if name == "browser_read":
        return browser_read(args.get("url"))
    if name == "github_write_file":
        return github_write_file(
            args.get("owner"),
            args.get("repo"),
            args.get("path"),
            args.get("content"),
            args.get("message"),
            args.get("branch", "main"),
            token=token,
        )
    if name == "github_create_issue":
        return github_create_issue(
            args.get("owner"),
            args.get("repo"),
            args.get("title"),
            args.get("body", ""),
            token=token,
        )
    raise ToolError(f"Tool {name} is registered but not implemented")
