"""Self-test for max_config.py. Stdlib only, no server, no network.

Run from backend/ with: .venv/bin/python test_max_config.py
Exit 0 means the configuration is complete and consistent.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import max_config

FAILURES = []


def check(name, ok, detail=""):
    if ok:
        print(f"  ok  {name}")
    else:
        print(f"FAIL  {name} {detail}")
        FAILURES.append(name)


def main():
    print("max_config self-test")

    # Every section is non-empty.
    check("system prompt non-empty", bool(max_config.NOAH_SYSTEM_PROMPT.strip()))
    check("behaviour rules non-empty", len(max_config.BEHAVIOR_RULES) > 0)
    check("loop non-empty", len(max_config.SIX_STEP_LOOP) > 0)
    check("safety rules non-empty", len(max_config.SAFETY_RULES) > 0)
    check("response format non-empty", bool(max_config.RESPONSE_FORMAT))

    # The system prompt contains the key rules (plain words, verify,
    # honest refusal, approval). Checked case-insensitively.
    prompt = max_config.NOAH_SYSTEM_PROMPT.lower()
    for phrase in (
        "plain",
        "verified",
        "never say",  # "Never say \"done\" ..." — verify before claiming done
        "honest",
        "approval",
        "password",
        "never log in as the user",
    ):
        check(f"prompt contains {phrase!r}", phrase in prompt)

    # The loop has all the named steps, in order.
    expected = [
        "understand",
        "check memory/context",
        "plan",
        "check permission",
        "execute",
        "verify",
        "report",
        "remember",
    ]
    actual = max_config.loop_step_names()
    check("loop steps in order", actual == expected, f"got {actual}")

    # Loop steps are numbered 1..n in order.
    check(
        "loop steps numbered in order",
        [s["step"] for s in max_config.SIX_STEP_LOOP]
        == list(range(1, len(max_config.SIX_STEP_LOOP) + 1)),
    )

    # Every behaviour rule has an id, a description, and a passing test.
    check(
        "every behaviour rule complete",
        all(
            r.get("id") and r.get("description") and r.get("passing_looks_like")
            for r in max_config.BEHAVIOR_RULES
        ),
    )
    check(
        "behaviour rule ids unique",
        len({r["id"] for r in max_config.BEHAVIOR_RULES})
        == len(max_config.BEHAVIOR_RULES),
    )

    # Helpers work and keep the response format.
    out = max_config.format_answer(
        "Try the rule planner first.",
        verified=["Chat history loads."],
        unverified=["Live Gemini reply."],
    )
    check("format_answer has recommendation", "Try the rule planner first." in out)
    check("format_answer has verified split", "Verified:" in out and "Not verified yet:" in out)
    check("planner rules non-empty", bool(max_config.planner_prompt_rules().strip()))
    check("chat prompt helper matches", max_config.chat_system_prompt() == max_config.NOAH_SYSTEM_PROMPT)

    print()
    if FAILURES:
        print(f"{len(FAILURES)} failure(s): {', '.join(FAILURES)}")
        return 1
    print("All checks passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
