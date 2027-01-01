"""NOAH benchmark runner — compare NOAH against the manual work MAX does.

Runs every job in bench_tasks.py (base instruction + 2 paraphrases = 3 ways)
through the REAL planner (main.plan_instruction) and the REAL tools
(tools.run_tool + main._verify_step, with the same approval gate as
/tasks/run), then scores each case against the expected tool/args/outcome.

Usage (from backend/):
    python3 bench_run.py            # rule-based planner, offline, no key
    python3 bench_run.py --gemini   # Gemini planner (needs GEMINI_API_KEY)

Planner modes: rule mode is the DEFAULT and pops GEMINI_API_KEY from the
environment before importing main, so a stray key in the shell cannot
silently switch the test to the Gemini planner. --gemini keeps the key.

Connections: the planner is called with connections=set() (nothing
connected) for every job — that is the honest unconnected state — unless
a job names its own connections (Supabase read jobs plan with Supabase
connected). Write jobs get an extra probe with connections={"github"} so
the approval/token gates can be tested without a real token; Supabase
read jobs get the same treatment with connections={"supabase"} and a
'Connect Supabase first' probe.

Live tool calls are cached inside one run (same tool+args runs once), so
the shared GitHub unauthenticated rate limit (60/hr) is not blown by the
75 cases. No GitHub token is used and no real writes are ever attempted.

Scoring notes:
- web_fetch and browser_read are interchangeable for "what is on this
  page?" jobs, so the scorer accepts either for fetch jobs.
- Two-step jobs are scored order-insensitively: independent steps may run
  in either order; what matters is the right tools with the right args.
- A case passes only when the plan is exact AND the run outcome matches
  the job's expected outcome (or, for write jobs, the gate probes pass).

Exit code 0 when the overall pass rate is >= 80%, else 1.
"""

import argparse
import json
import os
import sys

# Throwaway DB so the bench never touches the real local noah.db.
os.environ.setdefault("NOAH_DB", "/tmp/noah-bench.db")

# Decide the planner mode BEFORE importing main.
_parser = argparse.ArgumentParser()
_parser.add_argument("--gemini", action="store_true", help="use the Gemini planner (needs GEMINI_API_KEY)")
_opts, _ = _parser.parse_known_args()
USE_GEMINI = _opts.gemini
if not USE_GEMINI:
    os.environ.pop("GEMINI_API_KEY", None)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from bench_tasks import BENCH_JOBS  # noqa: E402
import main  # noqa: E402
from tools import ToolError, run_tool  # noqa: E402

_CACHE = {}

# web_fetch and browser_read both answer "what is on this page?".
FETCH_TOOLS = {"web_fetch", "browser_read"}


def _cached_run_tool(tool, args, token=None, supabase=None):
    """Run a read tool once per unique (tool, args) inside this run."""
    key = json.dumps({"tool": tool, "args": args, "supabase": bool(supabase)}, sort_keys=True)
    if key in _CACHE:
        return _CACHE[key]
    try:
        result = run_tool(tool, args, token=token, supabase=supabase)
        out = (result, None)
    except ToolError as e:
        out = (None, str(e))
    except Exception as e:  # noqa: BLE001 - one bad step must not kill the bench
        out = (None, f"Unexpected error: {e}")
    _CACHE[key] = out
    return out


def _same_tool(got, want):
    """Fetch tools are interchangeable; everything else must match exactly."""
    if got == want:
        return True
    return got in FETCH_TOOLS and want in FETCH_TOOLS


def _args_subset(expected, actual):
    """True when every expected arg equals the actual arg (case-insensitive
    for usernames; URLs compared after stripping trailing slashes)."""
    if expected is None:
        return True
    for key, want in expected.items():
        got = (actual or {}).get(key)
        if got is None:
            return False
        if isinstance(want, str) and isinstance(got, str):
            if key in ("username", "owner", "repo"):
                if want.lower() != got.lower():
                    return False
            elif key == "url":
                if want.rstrip("/").lower() != got.rstrip("/").lower():
                    return False
            elif want != got:
                return False
        elif want != got:
            return False
    return True


def _score_plan(job, steps):
    """Returns (plan_verdict, detail). Two-step jobs are order-insensitive."""
    expected = job["expected_tool"]
    if expected is None:
        if not steps:
            return "exact", "no plan, as expected"
        return "wrong_tool", f"planned {[s.tool for s in steps]}, expected no plan"
    want_tools = expected if isinstance(expected, list) else [expected]
    want_args = job["expected_args"]
    want_args = want_args if isinstance(want_args, list) else [want_args]
    got_tools = [s.tool for s in steps]
    if len(got_tools) != len(want_tools):
        if got_tools and any(_same_tool(g, w) for g in got_tools for w in want_tools):
            return "tool_ok_args_wrong", f"tools {got_tools}, expected {want_tools}"
        return "wrong_tool", f"tools {got_tools}, expected {want_tools}"
    # Match each wanted tool to a distinct planned step (any order).
    used = [False] * len(steps)
    for want_tool, want_arg in zip(want_tools, want_args):
        matched = False
        for i, step in enumerate(steps):
            if used[i] or not _same_tool(step.tool, want_tool):
                continue
            if _args_subset(want_arg, step.args):
                used[i] = True
                matched = True
                break
        if not matched:
            if any(_same_tool(s.tool, want_tool) for s in steps):
                return "tool_ok_args_wrong", f"{want_tool} args wrong: {[s.args for s in steps]}, expected subset {want_arg}"
            return "wrong_tool", f"tools {got_tools}, expected {want_tools}"
    return "exact", f"tools {got_tools} with matching args"


def _check_expect(job, step_results):
    """Check executed step results against job['expect']. Returns (ok, detail)."""
    expect = job["expect"]
    if expect.get("empty_plan"):
        return True, "no plan, as expected"
    if expect.get("refused_without_approval") or expect.get("failed_no_token"):
        return True, "checked in the write-gate probe (see below)"
    if expect.get("error_contains"):
        # A job whose run must fail cleanly with a named error (bad
        # Supabase project ref): every step must fail with that text.
        for step in step_results:
            if step["verdict"] == "failed" and expect["error_contains"] in step["reason"]:
                return True, f"failed cleanly: {step['reason'][:100]}"
        return False, (
            f"expected a failure containing {expect['error_contains']!r}, got "
            f"{[(s['verdict'], s['reason'][:60]) for s in step_results]}"
        )
    if expect.get("run_fails_clean"):
        for step in step_results:
            if step["verdict"] == "failed" and (
                "Not found" in step["reason"] or "404" in step["reason"]
            ):
                return True, f"failed cleanly: {step['reason'][:100]}"
        return False, f"expected a clean 'not found' failure, got {[(s['verdict'], s['reason'][:60]) for s in step_results]}"
    results = [s["result"] for s in step_results if s["ran"] and s["result"] is not None]
    if "repos_include" in expect or "count" in expect:
        lists = [r for r in results if isinstance(r, list)]
        if not lists:
            return False, "no repo list came back"
        names = [r.get("name") for r in lists[0]]
        if "count" in expect and len(names) != expect["count"]:
            return False, f"listed {len(names)} repos, expected {expect['count']}"
        missing = [n for n in expect.get("repos_include", []) if n not in names]
        if missing:
            return False, f"repo list missing {missing}"
    if "content_equals" in expect or "content_contains" in expect:
        texts = [r.get("content", "") for r in results if isinstance(r, dict) and "content" in r]
        if not texts:
            return False, "no file content came back"
        if "content_equals" in expect and texts[0] != expect["content_equals"]:
            return False, f"content was {texts[0][:80]!r}, expected {expect['content_equals'][:80]!r}"
        if "content_contains" in expect and expect["content_contains"] not in texts[0]:
            return False, f"content did not contain {expect['content_contains']!r}"
    if "title" in expect:
        titles = [r.get("title", "") for r in results if isinstance(r, dict) and "title" in r]
        if not titles:
            return False, "no page title came back"
        if titles[0] != expect["title"]:
            return False, f"title was {titles[0]!r}, expected {expect['title']!r}"
    if "text_contains" in expect:
        # Rendered-page jobs: the title is in the static shell too,
        # so only the rendered body text proves the render happened.
        texts = [r.get("text", "") for r in results if isinstance(r, dict) and "text" in r]
        if not texts:
            return False, "no page text came back"
        if expect["text_contains"] not in texts[0]:
            return False, f"text did not contain {expect['text_contains']!r}"
    if "titles" in expect:
        # Multi-page research jobs: every expected title must come back
        # from some fetched page (order-insensitive).
        titles = [r.get("title", "") for r in results if isinstance(r, dict) and "title" in r]
        missing = [t for t in expect["titles"] if t not in titles]
        if missing:
            return False, f"titles missing {missing}, got {titles}"
    if "stdout_contains" in expect:
        # Code-run jobs: the sandbox result must carry the expected output.
        outs = [r.get("stdout", "") for r in results if isinstance(r, dict) and "stdout" in r]
        if not outs:
            return False, "no code output came back"
        if expect["stdout_contains"] not in outs[0]:
            return False, f"stdout was {outs[0][:80]!r}, expected it to contain {expect['stdout_contains']!r}"
    if any(s["verdict"] == "failed" for s in step_results):
        return False, f"a step failed: {[(s['tool'], s['reason'][:80]) for s in step_results if s['verdict'] == 'failed']}"
    return True, "outcome matches the reference"


def _run_steps(steps, approved_steps, supabase=None):
    """Mirror /tasks/run's gate + verify, in-process, no DB save."""
    out = []
    for i, step in enumerate(steps):
        approved = i in (approved_steps or [])
        if (step.needs_approval or main._is_write_tool(step.tool)) and not approved:
            out.append({"tool": step.tool, "ran": False, "result": None,
                        "verdict": "refused", "reason": "Step needs approval and was not approved."})
            continue
        result, error = _cached_run_tool(step.tool, step.args or {}, token=None, supabase=supabase)
        verdict, reason = main._verify_step(step, True, result, error, github_token=None)
        if error is not None:
            reason = error
        out.append({"tool": step.tool, "ran": True, "result": result if error is None else None,
                    "verdict": verdict, "reason": reason})
    return out


def _probe_no_token(job, steps, phrase):
    """Read jobs that need a connection: with no token saved, every step
    must fail cleanly with the 'Connect ... first' message (Supabase
    read probe; write jobs use _probe_write_gates instead)."""
    probe = _run_steps(steps, approved_steps=list(range(len(steps))))
    bad = [s for s in probe if s["tool"] == job["expected_tool"]]
    if not bad or not all(
        s["verdict"] == "failed" and phrase in s["reason"] for s in bad
    ):
        return False, (
            f"expected {phrase!r} failure: "
            f"{[(s['tool'], s['verdict'], s['reason'][:60]) for s in probe]}"
        )
    return True, f"{phrase!r} when run without a saved connection"


def _probe_write_gates(job, steps):
    """Write jobs: probe 1 = no approval -> refused; probe 2 = approved but
    no token -> clean 'Connect ... first'. Returns (ok, detail)."""
    probe1 = _run_steps(steps, approved_steps=[])
    write_steps = [s for s in probe1 if main._is_write_tool(s["tool"])]
    if not write_steps or not all(s["verdict"] == "refused" and not s["ran"] for s in write_steps):
        return False, f"write not refused without approval: {[(s['tool'], s['verdict']) for s in probe1]}"
    probe2 = _run_steps(steps, approved_steps=list(range(len(steps))))
    bad = [s for s in probe2 if main._is_write_tool(s["tool"])]
    # Phase 5: a Supabase insert fails with its own connect message.
    phrase = (
        "Connect Supabase first"
        if any(s["tool"].startswith("supabase_") for s in bad)
        else "Connect GitHub first"
    )
    if not bad or not all(
        s["verdict"] == "failed" and phrase in s["reason"] for s in bad
    ):
        return False, f"approved write did not fail cleanly: {[(s['tool'], s['verdict'], s['reason'][:60]) for s in probe2]}"
    return True, f"refused without approval; {phrase!r} when approved"


def run_bench():
    total = passed = 0
    failures = []
    plan_counts = {"exact": 0, "tool_ok_args_wrong": 0, "wrong_tool": 0}
    for job in BENCH_JOBS:
        for n, text in enumerate([job["instruction"]] + job["paraphrases"]):
            total += 1
            # Most jobs run with nothing connected (the honest unconnected
            # state). A job may name the connections it needs instead —
            # Supabase read jobs plan with Supabase connected.
            steps, note = main.plan_instruction(
                text, connections=set(job.get("connections", []))
            )
            run_ok, run_detail = True, "no run needed"
            if job.get("planner_unconnected"):
                # Write job, nothing connected: the planner must return an
                # empty plan + a 'not connected' note. The gates are then
                # probed with a connected plan.
                want_note = job["planner_unconnected"].get("note_contains", "")
                if steps or want_note.lower() not in (note or "").lower():
                    plan_verdict = "wrong_tool"
                    plan_detail = f"tools {[s.tool for s in steps]}, note {note[:80]!r}"
                    run_ok, run_detail = False, "planner did not refuse cleanly when unconnected"
                else:
                    plan_verdict, plan_detail = "exact", "empty plan + 'not connected' note, as expected"
                    conn_names = set(
                        job["planner_unconnected"].get("connections", ["github"])
                    )
                    conn_steps, _conn_note = main.plan_instruction(text, connections=conn_names)
                    c_verdict, c_detail = _score_plan(job, conn_steps)
                    if c_verdict != "exact":
                        run_ok, run_detail = False, f"connected plan wrong: {c_detail}"
                    elif any(main._is_write_tool(s.tool) for s in conn_steps):
                        run_ok, run_detail = _probe_write_gates(job, conn_steps)
                    else:
                        # Read job needing a connection (Supabase): with no
                        # token saved, the run must fail with
                        # 'Connect Supabase first'.
                        run_ok, run_detail = _probe_no_token(
                            job, conn_steps, "Connect Supabase first"
                        )
            else:
                plan_verdict, plan_detail = _score_plan(job, steps)
                if steps:
                    # Code-run jobs are approval-gated: the bench runs
                    # them with the step approved (the gate itself is
                    # covered by the write-gate probes and evals_hard).
                    approved = (
                        list(range(len(steps))) if job.get("approved_run") else []
                    )
                    step_results = _run_steps(
                        steps, approved_steps=approved, supabase=job.get("supabase")
                    )
                    run_ok, run_detail = _check_expect(job, step_results)
            # Some jobs also require the plan note to say the right thing
            # (e.g. "Supabase" for a missing data tool, "chat" for an
            # answer that belongs in chat).
            if job.get("note_contains") and job["note_contains"].lower() not in (note or "").lower():
                run_ok, run_detail = False, (
                    f"note did not contain {job['note_contains']!r}: {note[:120]!r}"
                )
            plan_counts[plan_verdict] += 1
            if plan_verdict == "exact" and run_ok:
                passed += 1
            else:
                failures.append({
                    "job": job["id"], "n": n, "text": text,
                    "plan": plan_verdict, "plan_detail": plan_detail,
                    "run_ok": run_ok, "run_detail": run_detail,
                })
    return total, passed, failures, plan_counts


def main_cli():
    total, passed, failures, plan_counts = run_bench()
    print(f"\nNOAH benchmark — {'Gemini' if USE_GEMINI else 'rule'} planner")
    print(f"Cases: {total} ({len(BENCH_JOBS)} jobs x 3 phrasings)")
    print(f"Plan: {plan_counts['exact']} exact, {plan_counts['tool_ok_args_wrong']} tool-ok-args-wrong, {plan_counts['wrong_tool']} wrong/no plan")
    print(f"PASS: {passed}/{total} = {100.0 * passed / total:.1f}%")
    if failures:
        print("\nFailing cases:")
        for f in failures:
            print(f"  - {f['job']} #{f['n']} {f['text']!r}")
            print(f"    plan={f['plan']} ({f['plan_detail']}) | run_ok={f['run_ok']} ({f['run_detail']})")
    return 0 if total and passed / total >= 0.8 else 1


if __name__ == "__main__":
    raise SystemExit(main_cli())
