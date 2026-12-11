"""Subtitle translation with TranslateGemma.

TranslateGemma is tuned for one job: it gets its trained prompt and the text, nothing else (no rules, no
JSON). Structure stays in code: a batch of blocks goes in one per line and must come back as the same number
of lines; otherwise each block of the batch is translated on its own. Timecodes and question colours always
come from the master. House rules are applied afterwards (typography, wrapping) and checked by the reviewer.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..house_rules import HouseRules
from ..subtitles.checks import typography
from ..subtitles.layout import wrap
from ..subtitles.srt import Cue

_NUMBERING = re.compile(r"^\s*(?:\d+[.):]\s+|[-•]\s+)")


@dataclass
class Draft:
    lang: str
    cues: list[Cue]
    untranslated: list[int] = field(default_factory=list)   # 1-based blocks left in the master language
    single: list[int] = field(default_factory=list)         # blocks translated alone after a batch mismatch


def prompt_for(template: str, rules: HouseRules, src: str, tgt: str, text: str) -> str:
    return template.format(src_name=rules.name(src), src_code=src, tgt_name=rules.name(tgt), tgt_code=tgt, text=text)


def _lines(answer: str) -> list[str]:
    out = []
    for line in answer.replace("\r", "").split("\n"):
        line = _NUMBERING.sub("", line).strip().strip('"').strip()
        if line:
            out.append(line)
    return out


def translate(master: list[Cue], src: str, tgt: str, translator, rules: HouseRules, template: str,
              batch: int = 8) -> Draft:
    if src == tgt:
        return Draft(tgt, list(master))
    texts = [c.flat for c in master]
    out: list[str | None] = [None] * len(texts)
    single = []
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        got = None
        for _ in range(2):
            lines = _lines(translator.text(prompt_for(template, rules, src, tgt, "\n".join(chunk))))
            if len(lines) == len(chunk):
                got = lines
                break
            if len(chunk) == 1 and lines:
                got = [" ".join(lines)]
                break
        if got:
            out[i:i + len(chunk)] = got
            continue
        for j, text in enumerate(chunk, i):
            lines = _lines(translator.text(prompt_for(template, rules, src, tgt, text)))
            if lines:
                out[j] = " ".join(lines)
                single.append(j + 1)
    untranslated = [k + 1 for k, t in enumerate(out) if not t]
    cues = [Cue(c.start, c.end, wrap(typography(t or c.flat, tgt), rules), c.color) for c, t in zip(master, out)]
    return Draft(tgt, cues, untranslated, single)
