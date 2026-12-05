"""NOAH Step 2a tools — read-only, server-side, no auth, no secrets.

Every tool here is read-only and runs with a 20-second timeout. There are
no write tools in this slice, and no GitHub token is used or stored anywhere.

Tools:
  github_list_repos  - list a user's public GitHub repos (public API)
  github_read_file   - read one file from a public GitHub repo (public API)
  web_fetch          - fetch a public URL, return title + first ~2000 chars

web_fetch blocks non-http(s) URLs and private/local addresses (SSRF guard):
the hostname is resolved and any private, loopback, link-local, or
reserved IP is refused before the request is made.
"""

import html
import ipaddress
import json
import re
import socket
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 20
MAX_BODY = 200_000  # bytes read from a fetched page, at most
USER_AGENT = "NOAH/2a (read-only task tools)"

TOOLS = {
    "github_list_repos": {
        "description": "List a GitHub user's public repositories.",
        "args": {"username": "GitHub username, e.g. HARI30015"},
        "read_only": True,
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
    },
    "web_fetch": {
        "description": "Fetch a public web page; returns its title and text.",
        "args": {"url": "public http(s) URL"},
        "read_only": True,
    },
}


class ToolError(Exception):
    """A tool ran but could not produce a result (bad args, 404, timeout…)."""


def _get_json(url):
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
            raise ToolError("GitHub rate limit reached (403). Try again later.")
        raise ToolError(f"GitHub returned HTTP {e.code}")
    except urllib.error.URLError as e:
        raise ToolError(f"Network error: {e.reason}")
    except TimeoutError:
        raise ToolError("Timed out after 20 seconds")


def _get_text(url, accept):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return resp.read(MAX_BODY).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ToolError(f"Not found (404): {url}")
        raise ToolError(f"HTTP {e.code} fetching {url}")
    except urllib.error.URLError as e:
        raise ToolError(f"Network error: {e.reason}")
    except TimeoutError:
        raise ToolError("Timed out after 20 seconds")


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
    url = (
        "https://api.github.com/repos/"
        f"{urllib.parse.quote(owner)}/{urllib.parse.quote(repo)}/contents/"
        f"{urllib.parse.quote(path)}?ref={urllib.parse.quote(ref)}"
    )
    text = _get_text(url, "application/vnd.github.raw")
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


def run_tool(name, args):
    """Dispatch one planned step. Raises ToolError for unknown tools."""
    if name not in TOOLS:
        raise ToolError(
            f"Unknown tool {name!r}. Available tools: {', '.join(sorted(TOOLS))}. "
            "This slice has read-only tools only — no write tools exist yet."
        )
    if not isinstance(args, dict):
        raise ToolError(f"Tool {name} needs arguments as an object, got {type(args).__name__}")
    if name == "github_list_repos":
        return github_list_repos(args.get("username"))
    if name == "github_read_file":
        return github_read_file(
            args.get("owner"), args.get("repo"), args.get("path"), args.get("ref", "main")
        )
    if name == "web_fetch":
        return web_fetch(args.get("url"))
    raise ToolError(f"Tool {name} is registered but not implemented")
