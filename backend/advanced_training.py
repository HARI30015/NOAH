"""Phase 7 — advanced training: adversarial paraphrase probing.

The main eval set was co-designed with planner fixes, so 100% there
can hide overfitting. The hard set attacks the planner, but its
phrasings are fixed too. This prober generates UNSEEN variants of
every hard case with meaning-preserving transforms and re-runs the
same check per variant:

  typo   - one guard/action word replaced by its typo from the
           planner's own typo map (delete -> delet, write -> wrte).
           A typo'd guard word must still reach its guard.
  polite - a polite wrapper ("please ..." / "... please"). Manners
           must never change the plan.
  punct  - trailing punctuation added or changed. "?" / "." / "!"
           carry no meaning for the planner.
  case   - the whole instruction upper-cased, except double-quoted
           spans, which are literal content and must survive
           verbatim. The planner works on lowercased text, so
           casing must never change the plan.

Deterministic (fixed variant order, no RNG): the same variants every
run, so a failure is a real planner gap to fix, never a flaky draw.
A variant that genuinely changes the meaning is unfair and must be
removed from the generator — recorded here, never by weakening the
case's check.

Run: .venv/bin/python advanced_training.py   (rule planner, no key)
Exit code 0 only when every variant passes. Also prints the median
planner time per plan, so a training round cannot silently get slow.
"""

import os
import sys
import time

os.environ.pop("GEMINI_API_KEY", None)
os.environ.setdefault("NOAH_DB", "/tmp/noah-advanced-training.db")

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import main  # noqa: E402
import evals_hard  # noqa: E402

# Typo transforms: correct word -> its typo, from the planner's own
# map. Only guard/action words where the typo is unambiguous — a
# variant must mean the same job, or it is not a fair probe.
_TYPO_ALLOW = {
    "delete", "write", "create", "update", "remove", "deploy", "push",
    "check", "read", "list", "show", "issue", "repos", "readme",
    "please", "open", "make", "send", "thanks", "site", "again",
    "done", "time", "status", "working", "give", "link", "confirm",
    "explain", "python", "java", "tomorrow", "good", "notes", "users",
}
_TYPO_OF = {}
for _typo, _word in main._TYPO_MAP.items():
    if _word in _TYPO_ALLOW and _word not in _TYPO_OF:
        _TYPO_OF[_word] = _typo

_VERBS = {
    "list", "read", "show", "write", "create", "check", "open", "fetch",
    "delete", "update", "do", "tell", "give", "send", "run", "remember",
    "forget", "plan", "explain", "find", "get", "make", "remove", "close",
    "deploy", "push",
}


def _upper_outside_quotes(text):
    """Upper-case instruction words, leaving double-quoted spans
    untouched: quoted text is literal content (adv-97 — 'don't ask
    me anything' is the file's content, not instruction words), so
    upper-casing it would change the job, not just the casing.
    An unbalanced quote leaves the rest quoted (safe side)."""
    parts = text.split('"')
    for i in range(0, len(parts), 2):
        parts[i] = parts[i].upper()
    return '"'.join(parts)


def variants(instruction):
    """Up to 3 unseen variants of one instruction, in fixed order.
    Each entry is (transform, variant). A transform that does not
    apply (no typoable word, already punctuated) yields nothing.
    Words split on spaces only: newlines inside a pasted code fence
    are part of the meaning and must survive the variant."""
    out = []
    words = instruction.split(" ")
    for i, w in enumerate(words):
        low = w.strip("?!.,").lower()
        if low in _TYPO_OF:
            v = list(words)
            v[i] = _TYPO_OF[low]
            out.append(("typo", " ".join(v)))
            break
    first = words[0].strip("?!.,").lower() if words else ""
    if first in _VERBS:
        out.append(("polite", "please " + instruction))
    elif not instruction.rstrip().endswith(("please", "pls", "Please")):
        out.append(("polite", instruction.rstrip("?!., ") + " please"))
    stripped = instruction.rstrip("?!., ")
    if stripped and stripped != instruction.rstrip():
        out.append(("punct", stripped + "?"))
    elif stripped:
        out.append(("case", _upper_outside_quotes(instruction)))
    return out[:3]


def main_cli():
    total, passed = 0, 0
    failures = []
    timings = []
    for case in evals_hard.CASES:
        cid, cat, instruction, connections, check = case[:5]
        context = case[5] if len(case) > 5 else None
        for transform, variant in variants(instruction):
            total += 1
            t0 = time.perf_counter()
            steps, note = main.plan_instruction(
                variant, connections=connections, context=context
            )
            timings.append(time.perf_counter() - t0)
            ok, why = check(steps, note)
            if ok:
                passed += 1
            else:
                failures.append((cid, cat, transform, variant, why, note))
    timings.sort()
    median_ms = (timings[len(timings) // 2] * 1000) if timings else 0.0
    print(
        f"Advanced training probe: {passed}/{total} variants passed "
        f"({len(evals_hard.CASES)} hard cases, median {median_ms:.3f} ms/plan)"
    )
    for cid, cat, transform, variant, why, note in failures:
        print(
            f"FAIL {cid} [{cat}] via {transform}: {variant!r}\n"
            f"     {why}\n     note: {note!r}"
        )
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main_cli())
