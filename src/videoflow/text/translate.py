"""Subtitle translation with the workflow's one language model (Gemma 3).

The model gets the house rules (role, style, football glossary, names) and the master blocks, numbered, each
with its character budget, and answers in JSON: one translation per block number. Structure stays in code:
timecodes and question colours always come from the master, a block the model skips is asked for again once,
and a block still missing keeps the master text and is reported as an error. Typography and line breaks are
applied in code; blocks that still break a rule go to the rule-fix pass (review.fix_rules).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..house_rules import HouseRules
from ..subtitles.checks import typography
from ..subtitles.layout import wrap
from ..subtitles.srt import Cue

SCHEMA = {"type": "object", "required": ["translations"], "properties": {"translations": {"type": "array", "items": {
    "type": "object", "required": ["block", "text"], "properties": {"block": {"type": "integer"}, "text": {"type": "string"}}}}}}


@dataclass
class Draft:
    lang: str
    cues: list[Cue]
    untranslated: list[int] = field(default_factory=list)   # 1-based blocks left in the master language
    retried: list[int] = field(default_factory=list)        # blocks the model skipped the first time


def budget(cue: Cue, rules: HouseRules) -> int:
    """Characters a block may use: two lines, and no faster than the hard reading speed."""
    return int(min(rules.max_lines * rules.max_chars - 4, rules.hard_cps * cue.duration * 0.95))


def system_text(rules: HouseRules, src: str, tgt: str, names: list[str], context: str = "") -> str:
    return "\n".join(p for p in (
        rules.role,
        f"Translate {rules.name(src)} subtitles into {rules.name(tgt)}.",
        "Each numbered line is one subtitle block. Translate every block and keep its number: one translation per "
        "block, never merge, split or skip blocks. Translate the meaning, not word for word.",
        f"Each block shows its limit in characters (at most {rules.max_lines} lines of {rules.max_chars}). Condense "
        "when needed, but keep every name and every number.",
        "Lines marked 'context' are only there for meaning: do not translate them.",
        f"Football terms in {rules.name(tgt)}:\n{rules.jargon_for(tgt)}",
        f"Style for {rules.name(tgt)}: {rules.lang_style.get(tgt, '')}",
        rules.names_rule,
        f"Names (keep this spelling): {', '.join(names)}" if names else "",
        f"Context: {context}" if context else "",
    ) if p)


def _ask(llm, system: str, master: list[Cue], blocks: list[int], rules: HouseRules) -> dict[int, str]:
    lines = [f"context: {master[k - 1].flat}" for k in range(max(1, blocks[0] - 2), blocks[0])]
    lines += [f"{k} (max {budget(master[k - 1], rules)}): {master[k - 1].flat}" for k in blocks]
    d = llm.json(system, "\n".join(lines), SCHEMA)
    out = {}
    for t in d.get("translations") or []:
        if not isinstance(t, dict):
            continue
        try:
            k = int(t.get("block"))
        except (TypeError, ValueError):
            continue
        text = " ".join(str(t.get("text") or "").split())
        if k in blocks and text and k not in out:
            out[k] = text
    return out


def translate(master: list[Cue], src: str, tgt: str, llm, rules: HouseRules, names: list[str] = (),
              context: str = "", batch: int = 10) -> Draft:
    if src == tgt:
        return Draft(tgt, list(master))
    system = system_text(rules, src, tgt, list(names), context)
    got: dict[int, str] = {}
    retried: list[int] = []
    for i in range(0, len(master), batch):
        blocks = list(range(i + 1, min(i + batch, len(master)) + 1))
        got.update(_ask(llm, system, master, blocks, rules))
        missing = [k for k in blocks if k not in got]
        if missing:
            retried += missing
            got.update(_ask(llm, system, master, missing, rules))
    untranslated = [k for k in range(1, len(master) + 1) if k not in got]
    cues = [Cue(c.start, c.end, wrap(typography(got.get(k, c.flat), tgt), rules), c.color)
            for k, c in enumerate(master, 1)]
    return Draft(tgt, cues, untranslated, retried)
