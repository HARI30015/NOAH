"""NOAH Step 2c — eval runner: prompt-variation training scores.

Runs the planner against every paraphrase in evals.py and reports how
often it produces exactly the right tool + arguments.

Usage (from backend/):
    python3 eval_runner.py            # rule-based planner, offline, no key
    python3 eval_runner.py --gemini   # Gemini planner (needs GEMINI_API_KEY)

Scoring per case:
    exact              — right tool and right arguments
    tool_ok_args_wrong — right tool, wrong/missing arguments
    failed             — wrong tool, or no plan at all

Exit code 0 when the overall exact rate is >= 80%, else 1.
"""

import argparse
import os
import re
import sys
import urllib.parse

# Use a throwaway DB so evals never touch the real local noah.db.
os.environ.setdefault("NOAH_DB", "/tmp/noah-eval.db")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from evals import EVAL_TASKS  # noqa: E402
import main  # noqa: E402

STYLES = ["direct", "polite", "vague", "casual"]


def _norm_text(s):
    return re.sub(r"\s+", " ", str(s or "").strip().strip("\"'").lower())


def _norm_url(url):
    u = str(url or "").strip().rstrip(".,)")
    if not u:
        return ""
    if not re.match(r"https?://", u, re.IGNORECASE):
        u = "https://" + u
    p = urllib.parse.urlparse(u)
    host = p.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    return f"{p.scheme.lower()}://{host}{p.path}".rstrip("/")


def _args_match(task, step):
    """True when the predicted step's args match the task ground truth."""
    want = task["args"]
    got = step.args or {}
    tool = task["tool"]
    if tool == "github_list_repos":
        return (got.get("username") or "").strip().lower() == want["username"].lower()
    if tool == "github_read_file":
        return (
            (got.get("owner") or "").strip().lower() == want["owner"].lower()
            and (got.get("repo") or "").strip().lower() == want["repo"].lower()
            and (got.get("path") or "").strip().lower() == want["path"].lower()
            and (got.get("ref") or "main").strip().lower() == want["ref"].lower()
        )
    if tool in ("web_fetch", "browser_read"):
        return _norm_url(got.get("url")) == _norm_url(want["url"])
    if tool == "github_write_file":
        ok = (
            (got.get("owner") or "").strip().lower() == want["owner"].lower()
            and (got.get("repo") or "").strip().lower() == want["repo"].lower()
            and (got.get("path") or "").strip().lower() == want["path"].lower()
            and bool((got.get("content") or "").strip())
            and bool((got.get("message") or "").strip())
        )
        must = task.get("must_contain")
        if ok and must:
            ok = must.lower().strip().rstrip(".,") in (got.get("content") or "").lower()
        return ok
    if tool == "github_create_issue":
        return (
            (got.get("owner") or "").strip().lower() == want["owner"].lower()
            and (got.get("repo") or "").strip().lower() == want["repo"].lower()
            and _norm_text(got.get("title")) == _norm_text(want["title"])
        )
    if tool == "supabase_read_table":
        ok = (got.get("table") or "").strip().lower() == want["table"].lower()
        if "limit" in want:
            try:
                ok = ok and int(got.get("limit", 20)) == int(want["limit"])
            except (TypeError, ValueError):
                ok = False
        if "project_ref" in want:
            ok = ok and (got.get("project_ref") or "").strip().lower() == want[
                "project_ref"
            ].lower()
        return ok
    if tool == "supabase_insert_row":
        return (
            (got.get("table") or "").strip().lower() == want["table"].lower()
            and got.get("row") == want["row"]
        )
    if tool == "run_code":
        # Code is compared whitespace-normalised: the plan must carry
        # the exact pasted code, newlines and indentation included.
        def _norm_code(s):
            return re.sub(r"\s+", " ", str(s or "").strip())
        return (
            (got.get("language") or "").strip().lower() == want["language"].lower()
            and _norm_code(got.get("code")) == _norm_code(want["code"])
        )
    return False


def _same_tool(got, want):
    """web_fetch and browser_read both answer 'what is on this page?'."""
    if got == want:
        return True
    return got in ("web_fetch", "browser_read") and want in ("web_fetch", "browser_read")


def _score(task, steps, note=""):
    """Score one paraphrase: exact / tool_ok_args_wrong / failed.

    Task shapes:
      single tool + args — right tool and right args in the plan.
      "steps": [...]     — every listed step must be planned (any order).
      tool None + kind   — "refusal"/"chat": the correct plan is empty
                           and the note must name what is missing ("chat"
                           for answers that belong in chat).
    """
    if "steps" in task:
        used = [False] * len(steps)
        for want in task["steps"]:
            matched = False
            for i, s in enumerate(steps):
                if used[i] or not _same_tool(s.tool, want["tool"]):
                    continue
                if _args_match(
                    {"tool": want["tool"], "args": want["args"]},
                    s,
                ):
                    used[i] = True
                    matched = True
                    break
            if not matched:
                return "failed", (
                    f"missing step {want['tool']} {want['args']}, "
                    f"planned {[(s.tool, s.args) for s in steps]}"
                )
        if len(steps) != len(task["steps"]):
            return "tool_ok_args_wrong", (
                f"planned {len(steps)} steps, expected {len(task['steps'])}"
            )
        return "exact", ""
    if task.get("tool") is None:
        want_note = (task.get("note_contains") or "").lower()
        if not steps and want_note and want_note in (note or "").lower():
            return "exact", ""
        return "failed", (
            f"steps={[s.tool for s in steps]}, note={(note or '')[:120]!r}"
        )
    if not steps:
        return "failed", "no plan"
    same_tool = [s for s in steps if _same_tool(s.tool, task["tool"])]
    if not same_tool:
        return "failed", f"planned {[s.tool for s in steps]}"
    if _args_match(task, same_tool[0]):
        return "exact", ""
    return "tool_ok_args_wrong", f"got args {same_tool[0].args}"


def run(planner, label):
    totals = {"exact": 0, "tool_ok_args_wrong": 0, "failed": 0}
    by_style = {s: {"exact": 0, "tool_ok_args_wrong": 0, "failed": 0, "n": 0} for s in STYLES}
    by_tool = {}
    failures = []
    for task in EVAL_TASKS:
        by_tool.setdefault(task.get("tool") or task.get("kind") or "multi", {"exact": 0, "n": 0})
        # Most tasks run with GitHub connected (write plans are kept and
        # scored). A task may name its own connections instead — Supabase
        # read tasks run with Supabase connected, refusal tasks without it.
        conns = set(task.get("connections", ["github"]))
        # Phase 6: a task may carry planner context (saved memories
        # and/or the last task) for recall and follow-up tasks.
        ctx = task.get("context")
        for style in STYLES:
            text = task["paraphrases"][style]
            steps, note = planner(text, conns, ctx)
            verdict, detail = _score(task, steps, note)
            totals[verdict] += 1
            by_style[style][verdict] += 1
            by_style[style]["n"] += 1
            by_tool[task.get("tool") or task.get("kind") or "multi"]["n"] += 1
            by_tool[task.get("tool") or task.get("kind") or "multi"]["exact"] += 1 if verdict == "exact" else 0
            if verdict != "exact" and len(failures) < 25:
                failures.append((task["id"], style, text, verdict, detail))
    n = sum(totals.values())
    print(f"\n=== {label} ===")
    print(f"cases: {n}  exact: {totals['exact']} ({100 * totals['exact'] / n:.1f}%)  "
          f"tool-ok-args-wrong: {totals['tool_ok_args_wrong']}  failed: {totals['failed']}")
    for style in STYLES:
        s = by_style[style]
        print(f"  {style:7s} {s['exact']:3d}/{s['n']:3d} exact ({100 * s['exact'] / s['n']:.0f}%)")
    for tool, t in sorted(by_tool.items()):
        print(f"  {tool:20s} {t['exact']:3d}/{t['n']:3d} exact ({100 * t['exact'] / t['n']:.0f}%)")
    print("  failing examples (first 25):")
    for task_id, style, text, verdict, detail in failures:
        print(f"    [{task_id} {style}] {verdict}: {text!r} -> {detail}")
    return totals["exact"] / n if n else 0.0


def main_cli():
    ap = argparse.ArgumentParser(description="NOAH planner eval runner")
    ap.add_argument("--gemini", action="store_true",
                    help="use the Gemini planner (needs GEMINI_API_KEY)")
    args = ap.parse_args()

    # Test the full plan_instruction path (planner + registry + notes), with
    # GitHub connected so write plans are kept and scored. The unconnected
    # behaviour (empty plan + "not connected" note) is covered by the bench.
    # Tasks that name their own connections (Supabase reads) override the
    # default inside run().
    rule_rate = run(
        lambda text, conns, ctx: main.plan_instruction(
            text, connections=conns, context=ctx
        ),
        "rule-based planner",
    )

    if args.gemini:
        if not os.environ.get("GEMINI_API_KEY", ""):
            print("\n--gemini asked but no GEMINI_API_KEY is set; skipping Gemini run.")
        else:
            # Eval measures planning, not connection state: pretend GitHub
            # is connected so write plans are not dropped by the registry.
            gem_rate = run(
                lambda text, conns, ctx: main.plan_instruction(
                    text, connections=conns, context=ctx
                ),
                "Gemini planner",
            )
            print(f"\nGemini exact rate: {100 * gem_rate:.1f}%")
    print(f"\nRule-based exact rate: {100 * rule_rate:.1f}% "
          f"({'PASS >=80%' if rule_rate >= 0.80 else 'BELOW 80% goal'})")
    return 0 if rule_rate >= 0.80 else 1


if __name__ == "__main__":
    sys.exit(main_cli())
