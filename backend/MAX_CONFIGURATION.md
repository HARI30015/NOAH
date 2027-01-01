# NOAH's MAX configuration

Plain-words record of what was copied from MAX into NOAH, what was
changed to fit NOAH, and what cannot be copied. The configuration
itself lives in `max_config.py`; this file explains it and tells the
next step exactly how to wire it into `main.py`.

## What MAX is (the 12 layers)

MAX works in layers, and NOAH already has the same shape at a smaller
scale:

| Layer | MAX | NOAH today |
|---|---|---|
| Model | Meta's model, trained on huge text and code | Gemini 3.5 Flash Lite, through Google's API |
| Backend | The service around the model | FastAPI app in `backend/main.py` |
| Accounts | User sign-in, per-user data | JWT login, per-user rows in `users` |
| Database | Stored memory and history | SQLite locally, PostgreSQL (Supabase) live |
| Tools | Many, typed, with permission classes | 7 tools in `backend/tools.py`, all five permission classes |
| Planner | Turns words into typed steps | Gemini planner + rule planner in `main.py` |
| Permission gate | Risky steps need approval | `TaskStep` derives permission from the tool itself |
| Verifier | Checks results before reporting done | `_verify_step`, incl. read-back after writes |
| Connections | Accounts the user connected | GitHub + Supabase tokens, Fernet-encrypted |
| Training | Test suites, fixed failures, harder cases | Eval 552, bench 135, hard 59, daily cron |
| Memory | Remembers decisions and past work | Chat history + task history (`/tasks/history`) |
| Safety / hosting | Rules + limits + where it runs | Rate limits, safety guards, Render free tier |

## What was copied

From MAX's working rules, word for word in spirit, into
`max_config.py`:

- **Talk:** plain words first, purpose before mechanics, one clear
  recommendation the user can say yes or no to, short first.
- **Truth:** verified vs unverified split in every answer; never say
  "done" or "fixed" from code alone — only after a live check.
- **Honesty:** refuse plainly where NOAH has no tool or connection;
  never fake success, never invent a number, date, or link.
- **Permission:** write/create/delete steps always need approval, and
  the permission comes from the tool itself, never from the planner.
- **The loop:** understand → check memory/context → plan → check
  permission → execute → verify → report → remember.
- **Safety:** never log in as the user; never use passwords, OTPs, or
  keys from chat; never submit work on the user's accounts; never
  push or deploy without explicit approval for that exact change;
  stop at once on "wait" / "don't do anything".
- **Terse messages:** a short message means a whole job ("fix it"
  means find it, fix it, and check it again).

## What was adapted

- MAX answers from its own judgement; NOAH's rule planner can only
  follow written rules, so each MAX rule is stored twice: once as
  words in the system prompt (for the Gemini planner and chat), and
  once as a checkable item in `BEHAVIOR_RULES` (so the test suites can
  check it mechanically).
- MAX's memory is a full memory system. NOAH's is chat history plus
  the task log — the "check memory/context" step currently means
  "last 10 messages + the user's connections", and grows in Phase 6.
- MAX's permission classes are READ / WRITE / DELETE / EXTERNAL /
  HIGH-IMPACT. NOAH's tools used only READ and WRITE until the Phase 2
  finish (2026-12-19); all five are real now (`tools.py`:
  `PERMISSION_CLASSES` + `derive_permission`): Supabase reads are
  EXTERNAL, a file write to the default branch is HIGH-IMPACT (a named
  feature branch drops it to WRITE), and DELETE is the class delete
  asks are refused under because no delete tool is built yet.
- Rate limits, the 20-second tool timeout, and the free-tier hosting
  limits stay NOAH's own — MAX's limits are different and were not
  copied.

## What CANNOT be copied

MAX's actual model — its weights and its training data — belongs to
Meta and is not available to copy. Nobody can take the trained model
out of Meta's systems and put it into NOAH, and NOAH was never built
by copying it. NOAH uses Gemini through Google's API instead, which
is a different model with different strengths. What this configuration
copies is not the model but the working rules around it: how MAX
talks, how it plans, how it checks permission, how it verifies, and
what it refuses. Those rules can be written down, tested, and improved
day by day — which is exactly what the daily training does — but they
will make NOAH behave *like* MAX, never *be* MAX.

## Wiring checklist — DONE 2027-01-01

Wired at Hari's order on 2027-01-01 ("wire the MAX behaviour and
add web search", then: NOAH connected to the world and daily
updates, giving its own answer, not through another AI). main.py
imports max_config; chat_system_prompt() leads every chat call;
planner_prompt_rules() sits in the Gemini planner prompt. The same
build added NOAH's own web search (tools.web_search, Bing HTML,
free): chat searches first for world/current questions and answers
in its own words with sources — composed by NOAH itself from the
results when no model answers. The original checklist is kept below
as the record of what was done.

1. **Import — top of `main.py`, next to `from tools import ...`:**
   ```python
   from max_config import (
       NOAH_SYSTEM_PROMPT,
       planner_prompt_rules,
   )
   ```
   Nothing else changes at the import site.

2. **Chat — in `chat()`, the `ask_gemini(...)` call:**
   Today it sends only the conversation history:
   ```python
   reply, model = ask_gemini(f"Conversation so far:\n{history}\n\nAnswer the last user message.")
   ```
   Change it to put the system prompt first:
   ```python
   prompt = (
       NOAH_SYSTEM_PROMPT
       + "\n\nConversation so far:\n" + history
       + "\n\nAnswer the last user message."
   )
   reply, model = ask_gemini(prompt)
   ```
   Check after: a throwaway-account chat still answers, and the reply
   follows the format (short first, one recommendation).

3. **Planner — in `_gemini_plan()`, where `prompt` is built:**
   The prompt starts `"You are NOAH's planner. Break the user's ..."`.
   Insert the MAX rules right after that first sentence, before the
   tool list, e.g.:
   ```python
   prompt = (
       "You are NOAH's planner. "
       + planner_prompt_rules()
       + "Break the user's instruction into a short list "
       "of steps using ONLY these tools:\n"
       ...
   )
   ```
   Keep the "Reply with JSON ONLY" rule untouched. Check after: the
   eval suites still pass (`eval_runner.py`, `bench_run.py --rule`,
   `evals_hard.py`), and a Gemini plan still parses as JSON.

4. **Rule planner — no edit needed.** `_rule_plan()` is deterministic
   and its guards (destructive-intent, auth-management) already match
   `BEHAVIOR_RULES` items `honest-refusal` and `permission-gate`. New
   mirror cases in `evals_mirror.py` test the rules against it; fix the
   planner only when a mirror case fails, never the case.

5. **Do NOT wire anything else in this step.** No new endpoint, no
   change to `tools.py`, `sites.py`, or the permission classes, no
   change to rate limits. After wiring, run all three suites plus the
   mirror suite and confirm green before any push, and only push with
   the user's explicit approval for that exact push.

## Files

- `max_config.py` — the configuration (system prompt, behaviour
  rules, loop, safety rules, response format, small helpers).
- `test_max_config.py` — self-test, stdlib only; run with
  `.venv/bin/python test_max_config.py`.
- `MAX_CONFIGURATION.md` — this file.
