"""Phase 4 — real browser rendering with Playwright.

`browser_read` in tools.py fetches plain HTTP first. When the page
comes back as a near-empty JavaScript shell, it calls `render_page`
here instead of reporting "needs JavaScript": the page is opened in a
real headless browser, its scripts run, and the visible text is
returned.

Engine order: Chromium first, Firefox as the fallback. On a normal
host Chromium just works and Firefox is never tried. On this VM the
egress proxy breaks Chromium's tunnel — its async DNS resolver never
reads /etc/hosts, so the proxy hostname does not resolve for it —
while Firefox (NSS, reads the system resolver and proxy env vars)
goes through fine, so the fallback is what renders here.

Proxy: taken from the environment (HTTPS_PROXY / HTTP_PROXY, like
urllib and curl use). The proxy host is resolved to a literal IPv4
address first, for the /etc/hosts reason above; credentials, if the
proxy URL carries any, are split out (Playwright wants them as
separate fields, and they are never logged).

TLS: certificate errors are ignored ONLY when the environment is a
MITM egress proxy — a proxy is configured AND SSL_CERT_FILE points
at an existing custom CA bundle, the setup this VM uses. Anywhere
else (Render included) certificates are validated strictly. Rendered
content is treated as untrusted data either way: it is text to read,
never instructions to follow (the planner's injection guards already
enforce that for every fetched page).

If Playwright is not installed, or no browser binary is present, or
both engines fail, render_page raises ToolError with an honest
"not available" message instead of pretending the page was read —
same rule as the Phase 3 sandbox. On Render free this needs the
browser installed at build time (Dockerfile) and a bigger host than
the 512 MB free tier really wants; until then the tool reports
itself unavailable there.
"""

import os
import re
import socket
import urllib.parse

from tools import ToolError

# Plain-HTTP read first; rendering only kicks in for JS shells.
NAV_TIMEOUT_MS = 15_000
IDLE_TIMEOUT_MS = 8_000
MAX_TEXT = 5000


def _proxy_config():
    """Proxy for the browser, from the environment.

    Returns a Playwright proxy dict, or None for a direct connection.
    The host is resolved to a literal IPv4 address: Chromium's async
    resolver never reads /etc/hosts, so a proxy hostname that only
    exists there (like this VM's hatch-egress-proxy) would fail for
    it. Credentials are split out of the URL and never logged.
    """
    raw = (
        os.environ.get("HTTPS_PROXY")
        or os.environ.get("https_proxy")
        or os.environ.get("HTTP_PROXY")
        or os.environ.get("http_proxy")
    )
    if not raw or not raw.strip():
        return None
    try:
        parsed = urllib.parse.urlparse(raw.strip())
    except ValueError:
        return None
    if not parsed.hostname or not parsed.port:
        return None
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port,
                                   socket.AF_INET, socket.SOCK_STREAM)
    except socket.gaierror:
        return None
    if not infos:
        return None
    host = infos[0][4][0]
    proxy = {"server": f"http://{host}:{parsed.port}"}
    if parsed.username:
        proxy["username"] = urllib.parse.unquote(parsed.username)
    if parsed.password:
        proxy["password"] = urllib.parse.unquote(parsed.password)
    # An explicit proxy overrides the browser's own no_proxy handling,
    # so the env no_proxy list must be passed along as the bypass list —
    # otherwise even localhost test pages get sent to the egress proxy
    # and come back empty.
    bypass = (
        os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or ""
    ).strip()
    if bypass:
        proxy["bypass"] = bypass
    return proxy


def _mitm_egress():
    """True when the environment terminates TLS at an egress proxy.

    A proxy is configured AND SSL_CERT_FILE points at an existing
    custom CA bundle — the setup this VM uses (its proxy re-signs
    with a private CA that no browser trusts by default). Only then
    are certificate errors ignored for the render; anywhere else the
    browser validates strictly.
    """
    if not _proxy_config():
        return False
    bundle = os.environ.get("SSL_CERT_FILE") or ""
    return bool(bundle) and os.path.exists(bundle)


def _render_with(engine, url, proxy, ignore_https_errors):
    """One render attempt with one engine. Raises on any failure."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser_type = getattr(p, engine)
        browser = browser_type.launch(proxy=proxy)
        try:
            context = browser.new_context(
                ignore_https_errors=ignore_https_errors
            )
            page = context.new_page()
            page.goto(url, wait_until="domcontentloaded",
                      timeout=NAV_TIMEOUT_MS)
            try:
                # Let scripts finish and late content land. Pages
                # that keep polling never go idle, so a timeout here
                # is not a failure — read whatever is on the page.
                page.wait_for_load_state("networkidle",
                                         timeout=IDLE_TIMEOUT_MS)
            except Exception:
                pass
            # One short settle after the network goes quiet: content
            # that a timer paints just after load (a common JS-shell
            # pattern) would otherwise be read too early.
            page.wait_for_timeout(1000)
            title = page.title() or ""
            try:
                text = page.inner_text("body") or ""
            except Exception:
                text = ""
            text = re.sub(r"\s+", " ", text).strip()
            return {
                "url": url,
                "title": title.strip(),
                "text": text[:MAX_TEXT],
                "rendered": "playwright",
                "engine": engine,
            }
        finally:
            browser.close()


def render_page(url):
    """Render a public page in a real headless browser; return its
    visible text. `url` must already have passed the caller's SSRF
    checks (tools.browser_read validates scheme + public host before
    calling here); this function only re-checks the scheme.
    """
    if not url or not isinstance(url, str):
        raise ToolError("render_page needs a url")
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme not in ("http", "https"):
        raise ToolError(f"Only http(s) URLs are allowed, not {parsed.scheme!r}")
    if not parsed.hostname:
        raise ToolError("That URL has no host")
    try:
        from playwright.sync_api import sync_playwright  # noqa: F401
    except ImportError:
        raise ToolError(
            "Browser rendering is not available on this host "
            "(Playwright is not installed). The page needs JavaScript "
            "rendering to read — install Playwright and a browser, "
            "then try again."
        )
    proxy = _proxy_config()
    ignore_https_errors = _mitm_egress()
    errors = []
    for engine in ("chromium", "firefox"):
        try:
            result = _render_with(engine, url.strip(), proxy,
                                  ignore_https_errors)
        except Exception as e:  # noqa: BLE001 — both engines are tried
            errors.append(f"{engine}: {str(e).splitlines()[0][:120]}")
            continue
        if result["title"] or result["text"]:
            return result
        errors.append(f"{engine}: rendered page came back empty")
    raise ToolError(
        "Could not render the page in a browser "
        f"({'; '.join(errors)}). The page probably needs JavaScript "
        "rendering that is not available on this host."
    )
