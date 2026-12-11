"""Everything the reviewer model (Gemma) does with subtitles. Every answer is checked in code first.

review_master     fixes names, football terms, punctuation and mishearings in Whisper's master; marks
                  journalist questions (optional). A change that rewrites too much is listed, not applied.
fix_rules         rewrites translated blocks that break a house rule (too long, too fast, a required name or
                  number missing). A rewrite is applied only when it fixes the problem without a new one.
check_translation compares each translation with the master and only suggests fixes for the reviewer.
"""
from __future__ import annotations

import difflib

from ..house_rules import HouseRules
from ..subtitles.checks import Issue, check, missing_names, numbers, typography
from ..subtitles.layout import fits, wrap
from ..subtitles.srt import Cue


def _int(x):
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def _clean(x) -> str:
    return " ".join(str(x or "").split())


def system_text(rules: HouseRules, lang: str, *parts: str) -> str:
    return "\n".join(p for p in (rules.role, *parts,
                                 f"Football terms in {rules.name(lang)}:\n{rules.jargon_for(lang)}",
                                 f"Style for {rules.name(lang)}: {rules.lang_style.get(lang, '')}",
                                 rules.names_rule) if p)


# ----------------------------------------------------------------------------- master review
MASTER_SCHEMA = {"type": "object", "required": ["corrections", "questions", "doubtful"], "properties": {
    "corrections": {"type": "array", "items": {"type": "object", "required": ["block", "text", "reason"], "properties": {
        "block": {"type": "integer"}, "text": {"type": "string"}, "reason": {"type": "string"}}}},
    "questions": {"type": "array", "items": {"type": "integer"}},
    "doubtful": {"type": "array", "items": {"type": "object", "required": ["block", "word", "note"], "properties": {
        "block": {"type": "integer"}, "word": {"type": "string"}, "note": {"type": "string"}}}}}}


def _question_runs(cues: list[Cue], marked: list[int], gap: float = 0.5) -> tuple[list[int], list[int]]:
    """A journalist question is a run of marked blocks that ends with '?' and starts at the clip start or after
    a pause. Isolated marks inside an answer (rhetorical questions) are dropped. Returns (kept, dropped)."""
    runs: list[list[int]] = []
    for b in sorted(set(marked)):
        if runs and b == runs[-1][-1] + 1:
            runs[-1].append(b)
        else:
            runs.append([b])
    kept, dropped = [], []
    for run in runs:
        ends_q = cues[run[-1] - 1].flat.rstrip().rstrip('"»').endswith(("?", "؟"))
        clean_start = run[0] == 1 or cues[run[0] - 1].start - cues[run[0] - 2].end >= gap
        (kept if ends_q and clean_start else dropped).extend(run)
    return kept, dropped


def review_master(cues: list[Cue], lang: str, reviewer, rules: HouseRules, names: list[str], speaker: str = "",
                  context: str = "", questions: bool = False, batch: int = 15, min_similarity: float = 0.6):
    system = system_text(
        rules, lang,
        f"These are numbered blocks of a {rules.name(lang)} subtitle master made by speech recognition.",
        f"Speaker: {speaker}" if speaker else "",
        f"Context: {context}" if context else "",
        f"Known names (correct spelling): {', '.join(names)}" if names else "",
        "1. Fix proper names, football terms, punctuation and obvious mishearings. Do not reword correct text, "
        "do not merge or split blocks; give the full corrected text of each block you change.",
        ("2. List blocks where a JOURNALIST (another person) asks the speaker a question. The speaker's own "
         "rhetorical questions are not journalist questions. If unsure, leave it out." if questions
         else "2. Leave 'questions' empty."),
        "3. List words you are not sure about in 'doubtful'.")
    out = list(cues)
    log = {"corrections": [], "rejected": [], "questions": [], "questions_dropped": [], "doubtful": [],
           "questions_enabled": questions}
    proposed = []
    for i in range(0, len(cues), batch):
        lo, hi = i + 1, min(i + batch, len(cues))
        d = reviewer.json(system, "\n".join(f"{k}: {cues[k - 1].flat}" for k in range(lo, hi + 1)), MASTER_SCHEMA)
        for c in d.get("corrections") or []:
            b = _int(c.get("block")) if isinstance(c, dict) else None
            if b is None or not lo <= b <= hi:
                continue
            new, old = _clean(c.get("text")), cues[b - 1].flat
            if not new or new == old:
                continue
            entry = {"block": b, "before": old, "after": new, "reason": _clean(c.get("reason"))}
            fixed = wrap(typography(new, lang), rules)
            neighbours = [cues[n - 1].flat.lower() for n in (b - 1, b + 1) if 1 <= n <= len(cues)]
            if not fits(fixed, rules) or any(len(nb) >= 12 and nb in new.lower() for nb in neighbours):
                entry["reason"] = f"not applied: text does not fit this block. Model: {entry['reason']}"
                log["rejected"].append(entry)
            elif difflib.SequenceMatcher(None, old.lower(), new.lower()).ratio() < min_similarity:
                entry["reason"] = f"not applied: rewrites too much. Model: {entry['reason']}"
                log["rejected"].append(entry)
            else:
                out[b - 1] = out[b - 1].with_text(fixed)
                log["corrections"].append(entry)
        proposed += [b for b in map(_int, d.get("questions") or []) if b is not None and lo <= b <= hi]
        for x in d.get("doubtful") or []:
            b = _int(x.get("block")) if isinstance(x, dict) else None
            if b is not None and lo <= b <= hi and _clean(x.get("word")):
                log["doubtful"].append({"block": b, "word": _clean(x["word"]), "note": _clean(x.get("note"))})
    if questions:
        kept, dropped = _question_runs(out, proposed)
        for b in kept:
            out[b - 1] = Cue(out[b - 1].start, out[b - 1].end, out[b - 1].text, rules.question_color)
        log["questions"], log["questions_dropped"] = sorted(set(kept)), sorted(set(dropped))
    return out, log


# ------------------------------------------------------------------------------- rule fixes
FIX_SCHEMA = {"type": "object", "required": ["fixes"], "properties": {"fixes": {"type": "array", "items": {
    "type": "object", "required": ["block", "text"], "properties": {"block": {"type": "integer"}, "text": {"type": "string"}}}}}}
FIXABLE = ("length", "speed", "name", "number")


def _limit(c: Cue, rules: HouseRules) -> int:
    return int(min(rules.max_lines * rules.max_chars - 4, rules.hard_cps * c.duration * 0.95))


def _block_problems(k: int, cue: Cue, master: list[Cue], names: list[str], rules: HouseRules) -> list[Issue]:
    return [i for i in check([cue], None, None, rules) if i.kind in ("length", "speed")] + \
           [Issue("warn", k, f"name '{n}' is missing", "name") for n in missing_names(master[k - 1].flat, cue.flat, names)] + \
           [Issue("warn", k, f"numbers missing: {', '.join(sorted(numbers(master[k - 1].flat) - numbers(cue.flat)))}", "number")
            for _ in [0] if numbers(master[k - 1].flat) - numbers(cue.flat)]


def fix_rules(master: list[Cue], cues: list[Cue], src: str, tgt: str, reviewer, rules: HouseRules,
              names: list[str], skip: list[int] = (), rounds: int = 2) -> tuple[list[Cue], dict]:
    out = list(cues)
    log = {"fixed": [], "unfixed": []}
    system = system_text(
        rules, tgt,
        f"You correct {rules.name(tgt)} subtitle blocks that break the house rules. For each block you get the "
        f"{rules.name(src)} master, the current subtitle, its problems and a character limit.",
        "Rewrite only the listed blocks. Keep the meaning, every name and every number. Condense, never add. "
        "Give the full new text of each block on one line.")
    for _ in range(rounds):
        todo = {}
        for k, c in enumerate(out, 1):
            if k in skip:
                continue
            p = [x for x in _block_problems(k, c, master, names, rules) if x.kind in FIXABLE and not
                 (x.kind == "speed" and len(master[k - 1].flat) / max(master[k - 1].duration, 0.01) > rules.hard_cps)]
            if p:
                todo[k] = p
        if not todo:
            break
        user = "\n\n".join(f"Block {k}\nMaster: {master[k - 1].flat}\nSubtitle: {out[k - 1].flat}\n"
                           f"Problems: {'; '.join(x.message for x in p)}\nLimit: {_limit(out[k - 1], rules)} characters"
                           for k, p in todo.items())
        d = reviewer.json(system, user, FIX_SCHEMA)
        for f in d.get("fixes") or []:
            k = _int(f.get("block")) if isinstance(f, dict) else None
            text = _clean(f.get("text")) if isinstance(f, dict) else ""
            if k not in todo or not text:
                continue
            cand = out[k - 1].with_text(wrap(typography(text, tgt), rules))
            before = {x.kind for x in todo[k]}
            after = {x.kind for x in _block_problems(k, cand, master, names, rules)}
            if after < before or (after == before and "speed" in before and len(cand.flat) < len(out[k - 1].flat) and fits(cand.text, rules)):
                log["fixed"].append({"block": k, "before": out[k - 1].flat, "after": cand.flat, "problems": sorted(before)})
                out[k - 1] = cand
    for k, c in enumerate(out, 1):
        p = [x.message for x in _block_problems(k, c, master, names, rules) if x.kind in FIXABLE]
        if p and k not in skip:
            log["unfixed"].append({"block": k, "problems": p})
    return out, log


# ----------------------------------------------------------------------- translation check
CHECK_TYPES = ["meaning", "football term", "name", "number", "omission", "addition", "typography", "grammar"]
CHECK_SCHEMA = {"type": "object", "required": ["issues"], "properties": {"issues": {"type": "array", "items": {
    "type": "object", "required": ["block", "type", "problem", "suggestion"], "properties": {
        "block": {"type": "integer"}, "type": {"type": "string"}, "problem": {"type": "string"},
        "suggestion": {"type": "string"}}}}}}


def check_translation(master: list[Cue], cues: list[Cue], src: str, tgt: str, reviewer, rules: HouseRules,
                      names: list[str], context: str = "", batch: int = 12) -> list[dict]:
    system = system_text(
        rules, tgt,
        f"Compare {rules.name(tgt)} subtitles with the {rules.name(src)} master, block by block. Report only real "
        "errors: meaning, football terminology, names, numbers, omissions, additions, typography, grammar. "
        "Subtitles are condensed on purpose: condensing alone is not an error. Do not mention correct blocks.",
        f"Required names: {', '.join(names)}" if names else "",
        f"Context: {context}" if context else "",
        f"'type' is one of {CHECK_TYPES}. 'suggestion' is the full corrected block.")
    found = []
    for i in range(0, min(len(master), len(cues)), batch):
        lo, hi = i + 1, min(i + batch, len(master), len(cues))
        user = "\n".join(f"{k}: MASTER: {master[k - 1].flat}\n{k}: SUBTITLE: {cues[k - 1].flat}" for k in range(lo, hi + 1))
        d = reviewer.json(system, user, CHECK_SCHEMA)
        if not d:
            found.append({"block": 0, "type": "check", "problem": f"no readable answer for blocks {lo}-{hi}", "suggestion": ""})
        for it in d.get("issues") or []:
            b = _int(it.get("block")) if isinstance(it, dict) else None
            if b is not None and lo <= b <= hi and _clean(it.get("problem")):
                t = _clean(it.get("type")).lower()
                found.append({"block": b, "type": t if t in CHECK_TYPES else "other",
                              "problem": _clean(it["problem"]), "suggestion": _clean(it.get("suggestion"))})
    return found
