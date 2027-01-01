"""Phase 10 — live-browser pass (2026-12-27).

Run: .venv/bin/python test_phase10_browser.py
Drives the real chat.html + index.html in headless Firefox against a
local uvicorn (throwaway SQLite DB in /tmp, never the live
DATABASE_URL, no push, no Render). Exit 0 only when every check
passes. Needs the Playwright browsers installed (firefox-1589).

Covers what the HTTP checks cannot: the beta feedback box actually
renders on the chat page, sends feedback through the page's own
JavaScript, and shows the thanks message — and the landing page's
Beta nav link really scrolls to the beta section.
"""

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
TMP = "/tmp"
LOCAL_DB = os.path.join(TMP, "noah-phase10-browser.db")
PORT = 18753
BASE = f"http://127.0.0.1:{PORT}"

CHECKS = []


def check(name, ok, detail=""):
    CHECKS.append((name, bool(ok), detail))
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail and not ok else ""))


def http_get(url, timeout=20):
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status
    except Exception:
        return 0


def wait_up(proc, timeout=25):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            return False
        if http_get(BASE + "/health") == 200:
            return True
        time.sleep(0.3)
    return False


if os.path.exists(LOCAL_DB):
    os.remove(LOCAL_DB)
env = {k: v for k, v in os.environ.items()
       if k not in ("NOAH_DISABLE_RATE_LIMIT", "DATABASE_URL",
                    "GEMINI_API_KEY", "NOAH_JWT_SECRET")}
env["NOAH_DB"] = LOCAL_DB
server = subprocess.Popen(
    [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1",
     "--port", str(PORT)],
    cwd=BACKEND_DIR, env=env,
    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
)
try:
    if not wait_up(server):
        check("local server up", False, "uvicorn did not answer /health")
        raise SystemExit(1)

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        page.goto(BASE + "/chat.html")
        page.wait_for_selector("#email")

        # Sign up in the page, the way a beta user would.
        page.fill("#email", "beta-browser@test.local")
        page.fill("#password", "hunter2-hunter2")
        page.click("#signupBtn")
        page.wait_for_selector("#chatBox:not(.hidden)", timeout=10000)
        check("B1 sign-up in the browser lands on the chat page",
              page.is_visible("#chatBox"))

        # The feedback box is there, with kind + text + send.
        check("B2 feedback box renders with kind, text and send",
              page.is_visible("#feedbackBox")
              and page.is_visible("#feedbackKind")
              and page.is_visible("#feedbackText"))
        page.fill("#feedbackText", "the beta box works from the browser")
        page.select_option("#feedbackKind", "praise")
        page.click("#feedbackBox button")
        page.wait_for_function(
            "document.getElementById('feedbackStatus').textContent"
            ".includes('Thanks')",
            timeout=10000,
        )
        check("B3 sending feedback shows the thanks message",
              "Thanks" in page.inner_text("#feedbackStatus"))
        check("B4 the box clears after sending",
              page.input_value("#feedbackText") == "")

        # Landing page: the Beta nav link reaches the beta section.
        page.goto(BASE + "/")
        page.wait_for_selector(".nav a[href='#beta']")
        page.click(".nav a[href='#beta']")
        page.wait_for_timeout(800)
        box = page.query_selector("#beta").bounding_box()
        check("B5 Beta nav link scrolls the beta section into view",
              box is not None and box["y"] < 900,
              f"y={box['y'] if box else None}")
        check("B6 beta section names the daily limits",
              "100 chats" in page.inner_text("#beta")
              and "50 task runs" in page.inner_text("#beta"))
        browser.close()
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()

failed = [n for n, ok, _ in CHECKS if not ok]
print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} Phase 10 browser checks passed")
if failed:
    print("FAILED:", ", ".join(failed))
sys.exit(1 if failed else 0)
