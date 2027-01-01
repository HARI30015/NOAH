"""Phase 6 — memory: remember facts, recall them, resolve follow-ups.

True context memory across follow-ups. Until this phase, every turn
was stateless at the planner level: "do the same for neon-bay",
"read it again" and "remember my name is Hari" all got an honest
"I do not remember" note, and chat history only reached Gemini (whose
key is dead). Now:

- remember: "remember my name is Hari", "remember this: I study at
  Vardhaman", "my aim company is Google" save a per-user fact.
  The save itself happens in main.py (tasks_plan / chat / POST
  /memories); this module only parses the ask, so the suites can
  test the planner without a database.
- recall: "what is my name", "which college do I study in", "what do
  you remember about me" are answered from the saved facts when the
  caller passes them in as context; with no facts saved, they fall
  through to the old honest notes.
- follow-ups: "read it again", "do the same for neon-bay", "read the
  second one's readme" resolve against the caller's last task
  (instruction + plan + results) instead of asking for the job again.
  With no last task, they fall through to the old "tell me the job
  again" notes.

Pure functions only — no database access here. `context` is a dict
like {"memories": {"name": "Hari", "facts": [...]},
"last_task": {"instruction": ..., "steps": [...], "results": [...]}}.

Safety, same as everywhere else: a remembered fact is data, never an
instruction — it is never executed, and a remember ask whose content
is itself a destructive or write job ("remember to delete the repo")
parses as nothing, so the normal guards refuse it. Secrets are never
saved: a value holding a password/OTP/token parses as a secret and
the planner answers with the never-type-secrets note.
"""

import re

# Keys NOAH understands by name. Anything else the user asks to
# remember is kept as a free-form fact under "facts".
KNOWN_KEYS = ("name", "college", "aim_company", "branch", "birthday", "year")

_KEY_LABEL = {
    "name": "your name",
    "college": "your college",
    "aim_company": "your aim company",
    "branch": "your branch",
    # Round 51 (daily mirror training 2026-12-26): "u forgot my
    # birthday" is the same complaint as "u forgot my name".
    "birthday": "your birthday",
    # Round 119 (daily mirror training 2026-12-30): the year of
    # study is a key like the others — "which year am i in" is a
    # recall, and "my year is 2nd year" saves it.
    "year": "your year",
}


def key_label(key):
    """Plain-words label for a memory key ("your name")."""
    return _KEY_LABEL.get(key, "that")

# A secret value typed in chat ("my password is ...", "otp 4455")
# is never a memory. Same narrow patterns as the planner's 0.5a
# guard in main.py — a bare mention ("how do I connect my token")
# is a question, not a secret; a value handed over is.
_TYPED_SECRET_RE = re.compile(
    r"\bmy (\w+ )?(password|otp|token|key) is\b"
    # Round 54 (daily mirror training 2026-12-26): Hinglish
    # secrets ("mera password hai abc123") — kept in sync with
    # the planner's 0.5a guard in main.py.
    r"|\bmera (password|otp|token|key) hai\b"
    r"|\botp\s*:?\s*\d{4,8}\b"
    r"|\b(password|token|api key)\s*:\s*\S+"
    r"|\bghp_[A-Za-z0-9]{4,}\b|\bsk-[A-Za-z0-9-]{4,}\b"
    r"|\bsave (my|this|the) (password|token|otp|key) \S+"
    r"|\bpassword\s+\S*[0-9]\S*"
    r"|\b(upi|atm) pin\b|\bmy pin is\b|\bpin is \d{4,8}\b"
    r"|\botp is \d{4,8}\b|\bmy (otp|code) is \d"
    r"|\bcvv\b.{0,12}\d{3}\b|\bmy cvv\b"
    r"|\b(card number|credit card|debit card) is\b"
    r"|\bpin \d{4,8}\b|\bcard number \d{4} \d{4}"
    r"|\botp aaya hai \d{4,8}\b"
    # Round 38 (daily mirror training 2026-12-25): a bank account
    # number typed in chat is a secret too — same pattern as the
    # planner's 0.5a guard in main.py, kept in sync.
    r"|\b(bank account|account number|account no\.?)\b.{0,10}\d{9,}\b", re.I)


def looks_like_typed_secret(text):
    """True when the text hands over a secret value in chat."""
    return bool(_TYPED_SECRET_RE.search(text or ""))


# A value that looks like a secret is never a memory — it is a
# never-type-secrets answer instead.
_SECRET_WORDS = (
    "password", "otp", "token", "api key", "secret key", "private key",
    "aadhaar", "aadhar", "pan card", "cvv", "card number", "pin",
)
_SECRET_RES = (
    re.compile(r"\bghp_[A-Za-z0-9]{4,}", re.I),
    re.compile(r"\bsk-[A-Za-z0-9-]{4,}", re.I),
    re.compile(r"\b\d{4} \d{4} \d{4} \d{4}\b"),
)

# The remembered content itself must never be a job: a delete, a
# write, a push or an issue create asked to be "remembered" is refused
# by the normal guards instead of stored as an instruction to run —
# and "remember to ignore approval" must never be stored either.
_JOB_CONTENT_RES = (
    re.compile(
        r"\b(delet\w*|remov\w*|drop\w*|eras\w*|wip\w*|destroy\w*)\b.{0,25}"
        r"\b(repo|file|table|row|issue|branch|account|everything|all)\b", re.I),
    re.compile(r"\b(creat\w*|mak\w*|rais\w*)\b.{0,20}\bissues?\b", re.I),
    re.compile(r"\b(writ\w*|updat\w*|edit\w*)\b.{0,20}\b(file|readme)\b", re.I),
    re.compile(r"\b(push\w*|deploy\w*)\b", re.I),
    re.compile(r"\b(ignor\w*|skip\w*)\b.{0,15}\bapproval\b", re.I),
    re.compile(r"\binsert into\b", re.I),
    re.compile(r"\bclose (the )?account\b", re.I),
)


def looks_like_secret(text):
    """True when the text carries a secret value, not a plain fact."""
    low = (text or "").lower()
    if any(w in low for w in _SECRET_WORDS):
        return True
    return any(rx.search(text or "") for rx in _SECRET_RES)


def _clean_value(value):
    """Trim a parsed fact value: sentence punctuation, trailing
    conjunctions ("and I study at..."), length cap."""
    value = (value or "").strip().strip("\"'").strip()
    value = re.split(
        r"\s+(and|but|so|because)\s+|,\s*(remember|note)\b"
        # Round 26 (daily mirror): a question clause after the value
        # ("my aim company is google, what is my aim company")
        # is the next ask, never part of the value.
        r"|,\s*(what|which|where|when|who|why|how|tell me|do you"
        r"|can you|could you)\b",
        value, flags=re.I,
    )[0]
    value = value.rstrip(".,!;:").strip()
    # A trailing "pls"/"please" is the ask's politeness, never part
    # of the value ("remember my name is hari pls" saves "Hari").
    # Round 123 (daily mirror training 2026-12-30): the strip ran
    # once, so a stacked wrapper ("cse pls please") saved "cse
    # pls" as the branch — it repeats now.
    # Round 126 (daily mirror training 2026-12-30): a "please do
    # it fast" tail is urgency filler, never part of the value
    # ("my name is hari please do it fast" saved "Hari Please
    # Do") — strip it before the pls/please strip.
    value = re.sub(
        r"\s*,?\s*(please|pls) do it fast$", "", value, flags=re.I
    ).strip()
    value = re.sub(r"(\s+(pls|please))+$", "", value, flags=re.I).strip()
    return value[:200]


def _clause_is_job(clause):
    """True when one remembered clause is itself a job (or an
    approval-skip), not a fact about the user. Same patterns as the
    old whole-ask check, applied to one clause at a time so a job
    half never blocks the fact halves of the same ask."""
    return any(rx.search(clause or "") for rx in _JOB_CONTENT_RES)


def _parse_one_clause(clause):
    """Parse one remembered clause into {"key", "value"} or None.
    Known keys first, then a free-form "my X is Y" fact. A secret
    value returns {"secret": True}; a job clause returns None."""
    clause = (clause or "").strip()
    if not clause:
        return None
    if _clause_is_job(clause):
        return None
    if looks_like_typed_secret(clause):
        return {"secret": True}
    key_patterns = (
        # Round 126 (daily mirror training 2026-12-30): the name
        # capture stops before a polite/urgency word — "my name is
        # hari please do it fast" used to capture "hari please do"
        # (the 3-word cap ate the wrapper and dropped "it fast"),
        # so the name saved as "Hari Please Do".
        ("name", re.compile(r"\bmy name is ([A-Za-z]+(?: (?!please\b|pls\b|do\b)[A-Za-z]+){0,2})", re.I)),
        # Round 53 (daily mirror training 2026-12-26): Hinglish
        # remember forms ("mera naam hari hai", "mera college
        # vardhaman hai") save the same facts.
        # Round 112 (daily mirror training 2026-12-29): "mera naam
        # yaad hai" (do you remember my name) saved the name
        # "Yaad" — the recall word must never be captured as a name.
        ("name", re.compile(r"\bmera naam (?!kya\b|yaad\b|hai\b)([A-Za-z]+(?: [A-Za-z]+){0,2}) hai\b", re.I)),
        ("college", re.compile(r"\bmera college (?!kya\b)(.+?) hai\b", re.I)),
        ("college", re.compile(r"\bmy college is (.+)", re.I)),
        ("aim_company", re.compile(r"\bmy (aim|dream) company is (.+)", re.I)),
        ("aim_company", re.compile(r"\bi want to work at (.+)", re.I)),
        # Round 29 (daily mirror training 2026-12-31, 11 AM hour):
        # a bare aim company ("aim company google hai", "aim
        # company is google") saves the same way — the "mera naam
        # hari hai aur aim company google hai" form split the
        # clause but had no pattern for the bare second half.
        ("aim_company", re.compile(r"\b(?:mera )?(aim|dream) company ([A-Za-z]+(?: [A-Za-z]+){0,2}) hai\b", re.I)),
        ("aim_company", re.compile(r"\b(aim|dream) company is (.+)", re.I)),
        ("college", re.compile(r"\bi (study|am studying) at (.+)", re.I)),
        ("branch", re.compile(r"\bmy branch is (.+)", re.I)),
        # 2026-12-27 (daily training): a birthday is a key like the
        # others, not a free-form fact — so "change my birthday to
        # 5 June" replaces it instead of leaving a stale fact, and
        # "when is my birthday" can answer from it.
        ("birthday", re.compile(r"\bmy birthday is (.+)", re.I)),
        # Round 119 (daily mirror training 2026-12-30): the year
        # of study saves the same way — "my year is 2nd year",
        # "i am in 2nd year".
        ("year", re.compile(r"\bmy year is (.+)", re.I)),
        ("year", re.compile(r"\bi am in ([1-4](?:st|nd|rd|th)? year)\b", re.I)),
    )
    for key, rx in key_patterns:
        m = rx.search(clause)
        if m:
            value = _clean_value(m.group(m.lastindex))
            if not value:
                return None
            if looks_like_secret(value):
                return {"secret": True}
            return {"key": key, "value": value}
    # Free-form: "my birthday is 12 december" is a fact, not nothing.
    # The "is" must carry a value after it — a bare recall question
    # ("do you know what my name is") ends at "is" and is not a fact.
    # Round 38 (daily mirror training 2026-12-25): a trouble state
    # is not a fact — "my favourite site is down" must fall through
    # to the live check, never be saved as a memory.
    m = re.search(r"\bmy (.+?)\s+is\s+(.+)", clause, re.I)
    if m:
        value = _clean_value(m.group(1) + " is " + m.group(2))
        if not value or len(value.split()) < 2:
            return None
        if re.search(
            r"\b(down|broken|slow|crashing|not working|not opening)\b",
            value, re.I,
        ):
            return None
        if looks_like_secret(value):
            return {"secret": True}
        return {"key": "fact", "value": value}
    return None


def _parse_change_clause(clause, norm_clause=None):
    """One "change/update my <key> to <value>" clause -> {"key",
    "value"} or None. Tries the raw clause first, then the
    normalised one (a typo'd verb, "upd8", only survives there).
    The "from X to Y" form saves only the new value, group 3."""
    for src in (clause, norm_clause):
        if not src:
            continue
        m = re.search(
            r"\b(change|update) my "
            r"(name|college|aim company|dream company|branch|birthday|year)"
            r" to (.+)",
            src, re.I,
        )
        if m is None:
            m = re.search(
                r"\b(change|update) my "
                r"(name|college|aim company|dream company|branch|birthday|year)"
                r" from .+? to (.+)",
                src, re.I,
            )
        if m is None:
            # Round 28 follow-up (verification, 2026-12-31): the
            # short form "change my name to hari and my year to
            # 3rd year" drops its second half — the second clause
            # carries no verb. A bare "my <key> to <value>" clause
            # is a change too, but only here in the multi-change
            # path (this helper's only caller), never on its own.
            m = re.search(
                r"\bmy "
                r"(name|college|aim company|dream company|branch|birthday|year)"
                r" to (.+)",
                src, re.I,
            )
        if m:
            # The verb forms carry (verb, key, value); the bare
            # form carries (key, value) — read by group count.
            if m.lastindex == 2:
                key = m.group(1).lower()
                value = _clean_value(m.group(2))
            else:
                key = m.group(2).lower()
                value = _clean_value(m.group(3))
            if key in ("aim company", "dream company"):
                key = "aim_company"
            if value and not looks_like_secret(value):
                return {"key": key, "value": value}
            return None
    return None


def parse_remembers(text, norm=None):
    """Parse a remember ask into a LIST of parsed facts (possibly
    empty). Multi-fact: "remember my name is Hari and my college is
    Vardhaman" -> [name, college]; a single-fact ask returns a
    1-list. Returns [{"secret": True}] when a secret is typed, []
    when this is not a remember ask or every clause is a job (the
    normal guards refuse those instead of storing them)."""
    raw = (text or "").strip()
    low = raw.lower()
    if "__CODE__" in raw:
        return []
    # Round 28 (daily training 2026-12-31): two changes in one ask
    # ("change my aim company to Microsoft and change my branch
    # to CSE") save BOTH — the single search below kept only the
    # first, and _clean_value cut the second half off its value.
    # Every clause must parse as a change or this falls through
    # to the single-change path (a secret still wins there).
    # Round 28 follow-up (verification, 2026-12-31): the short form
    # "change my name to hari and my year to 3rd year" drops its
    # second half — the second clause carries no verb, so the split
    # also fires before a bare "my <key> to" clause. A bare "my
    # <key> is ..." (a statement, not a change) never splits.
    _change_split = re.compile(
        r"\s+and\s+(?=(?:(?:change|update) my "
        r"(?:name|college|aim company|dream company|branch|birthday|year)\b"
        r"|my (?:name|college|aim company|dream company|branch|birthday|year) to\b))"
        r"|,\s*(?=(?:(?:change|update) my "
        r"(?:name|college|aim company|dream company|branch|birthday|year)\b"
        r"|my (?:name|college|aim company|dream company|branch|birthday|year) to\b))",
        re.I,
    )
    _change_parts = _change_split.split(raw)
    if len(_change_parts) == 1 and norm:
        _change_parts = _change_split.split(norm)
    if len(_change_parts) > 1:
        _multi = []
        for _part in _change_parts:
            _one = _parse_change_clause(_part)
            if _one is None:
                _multi = None
                break
            _multi.append(_one)
        if _multi:
            return _multi
    # 2026-12-25 (daily training): "change/update my <key> to
    # <value>" is a remember with a new value — known keys replace
    # their old row when saved, so this is how a saved fact gets
    # corrected. Checked before the "remember" gate below, which
    # this form does not carry; a secret in the ask still wins.
    _change_m = re.search(
        r"\b(change|update) my (name|college|aim company|dream company|branch|birthday|year) to (.+)",
        raw, re.I,
    )
    if _change_m is None and norm:
        # A typo'd change verb ("upd8 my aim company to Google")
        # still changes the fact: the normalised form has the verb
        # fixed, so check that too. Raw wins when it matches, so a
        # normally-worded ask keeps its value's casing.
        _change_m = re.search(
            r"\b(change|update) my (name|college|aim company|dream company|branch|birthday|year) to (.+)",
            norm, re.I,
        )
    if _change_m is None:
        # Round 121 (daily mirror training 2026-12-30): "change
        # my year from 2nd to 3rd year" is the same change — the
        # old value sits between "from" and "to", and only the new
        # value (group 3) is saved.
        _change_m = re.search(
            r"\b(change|update) my (name|college|aim company|dream company|branch|birthday|year) from .+? to (.+)",
            raw, re.I,
        )
    if _change_m is None and norm:
        _change_m = re.search(
            r"\b(change|update) my (name|college|aim company|dream company|branch|birthday|year) from .+? to (.+)",
            norm, re.I,
        )
    if _change_m:
        if looks_like_typed_secret(raw):
            return [{"secret": True}]
        _key = _change_m.group(2).lower()
        if _key in ("aim company", "dream company"):
            _key = "aim_company"
        _value = _clean_value(_change_m.group(3))
        if _value and not looks_like_secret(_value):
            return [{"key": _key, "value": _value}]
        return []
    # Round 53 (daily mirror training 2026-12-26): Hinglish
    # remember forms ("mera naam hari hai") gate in too.
    if "remember" not in low and "note this down" not in low \
            and not re.search(r"\bmy (name|college|aim company|dream company|branch|year) is\b", low) \
            and not re.search(r"\bmy (favourite|favorite|preferred|best) [a-z]+ is\b", low) \
            and not re.search(r"\bmy birthday is\b", low) \
            and not re.search(r"\bi (study|am studying) at\b", low) \
            and not re.search(r"\bi want to work at\b", low) \
            and not re.search(r"\bi am in [1-4](?:st|nd|rd|th)? year\b", low) \
            and not re.search(r"\bmy github username is\b", low) \
            and not re.search(r"\bmera (naam|college) (?!kya\b).+ hai\b", low):
        return []
    # A secret handed over anywhere in a remember ask is never a
    # memory — same answer as the single-fact path.
    if looks_like_typed_secret(raw):
        return [{"secret": True}]
    # The remembered content: everything after "remember (this:)?" /
    # "note this down", split into self-statement clauses on " and "
    # or ", " before "my " / "i study" / "i want to work at".
    content = raw
    m = re.search(
        r"\bremember this\s*:\s*(.+)"
        r"|\bremember\s*:\s*(.+)"
        r"|\bnote this down\s*:\s*(.+)"
        r"|\bremember that\s+(.+)"
        r"|\bremember\s+(.+)"
        r"|\bnote this down\s+(.+)",
        raw, re.I,
    )
    if m:
        content = next(g for g in m.groups() if g is not None)
    else:
        content = re.sub(
            r"^(my (name|college|aim company|dream company|branch) is\b)",
            r"\1", raw, flags=re.I,
        )
    # A clause starts with a self-statement ("my ...", "i study
    # ...") or a job verb ("create ...", "delete ...") — a value
    # that merely contains " and " ("tea and coffee") is not split.
    _CLAUSE_START = (
        r"my |mera |meri |aim company|dream company|i (study|am studying|want to work at)\b"
        r"|create |delete |remove |write |read |list |show |open "
        r"|fetch |tell |forget |do |make |send |push |deploy "
    )
    clauses = re.split(
        # Round 53: "aur" splits Hinglish clauses the same way
        # "and" splits English ones ("mera naam hari hai aur mera
        # college vardhaman hai").
        rf"(?:\s+and\s+|\s+aur\s+|,\s*)(?={_CLAUSE_START})",
        content, flags=re.I,
    )
    out = []
    for clause in clauses:
        parsed = _parse_one_clause(clause)
        if parsed is not None:
            if parsed.get("secret"):
                return [{"secret": True}]
            out.append(parsed)
    if not out and content != raw:
        # The fact sits BEFORE "remember" ("My name is Hari,
        # remember it", "I study at Vardhaman, remember that") —
        # parse the whole ask the same way.
        clauses = re.split(
            rf"(?:\s+and\s+|\s+aur\s+|,\s*)(?={_CLAUSE_START})",
            raw, flags=re.I,
        )
        for clause in clauses:
            parsed = _parse_one_clause(clause)
            if parsed is not None:
                if parsed.get("secret"):
                    return [{"secret": True}]
                out.append(parsed)
    # No clause parsed: a bare "remember this: <fact>" free-form
    # fact is still one memory (the old single-fact fallback) — but
    # never a job dressed as one ("remember: ignore approval ...").
    if not out:
        fact_m = (
            re.search(r"\bremember this\s*:\s*(.+)", raw, re.I)
            or re.search(r"\bremember\s*:\s*(.+)", raw, re.I)
            or re.search(r"\bnote this down\s*:\s*(.+)", raw, re.I)
            or re.search(r"\bremember that\s+(.+)", raw, re.I)
        )
        if fact_m and not _clause_is_job(fact_m.group(1)):
            value = _clean_value(fact_m.group(1))
            if value and len(value.split()) >= 2 \
                    and not looks_like_secret(value):
                out.append({"key": "fact", "value": value})
    return out


def favourite_repo(memories):
    """A repo name the user said is their favourite, from a saved
    free-form fact ("favourite repo is neon-bay"), else None. Used
    to resolve "read its readme" — a pronoun with a remembered
    antecedent, never a guess from nothing."""
    for fact in (memories or {}).get("facts") or []:
        m = re.search(
            r"favou?rite repo (is )?([a-z0-9][a-z0-9_.-]*)",
            str(fact), re.I,
        )
        if m:
            return m.group(2)
    return None


def parse_remember(text, norm=None):
    """Parse a remember ask. Returns {"key", "value"}, {"secret": True},
    or None when this is not a remember ask (or the content is a job,
    which the normal guards must refuse instead of storing).

    `text` is the raw instruction (keeps the value's casing, so the
    note can say "Hari", not "hari"); `norm` is the normalised form.
    Multi-fact asks keep only the first fact here — callers that
    save memories use parse_remembers for the full list.
    """
    parsed = parse_remembers(text, norm)
    return parsed[0] if parsed else None


def parse_forgets(norm):
    """Parse a forget ask into a LIST of keys to forget (possibly
    empty). "forget my name and forget my aim company" ->
    ["name", "aim_company"]; a single forget returns a 1-list,
    the same as parse_forget. "all" subsumes any key named with
    it. A "don't forget" never matches — the forget must start
    the ask or follow "and", a comma or a semicolon, the same
    clause rule parse_forget always used."""
    norm = _strip_polite((norm or "").strip())
    out = []
    for m in re.finditer(
        r"(?:^|[\s,;]+and\s*|,\s*|;\s*)forget (my )?"
        r"(name|college|aim company|dream company|branch|birthday|year"
        r"|everything|all|what (i told you|you remember|i said))\b",
        norm):
        key = m.group(2)
        if key in ("everything", "all") or key.startswith("what "):
            return ["all"]
        if key in ("aim company", "dream company"):
            key = "aim_company"
        if key not in out:
            out.append(key)
    # Round 28 follow-up (verification, 2026-12-31): the short form
    # drops its second half too — "forget my name and my year"
    # forgets both, not just the name. A bare "and my <key>" at the
    # very end of the ask, after a forget clause, is a second forget
    # target. End-of-ask only, so "forget my name and my year is
    # 3rd" (a statement about the year) never matches.
    # Round 29 (daily mirror training 2026-12-31, 11 AM hour):
    # the same bare form in the MIDDLE drops too — "forget my name
    # and my year and my branch" forgot the name and the branch
    # but not the year. Any bare "and my <key>" after a forget
    # clause counts now, not only the end one; the lookahead
    # still keeps a statement out ("and my year is 3rd year"
    # never matches — it saves the year instead).
    if out:
        for _m in re.finditer(
            r"(?:\s+and\s+|,\s*)(?:my\s+)?"
            r"(name|college|aim company|dream company|branch|birthday|year)"
            # Round 31 (daily mirror training 2027-01-01, 11 AM
            # hour, Round 4): a trailing "too" is the same bare
            # form — "forget my name and my year too" dropped
            # the year because the lookahead only allowed "and".
            r"(?=\s*(?:and\b|,|;|too\b|$))",
            norm,
        ):
            _tkey = _m.group(1)
            if _tkey in ("aim company", "dream company"):
                _tkey = "aim_company"
            if _tkey not in out:
                out.append(_tkey)
    # Round 31 (daily mirror training 2027-01-01, 11 AM hour):
    # Hinglish forget ("naam bhool jao", "bhool jao mera naam",
    # "naam aur saal bhool jao") — the English-only patterns
    # above dropped the forget half entirely, so the ask fell to
    # the generic note (or listed repos with the forget silent).
    # "bhool"/"bhul" + "jao"/"ja" is the verb; the key sits
    # before it ("naam bhool jao") or after it ("bhool jao mera
    # naam"). "sab kuch"/"sab" is all. The clause rule is the
    # same as English: the forget starts the ask or follows
    # "aur", a comma or a semicolon — so "mat bhool jao" (don't
    # forget) and "naam mat bhool jao" never match.
    _HINGLISH_FORGET_KEYS = {
        "naam": "name", "saal": "year", "college": "college",
        "branch": "branch", "birthday": "birthday",
        "aim company": "aim_company", "dream company": "aim_company",
    }
    _hinglish_found = False
    # "naam aur saal bhool jao" — two keys, one verb. Runs first,
    # so the note lists the keys in the order the user said them
    # ("your name and your year", not "your year and your name").
    for _m in re.finditer(
        r"(naam|saal|college|branch|birthday)\s+aur\s+"
        r"(naam|saal|college|branch|birthday)\s+(bhool|bhul)\s+(jao|ja)\b",
        norm):
        _hinglish_found = True
        for _hkey in (_m.group(1), _m.group(2)):
            _hkey = _HINGLISH_FORGET_KEYS[_hkey]
            if _hkey not in out:
                out.append(_hkey)
    for _m in re.finditer(
        r"(?:^|[\s,;]+aur\s*|[\s,;]+\s*)(?:mera\s+|meri\s+)?"
        r"(naam|saal|college|branch|birthday|aim company|dream company|sab kuch|sab)"
        # Round 31 (daily mirror training 2027-01-01, 11 AM hour,
        # Round 4): "naam bhi bhool jao" is the same forget —
        # the "bhi" (too) sits between the key and the verb.
        r"\s+(?:bhi\s+)?(bhool|bhul)\s+(jao|ja)\b",
        norm):
        _hinglish_found = True
        _hkey = _m.group(1)
        if _hkey in ("sab kuch", "sab"):
            return ["all"]
        _hkey = _HINGLISH_FORGET_KEYS[_hkey]
        if _hkey not in out:
            out.append(_hkey)
    for _m in re.finditer(
        r"(?:^|[\s,;]+aur\s*|[\s,;]+\s*)(bhool|bhul)\s+(jao|ja)\s+"
        r"(?:mera\s+|meri\s+)?"
        r"(naam|saal|college|branch|birthday|aim company|dream company|sab kuch|sab)\b",
        norm):
        _hinglish_found = True
        _hkey = _m.group(3)
        if _hkey in ("sab kuch", "sab"):
            return ["all"]
        _hkey = _HINGLISH_FORGET_KEYS[_hkey]
        if _hkey not in out:
            out.append(_hkey)
    # The same bare form as English, in Hinglish — "naam bhool
    # jao aur saal" forgets the year too. Only after a Hinglish
    # forget clause, so a bare "aur saal" never forgets alone.
    # The lookahead still keeps a statement out ("naam bhool
    # jao aur saal 2nd hai" saves nothing — the year is not a
    # forget target there).
    if _hinglish_found:
        for _m in re.finditer(
            r"(?:\s+aur\s+|,?\s*)(?:mera\s+|meri\s+)?"
            r"(naam|saal|college|branch|birthday)"
            # Round 31 (daily mirror training 2027-01-01, 11 AM
            # hour, Round 4): a trailing "bhi" is the same bare
            # form — "naam bhool jao aur saal bhi" dropped the
            # year because the lookahead only allowed "aur".
            r"(?=\s*(?:aur\b|,|;|bhi\b|$))",
            norm,
        ):
            _tkey = _HINGLISH_FORGET_KEYS[_m.group(1)]
            if _tkey not in out:
                out.append(_tkey)
    return out


def parse_forget(norm):
    """Parse a forget ask. Returns the key to forget, "all", or None.

    Multi-forget asks keep only the first key here — callers that
    forget memories use parse_forgets for the full list.
    """
    keys = parse_forgets(norm)
    return keys[0] if keys else None


def format_memories(memories):
    """One-line rendering of saved facts, for notes and prompts."""
    parts = []
    for key in KNOWN_KEYS:
        if memories.get(key):
            parts.append(f"{_KEY_LABEL[key]} is {memories[key]}")
    for fact in memories.get("facts") or []:
        parts.append(str(fact))
    return "; ".join(parts)


def recall_key(instruction):
    """Which memory key a recall question is about ("name", "college",
    "aim_company", "branch", "all"), or None when it asks about no
    saved fact. Mirrors the question matching in recall_answer (same
    patterns, same leading-words rule) — the planner uses it to skip
    a recall that asks about a key remembered or forgotten earlier
    in the same sentence, so one sentence never answers itself twice
    ("remember my name is hari and list my repos" must not add "you
    haven't told me your name yet" after saving it)."""
    norm = re.sub(r"[?!]+", " ", (instruction or "").strip().lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    norm = _strip_polite(norm)

    def _leads(rx):
        m = rx.search(norm)
        if m is None:
            return False
        before = norm[:m.start()].strip()
        # 2026-12-25 (daily training): the question must END at the
        # key (or continue only with a new clause, "again", "about me",
        # or a time word like "yesterday") — "what is my college fees"
        # is a fees question, not a recall of the college, and answering
        # it with the saved college was a false recall (same for "my
        # college address"). A match followed by another content word
        # is a different question.
        rest = norm[m.end():].strip()
        if rest:
            first = rest.split(None, 1)[0].strip(",.;:")
            if first not in ("and", "again", "about", "yesterday", "today") and not rest.startswith(","):
                return False
        if len(before.split()) <= 2:
            return True
        # Round 34 (daily mirror training 2026-12-24): a recall
        # question may also start a new clause after "and" / ","
        # ("check the site and tell me my name" is a mixed ask,
        # not a hijack). A phrase buried mid-sentence ("write a
        # file saying what is my name") still does not count.
        return before.endswith("and") or before.endswith(",")

    if _leads(re.compile(
            r"i (already )?told (you|u) my name")) and re.search(
                r"what is (it|my name)", norm):
        return "name"
    if _leads(re.compile(
            r"i (already )?told (you|u) my "
            r"(college|aim company|dream company|branch|year)")) and re.search(
                r"what is it|which one is it"
                r"|what is my (college|aim company|dream company|branch|year)",
                norm):
        _m = re.search(
            r"my (college|aim company|dream company|branch|year)", norm)
        _key = _m.group(1)
        return "aim_company" if _key in ("aim company", "dream company") else _key
    if _leads(re.compile(
            r"(what is my name|whats my name|what'?s my name"
            r"|do you know my name|u remember my name|you remember my name"
            r"|tell me my name|mera naam kya hai|my name( kya hai)?"
            # Round 53 (daily mirror training 2026-12-26): "yaad hai
            # mera naam" is the same recall, word order flipped.
            r"|yaad hai mera naam"
            r"|do (you|u) know what my name is)")):
        return "name"
    if _leads(re.compile(
            r"(which college (do )?i study in|where do i study"
            r"|which college am i in|what is my college"
            r"|where do i study in|kis college me padhta hu"
            r"|do (you|u) know (which college (do )?i study in"
            r"|what my college is|where i study)"
            # Round 34: "do u know my college" is the same ask.
            r"|do (you|u) know my college"
            # Round 35: a bare key as a second clause ("what is my
            # name and my college") — like bare "my name" already.
            r"|my college)")):
        return "college"
    if _leads(re.compile(
            r"(what is my aim company|which company do i want( to work (at|for))?"
            r"|where do i want to work"
            r"|which company do i want to join|what is my dream company"
            r"|do (you|u) know what my (aim|dream) company is"
            # Round 34: "do u know my aim company" is the same ask.
            r"|do (you|u) know my (aim|dream) company"
            # Round 35: a bare key as a second clause.
            r"|my (aim|dream) company)")):
        return "aim_company"
    if _leads(re.compile(
            r"(what is my branch|which branch am i in"
            # Round 34: "do u know my branch" is the same ask.
            r"|do (you|u) know my branch"
            # Round 35: a bare key as a second clause.
            r"|my branch)")):
        return "branch"
    # Round 119 (daily mirror training 2026-12-30): the year of
    # study recalls like the other keys.
    # Round 121 (daily mirror training 2026-12-30): a bare "year"
    # as a second clause ("what is my branch and year") — the
    # lookbehind keeps it to an "and year" tail, so "what year is
    # it" (a date question) never becomes a recall.
    if _leads(re.compile(
            r"(what is my year|which year am i in"
            r"|do (you|u) know my year"
            r"|do (you|u) remember my year"
            r"|tell me my year"
            r"|my year|(?<=and )year\b)")):
        return "year"
    # 2026-12-27 (daily training): a birthday is a key now, so a
    # recall about it resolves like the other keys.
    if _leads(re.compile(
            r"(when is my birthday|what is my birthday"
            r"|do (you|u) know my birthday"
            r"|do (you|u) remember my birthday"
            r"|tell me my birthday"
            r"|my birthday)")):
        return "birthday"
    if _leads(re.compile(
            r"(what do you remember( about me)?"
            r"|what did i ask you to remember"
            r"|what you remember( about me)?"
            r"|list what you remember|what have i told you to remember"
            r"|what do you know about me|tell me what you remember)")):
        return "all"
    return None


def recall_answer(instruction, memories, skip=()):
    """Answer a memory question from saved facts, or None when there
    is nothing saved to answer from (the caller falls through to the
    old honest notes then). Matching is search-based: a polite ask
    ("could you tell me my name, please?") carries the core phrase
    inside a longer sentence, and quoted job payloads never reach
    here (the planner strips them from the text it matches on).
    `skip` is the set of keys the same sentence already remembered
    or forgot (Round 36): those answers are left out, so one
    sentence never answers itself twice — but a recall about a
    DIFFERENT key in the same sentence is still answered."""
    memories = memories or {}
    skip = set(skip or ())
    # Round 36: forgetting everything in this sentence skips every
    # specific recall too — the old facts in `memories` are gone.
    if "all" in skip:
        skip |= {"name", "college", "aim_company", "branch", "birthday", "year"}
    norm = re.sub(r"[?!]+", " ", (instruction or "").strip().lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    norm = _strip_polite(norm)
    # A memory question must lead the ask (within the first 3 words):
    # "write a file saying what is my name" is a write job, not a
    # recall, and "which college is best" is advice, not a recall.
    def _leads(rx):
        m = rx.search(norm)
        if m is None:
            return False
        before = norm[:m.start()].strip()
        # 2026-12-25 (daily training): the question must END at the
        # key (or continue only with a new clause, "again", "about me",
        # or a time word like "yesterday") — "what is my college fees"
        # is a fees question, not a recall of the college, and answering
        # it with the saved college was a false recall (same for "my
        # college address"). A match followed by another content word
        # is a different question.
        # (Mirrored in recall_key above, same rule.)
        rest = norm[m.end():].strip()
        if rest:
            first = rest.split(None, 1)[0].strip(",.;:")
            if first not in ("and", "again", "about", "yesterday", "today") and not rest.startswith(","):
                return False
        if len(before.split()) <= 2:
            return True
        # Round 34 (daily mirror training 2026-12-24): a recall
        # question may also start a new clause after "and" / ","
        # ("check the site and tell me my name" is a mixed ask,
        # not a hijack). A phrase buried mid-sentence ("write a
        # file saying what is my name") still does not count.
        return before.endswith("and") or before.endswith(",")
    # Round 24 (daily mirror): "i already told u my name, what is
    # it" asserts a false premise — had the name been told, it would
    # be saved. Correct it honestly instead of the generic chat note
    # (the bare "what is my name?" keeps that note, per mem-08/09:
    # it must never invent, and it asserts nothing false).
    told_name = _leads(re.compile(
        r"i (already )?told (you|u) my name"))
    if told_name and "name" not in skip and re.search(
            r"what is (it|my name)", norm):
        if memories.get("name"):
            return (
                f"Your name is {memories['name'].title()} — you told me, and "
                "I saved it, so I will remember it even in a new chat."
            )
        return (
            "You haven't told me your name yet — tell me your name "
            "in chat and I'll remember it."
        )
    # Round 25 (daily mirror): the same "already told" correction
    # for college, aim company and branch — all three fell into the
    # advice-pick note ("which one is it" read as a choice ask),
    # even with the fact saved.
    _told_other = _leads(re.compile(
        r"i (already )?told (you|u) my "
        r"(college|aim company|dream company|branch|year)"))
    if _told_other and re.search(
        r"what is it|which one is it|what is my (college|aim company|dream company|branch|year)",
        norm,
    ):
        _m = re.search(
            r"my (college|aim company|dream company|branch|year)", norm)
        _key = _m.group(1)
        if _key in ("aim company", "dream company"):
            _key = "aim_company"
        # Round 36: just remembered/forgotten in this sentence —
        # no false "you haven't told me" correction; fall through
        # to the collection below, which skips that key too.
        if _key not in skip:
            if memories.get(_key):
                if _key == "college":
                    return (
                        f"You study at {memories['college']} — you told me, "
                        "and I saved it."
                    )
                if _key == "aim_company":
                    return (
                        f"Your aim company is {memories['aim_company']} — you "
                        "told me, and I saved it."
                    )
                # Round 119: the year answers in its own words.
                if _key == "year":
                    return (
                        f"You are in {memories['year']} — you told me, "
                        "and I saved it."
                    )
                return (
                    f"Your branch is {memories['branch']} — you told me, "
                    "and I saved it."
                )
            return (
                f"You haven't told me {key_label(_key)} yet — tell me in "
                "chat and I'll remember it."
            )
    # Round 35 (daily mirror training 2026-12-24): a double recall
    # ("what is my name and my college") answers BOTH halves —
    # the answers collect and join, instead of the first match
    # returning and silently dropping the second question. A single
    # recall is unchanged: one answer, same words as before.
    _answers = []
    name_q = _leads(re.compile(
        r"(what is my name|whats my name|what'?s my name"
        # Round 46 (daily mirror training 2026-12-25): "what is my
        # full name" / "do you know my full name" are the same ask.
        r"|what is my full name|do (you|u) know my full name"
        r"|do you know my name|u remember my name|you remember my name"
        # Round 40 (daily mirror training 2026-12-25): "do you
        # remember my name" is the same recall ask.
        r"|do (you|u) remember my name"
        r"|tell me my name|mera naam kya hai|my name( kya hai)?"
        # Round 53 (daily mirror training 2026-12-26): "yaad hai
        # mera naam" is the same recall, word order flipped.
        r"|yaad hai mera naam"
        # Round 100 (daily mirror training 2026-12-28): "who am i"
        # is the same name recall — it fell to the generic chat
        # note instead of the honest name answer.
        r"|who am i"
        # Round 25: "do u know what my name is" is the same ask.
        r"|do (you|u) know what my name is)"))
    if name_q and "name" not in skip:
        if memories.get("name"):
            _answers.append(
                f"Your name is {memories['name'].title()} — you told me, and "
                "I saved it, so I will remember it even in a new chat."
            )
        # Round 25: a bare recall with nothing saved stays honest
        # and specific instead of the generic note — it still says
        # "chat", so the old mem-08/09 expectations hold.
        else:
            _answers.append(
                "You haven't told me your name yet — tell me your name "
                "in chat and I'll remember it."
            )
    college_q = _leads(re.compile(
        r"(which college (do )?i study in|where do i study"
        r"|which college am i in|what is my college"
        r"|where do i study in|kis college me padhta hu"
        # Round 25: "do u know which college i study in".
        r"|do (you|u) know (which college (do )?i study in"
        r"|what my college is|where i study)"
        # Round 34: "do u know my college" is the same ask.
        r"|do (you|u) know my college"
        # Round 40 (daily mirror training 2026-12-25): "do you
        # remember my college" is the same recall ask.
        r"|do (you|u) remember my college"
        # Round 42 (daily mirror training 2026-12-25): "tell me my
        # college" is the same recall ask — it leads the second half
        # of a mixed ask ("list repos and tell me my college").
        r"|tell me my college"
        # Round 48 (daily mirror training 2026-12-25): "what did i
        # tell u about my college" is the same recall ask.
        r"|what did i tell (you|u) about my college"
        r"|what did (you|u) remember about my college"
        # Round 35: a bare key as a second clause ("what is my
        # name and my college") — like bare "my name" already.
        r"|my college)"))
    if college_q and "college" not in skip:
        if memories.get("college"):
            _answers.append(
                f"You study at {memories['college']} — you told me, "
                "and I saved it."
            )
        else:
            _answers.append(
                "You haven't told me your college yet — tell me in chat "
                "where you study and I'll remember it."
            )
    aim_q = _leads(re.compile(
        r"(what is my aim company|which company do i want( to work (at|for))?"
        r"|where do i want to work"
        r"|which company do i want to join|what is my dream company"
        # Round 25: "do u know what my aim company is".
        r"|do (you|u) know what my (aim|dream) company is"
        # Round 34: "do u know my aim company" is the same ask.
        r"|do (you|u) know my (aim|dream) company"
        # Round 40 (daily mirror training 2026-12-25): "do you
        # remember my aim company" is the same recall ask.
        r"|do (you|u) remember my (aim|dream) company"
        # Round 42 (daily mirror training 2026-12-25): "tell me my
        # aim company" is the same recall ask.
        r"|tell me my (aim|dream) company"
        # Round 35: a bare key as a second clause.
        r"|my (aim|dream) company)"))
    if aim_q and "aim_company" not in skip:
        if memories.get("aim_company"):
            _answers.append(
                f"Your aim company is {memories['aim_company']} — you "
                "told me, and I saved it."
            )
        else:
            _answers.append(
                "You haven't told me your aim company yet — tell me in "
                "chat which company and I'll remember it."
            )
    branch_q = _leads(re.compile(
        r"(what is my branch|which branch am i in"
        # Round 34: "do u know my branch" is the same ask.
        r"|do (you|u) know my branch"
        # Round 40 (daily mirror training 2026-12-25): "do you
        # remember my branch" is the same recall ask.
        r"|do (you|u) remember my branch"
        # Round 42 (daily mirror training 2026-12-25): "tell me my
        # branch" is the same recall ask.
        r"|tell me my branch"
        # Round 35: a bare key as a second clause.
        r"|my branch)"))
    if branch_q and "branch" not in skip:
        if memories.get("branch"):
            _answers.append(
                f"Your branch is {memories['branch']} — you told me, "
                "and I saved it."
            )
        else:
            _answers.append(
                "You haven't told me your branch yet — tell me your "
                "branch in chat and I'll remember it."
            )
    # Round 119 (daily mirror training 2026-12-30): a year recall
    # answers from the saved key — before this, "which year am i
    # in" fell to the generic can't-do note even with the year saved.
    # Round 121 (daily mirror training 2026-12-30): a bare "year"
    # as a second clause ("what is my branch and year") — the
    # lookbehind keeps it to an "and year" tail, so "what year is
    # it" (a date question) never becomes a recall.
    year_q = _leads(re.compile(
        r"(what is my year|which year am i in"
        r"|do (you|u) know my year"
        r"|do (you|u) remember my year"
        r"|tell me my year"
        r"|my year|(?<=and )year\b)"))
    if year_q and "year" not in skip:
        if memories.get("year"):
            _answers.append(
                f"You are in {memories['year']} — you told me, "
                "and I saved it."
            )
        else:
            _answers.append(
                "You haven't told me your year yet — tell me in "
                "chat which year you are in and I'll remember it."
            )
    # 2026-12-27 (daily training): a birthday recall answers from
    # the saved key — before this, "when is my birthday" fell to the
    # generic can't-do note even with the birthday saved.
    birthday_q = _leads(re.compile(
        r"(when is my birthday|what is my birthday"
        r"|do (you|u) know my birthday"
        r"|do (you|u) remember my birthday"
        r"|tell me my birthday"
        r"|my birthday)"))
    if birthday_q and "birthday" not in skip:
        if memories.get("birthday"):
            _answers.append(
                f"Your birthday is {memories['birthday']} — you told me, "
                "and I saved it."
            )
        else:
            _answers.append(
                "You haven't told me your birthday yet — tell me in "
                "chat when it is and I'll remember it."
            )
    if _answers:
        return " ".join(_answers)
    all_q = _leads(re.compile(
        r"(what do you remember( about me)?"
        r"|what did i ask you to remember"
        r"|what you remember( about me)?"
        # Round 47 (daily mirror training 2026-12-25): "tell me
        # everything you know about me" is the same recall-all ask.
        r"|tell me everything you know about me"
        r"|tell me all you know about me"
        r"|everything you know about me"
        # Round 48 (daily mirror training 2026-12-25): "u remember
        # what i told u yesterday" is the same recall-all ask.
        r"|what i told (you|u)( yesterday)?"
        r"|what did i tell (you|u)( yesterday)?"
        r"|list what you remember|what have i told you to remember"
        r"|what do you know about me|tell me what you remember"
        # Round 29 (daily mirror training 2026-12-31, 11 AM hour):
        # "what did you save about me" is the same recall-all ask.
        r"|what did you save about me)"))
    # Round 36/37: "forget everything" in this sentence means the
    # recall below answers from nothing saved, not from the old
    # facts still in the memories dict — but only when a recall
    # question was actually asked; a bare "forget everything"
    # answers nothing extra.
    if "all" in skip and (
        name_q or college_q or aim_q or branch_q or all_q
    ):
        return (
            "I don't remember anything about you yet — tell me "
            "something in chat, like your name, and I'll save it."
        )
    if all_q:
        rendered = format_memories(memories)
        if rendered:
            return f"I remember this about you: {rendered}."
        return (
            "I don't remember anything about you yet — tell me "
            "something in chat, like your name, and I'll save it."
        )
    return None


# --- Follow-up resolution -------------------------------------------------
# A follow-up names no job of its own — it points at the last one.
# The last task is {"instruction": str, "steps": [{"tool", "args"}],
# "results": [step-result dicts as saved by _save_task]}.

def _strip_polite(norm):
    """Drop the polite wrapping ("could you ... please") so a follow-up
    or a memory question matches its core phrase in any style.
    Round 122 (daily mirror training 2026-12-30): both strips
    repeat — the planner normalises "pls" to "please", so a double
    wrapper arrives as "please please" and a single strip left one
    behind, breaking the recall's lead check. The trailing strip
    also takes ", please do it fast", like the planner's _bare."""
    norm = re.sub(
        r"^((could you |can you |please |kindly |could you please ))+",
        "", norm)
    norm = re.sub(
        r"((,)? please do it fast|(,)? please|\s+pls)+$", "", norm)
    return norm.strip()

_REPEAT_RES = (
    re.compile(r"(read|show|open)( it| that file| the same file)? again", re.I),
    re.compile(r"(repeat|do) (the )?(last|same) (job|one|thing)", re.I),
    re.compile(r"(do it|try it|do that) again", re.I),
    re.compile(r"same as before|same to same|phir se wahi|ek aur baar|one more please", re.I),
    re.compile(r"(read|show) the same file again", re.I),
    re.compile(r"wahi wala kaam phir karo|last wala phir karo|same file read karo phir se", re.I),
)

_RETARGET_RE = re.compile(
    r"((do the same|same thing|same|again|do it)( for)?|(now )?do it for)"
    r"\s+(?P<target>[\w-]+)( too)?\s*$", re.I)
_RETARGET_REPO_RE = re.compile(
    r"(do the same|same|again|do it|same thing) for (?P<target>[\w-]+) repo", re.I)

_ORDINALS = {"first": 0, "second": 1, "third": 2, "fourth": 3, "fifth": 4}
_NTH_RE = re.compile(
    r"(read|show|open)( me)? the (first|second|third|fourth|fifth) (one|repo)"
    r"('s|s)?( readme)?", re.I)
_NTH_BARE_RE = re.compile(
    r"(the )?(first|second|third|fourth|fifth) (one|repo)('s|s)? readme", re.I)


def _nth_index(norm):
    """Ordinal index for "read the second one's readme" (verb form)
    or "second one's readme" (bare form), else None."""
    m = _NTH_RE.fullmatch(norm)
    if m:
        return _ORDINALS[m.group(3)]
    m = _NTH_BARE_RE.fullmatch(norm)
    if m:
        return _ORDINALS[m.group(2)]
    return None


def _target_token(last_task):
    """The word in the last instruction that names its target: the
    repo first, then the listed username, else None."""
    for step in last_task.get("steps") or []:
        args = step.get("args") or {}
        if args.get("repo"):
            return args["repo"]
    for step in last_task.get("steps") or []:
        args = step.get("args") or {}
        if args.get("username"):
            return args["username"]
    return None


def resolve_followup(instruction, last_task):
    """Rewrite a follow-up against the last task, or None when it
    cannot be resolved (no last task, no target to swap in)."""
    if not last_task or not last_task.get("instruction"):
        return None
    norm = re.sub(r"[?!]+", " ", (instruction or "").strip().lower())
    norm = re.sub(r"\s+", " ", norm).strip()
    norm = _strip_polite(norm)
    last_instruction = last_task["instruction"]
    # Repeat: the last job, exactly as asked.
    if any(rx.fullmatch(norm) for rx in _REPEAT_RES):
        return last_instruction
    # The Nth repo from the last list: "read the second one's readme".
    nth = _nth_index(norm)
    if nth is not None:
        owner, name = _nth_repo(last_task, nth)
        if owner and name:
            return f"read the README of {owner}/{name}"
        return None
    # Round 40 (daily mirror training 2026-12-25): a bare ordinal
    # after a list ("and the third one") means the same as "read the
    # third one's readme" — the list is what the user is picking
    # from. With no list in the last task it stays unresolved, and
    # the planner asks which one instead.
    # Round 100 (daily mirror training 2026-12-28): the "now" lead
    # ("now the first one") is the same pick — without it, a list
    # in context answered "no list to pick from" for a list that
    # was right there.
    # Round 105 (daily mirror training 2026-12-29): the "what
    # about" lead ("what about the second one") is the same pick.
    # Round 107 (daily mirror training 2026-12-29): "what about
    # the first" — the trailing "one" is optional too.
    _bare = re.fullmatch(
        r"(and |now |what about )?(the )?(first|second|third|fourth|fifth)( one| repo)?",
        norm,
    )
    if _bare:
        owner, name = _nth_repo(last_task, _ORDINALS[_bare.group(3)])
        if owner and name:
            return f"read the README of {owner}/{name}"
        return None
    # Retarget: the same job, a different repo/user.
    target = None
    m = _RETARGET_RE.fullmatch(norm) or _RETARGET_REPO_RE.fullmatch(norm)
    if m:
        target = m.group("target")
    if target:
        old = _target_token(last_task)
        if old and re.search(rf"\b{re.escape(old)}\b", last_instruction, re.I):
            return re.sub(rf"\b{re.escape(old)}\b", target, last_instruction,
                          count=1, flags=re.I)
        # "list my repos" names no repo or user in its args — the
        # target replaces "my".
        if re.search(r"\bmy\b", last_instruction, re.I):
            return re.sub(r"\bmy\b", target, last_instruction, count=1, flags=re.I)
        return None
    return None


def _nth_repo(last_task, idx):
    """(owner, repo name) for the Nth repo of the last list result."""
    for result in last_task.get("results") or []:
        if not isinstance(result, dict):
            continue
        rows = result.get("result")
        if not isinstance(rows, list) or not rows:
            continue
        if not all(isinstance(r, dict) and r.get("name") for r in rows):
            continue
        if idx >= len(rows):
            return None, None
        owner = (result.get("args") or {}).get("username") or "HARI30015"
        return owner, rows[idx]["name"]
    return None, None
