"""Phase 9 — live-browser pass (2026-12-26).

Run: .venv/bin/python test_phase9_browser.py
Drives the real chat.html + index.html in headless Firefox against a
local uvicorn (throwaway SQLite DB in /tmp, never the live
DATABASE_URL, no push, no Render). Exit 0 only when every check
passes. Needs the Playwright browsers installed (firefox-1589).

Covers what the HTTP checks cannot: the page actually renders, the
memories panel updates from chat, forgetting one key leaves the
others, and the per-step approval checkbox really gates the run —
unticked the sandboxed run is refused, ticked it runs and prints 5.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

BACKEND_DIR = os.path.dirname(os.path.abspath(__file__))
TMP = "/tmp"
LOCAL_DB = os.path.join(TMP, "noah-phase9-browser.db")
PORT = 18752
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

        # Sign up a throwaway user.
        page.fill("#email", "phase9browser@test.local")
        page.fill("#password", "hunter2-hunter2")
        page.click("#signupBtn")
        page.wait_for_selector("#chatBox:not(.hidden)", timeout=10000)
        check("B1 signup lands in the chat", True)

        # Memories panel starts empty.
        page.wait_for_selector("#memOut")
        check("B2 memories panel starts empty",
              "Nothing saved yet" in page.inner_text("#memOut"),
              page.inner_text("#memOut")[:120])

        # Remember one fact in chat; the panel picks it up.
        page.fill("#msg", "remember my name is Hari")
        page.click("#sendBtn")
        page.wait_for_function(
            "document.querySelector('#chat').innerText.includes('Hari')",
            timeout=10000)
        page.wait_for_function(
            "document.querySelector('#memOut').innerText.includes('Name: Hari')",
            timeout=10000)
        check("B3 chat remember shows in the memories panel", True)

        # Multi-fact remember; panel lists all three.
        page.fill("#msg", "remember my college is Vardhaman and my aim company is Google")
        page.click("#sendBtn")
        page.wait_for_function(
            "document.querySelector('#memOut').innerText.includes('College: Vardhaman')",
            timeout=10000)
        page.wait_for_function(
            "document.querySelector('#memOut').innerText.includes('Aim company: Google')",
            timeout=10000)
        check("B4 multi-fact remember lists every fact", True)

        # Forget one key; the others stay.
        rows = page.query_selector_all("#memOut .mem-row")
        forgot = False
        for row in rows:
            if "College: Vardhaman" in row.inner_text():
                row.query_selector("button").click()
                forgot = True
                break
        check("B5 college row has a Forget button", forgot)
        if forgot:
            page.wait_for_function(
                "!document.querySelector('#memOut').innerText.includes('College: Vardhaman')",
                timeout=10000)
            _mem = page.inner_text("#memOut")
            check("B6 forgetting college leaves name + aim company",
                  "Name: Hari" in _mem and "Aim company: Google" in _mem, _mem[:200])

        # A read-only plan has no approval checkbox; it runs at once.
        page.fill("#taskInput", "list my repos")
        page.click("text=Make a plan")
        page.wait_for_function(
            "document.querySelector('#planOut').innerText.includes('github_list_repos')",
            timeout=10000)
        check("B7 read-only plan has no approval checkbox",
              page.query_selector(
                  '#planOut input[type="checkbox"]') is None)
        page.click("#runBtn")
        page.wait_for_function(
            "document.querySelector('#taskOut').innerText.includes('done')",
            timeout=30000)
        check("B8 read-only plan runs and reports done", True)

        # A sandboxed run is WRITE: one checkbox, unticked it refuses.
        page.fill("#taskInput", "run this code\n```python\nprint(5)\n```")
        page.click("text=Make a plan")
        page.wait_for_function(
            "document.querySelector('#planOut').innerText.includes('run_code')",
            timeout=10000)
        boxes = page.query_selector_all('#planOut input[type="checkbox"]')
        check("B9 run_code plan shows exactly one approval checkbox",
              len(boxes) == 1, f"found {len(boxes)}")
        page.click("#runBtn")
        page.wait_for_function(
            "document.querySelector('#taskOut').innerText.includes('refused')",
            timeout=10000)
        check("B10 unticked run is refused, not run",
              "refused" in page.inner_text("#taskOut"),
              page.inner_text("#taskOut")[:200])

        # Tick it and run: the sandbox prints 5, verdict done.
        page.fill("#taskInput", "run this code\n```python\nprint(5)\n```")
        page.click("text=Make a plan")
        page.wait_for_selector('#planOut input[type="checkbox"]', timeout=10000)
        page.check('#planOut input[type="checkbox"]')
        page.click("#runBtn")
        page.wait_for_function(
            "document.querySelector('#taskOut').innerText.includes('done')",
            timeout=30000)
        _out = page.inner_text("#taskOut")
        check("B11 ticked run executes in the sandbox and prints 5",
              "5" in _out and "done" in _out, _out[:300])

        # The execution log lists the task with its verdict. The step
        # lines live inside a closed <details>, so expand it first —
        # innerText only sees rendered text.
        page.click("#logOut summary")
        page.wait_for_function(
            "document.querySelector('#logOut').innerText.includes('run_code')",
            timeout=10000)
        check("B12 execution log shows the run with its verdict", True)

        # Landing page: the nav anchors are real sections, and the
        # prompt panel takes a logged-in user to the chat page. The
        # fixed hero shell fades out while the sections are in view,
        # so scroll back to the top before using the prompt panel —
        # that is also what a real reader does.
        page.goto(BASE + "/")
        page.wait_for_selector("#capabilities")
        page.evaluate("document.querySelector('#capabilities').scrollIntoView()")
        page.wait_for_function(
            "document.querySelector('.shell').classList.contains('gone')",
            timeout=10000)
        check("B13 landing page has a real Capabilities section",
              page.is_visible("#capabilities"))
        check("B13b hero shell fades out while sections are in view", True)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_function(
            "!(document.querySelector('.shell').classList.contains('gone'))",
            timeout=10000)
        page.fill("#prompt", "what is 2 plus 2")
        page.click(".send")
        page.wait_for_url(BASE + "/chat.html", timeout=15000)
        page.wait_for_function(
            "document.querySelector('#chat').innerText.includes('2 plus 2')",
            timeout=10000)
        check("B14 landing prompt sends and lands on the chat page", True)

        browser.close()
finally:
    server.terminate()
    try:
        server.wait(timeout=10)
    except subprocess.TimeoutExpired:
        server.kill()

failed = [n for n, ok, _ in CHECKS if not ok]
print(f"\n{len(CHECKS) - len(failed)}/{len(CHECKS)} Phase 9 browser checks passed")
if failed:
    print("FAILED:", ", ".join(failed))
sys.exit(1 if failed else 0)
