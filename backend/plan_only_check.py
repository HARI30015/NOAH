"""Plan-only benchmark check: exact plan verdicts, no tool runs, no quota."""
import os
import sys

os.environ.pop("GEMINI_API_KEY", None)
os.environ.setdefault("NOAH_DB", "/tmp/noah-mirror-eval.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)) or ".")

import main  # noqa: E402
import bench_run  # noqa: E402
from bench_tasks import BENCH_JOBS  # noqa: E402

counts = {"exact": 0, "tool_ok_args_wrong": 0, "wrong_tool": 0}
bad = []
for job in BENCH_JOBS:
    for n, text in enumerate([job["instruction"]] + job["paraphrases"]):
        steps, note = main.plan_instruction(
            text, connections=set(job.get("connections", []))
        )
        if job.get("planner_unconnected"):
            want = job["planner_unconnected"].get("note_contains", "")
            if steps or want.lower() not in (note or "").lower():
                verdict = "wrong_tool"
                bad.append((job["id"], n, text, [s.tool for s in steps], note[:80]))
            else:
                conn = set(job["planner_unconnected"].get("connections", ["github"]))
                csteps, _ = main.plan_instruction(text, connections=conn)
                verdict, detail = bench_run._score_plan(job, csteps)
                if verdict != "exact":
                    bad.append((job["id"], n, text, detail, ""))
        else:
            verdict, detail = bench_run._score_plan(job, steps)
            if verdict != "exact":
                bad.append((job["id"], n, text, detail, ""))
        if job.get("note_contains") and job["note_contains"].lower() not in (note or "").lower():
            bad.append((job["id"], n, text, f"note missing {job['note_contains']!r}", note[:80]))
        counts[verdict] += 1

print(f"Plan-only: {counts['exact']} exact, {counts['tool_ok_args_wrong']} tool-ok-args-wrong, {counts['wrong_tool']} wrong/no plan")
for b in bad:
    print("BAD", b)
sys.exit(0 if counts["exact"] == sum(counts.values()) and not bad else 1)
