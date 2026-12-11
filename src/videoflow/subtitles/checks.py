"""House-rule checks on a subtitle file, and deterministic typography fixes.

Errors make a file unusable: block count or timecodes differ from the master, more than 2 lines, a line over
the hard limit, blank or overlapping blocks, question colour differing from the master.
Warnings need a person's eye: reading speed, numbers or required names missing, repeated blocks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..house_rules import HouseRules, get as house
from .srt import Cue

NBSP = " "


@dataclass(frozen=True)
class Issue:
    level: str      # "error" | "warn"
    block: int      # 1-based; 0 = whole file
    message: str
    kind: str = ""  # length, speed (above hard_cps), pace (above warn_cps), number, name, timing, colour, blank, count, repeat

    def __str__(self) -> str:
        return f"[{self.level.upper()}] {'block ' + str(self.block) if self.block else 'file'}: {self.message}"


def numbers(s: str) -> set[str]:
    return {n.replace(",", ".") for n in re.findall(r"\d+(?:[.,]\d+)?", s)}


def missing_names(source: str, target: str, names: list[str]) -> list[str]:
    """Required names that appear in the master block but not in the translation."""
    return [n for n in names if n.lower() in source.lower() and n.lower() not in target.lower()]


def check(cues: list[Cue], master: list[Cue] | None = None, names: list[str] | None = None,
          rules: HouseRules | None = None, tol: float = 0.0015) -> list[Issue]:
    r = rules or house()
    if not cues:
        return [Issue("error", 0, "no blocks", "count")]
    issues: list[Issue] = []
    if master is not None and len(cues) != len(master):
        issues.append(Issue("error", 0, f"{len(cues)} blocks, the master has {len(master)}", "count"))
    prev = None
    for i, c in enumerate(cues, 1):
        if not c.flat:
            issues.append(Issue("error", i, "blank block", "blank"))
            continue
        if c.end <= c.start:
            issues.append(Issue("error", i, "end is not after start", "timing"))
        if i > 1 and c.start < cues[i - 2].end - tol:
            issues.append(Issue("error", i, "overlaps the previous block", "timing"))
        if c.flat == prev:
            issues.append(Issue("warn", i, "same text as the previous block", "repeat"))
        prev = c.flat
        if len(c.lines) > r.max_lines:
            issues.append(Issue("error", i, f"{len(c.lines)} lines (max {r.max_lines})", "length"))
        for ln in c.lines:
            if len(ln) > r.hard_chars:
                issues.append(Issue("error", i, f"line of {len(ln)} characters (max {r.hard_chars})", "length"))
        cps = len(c.flat) / c.duration if c.duration > 0 else float("inf")
        if cps > r.hard_cps:
            issues.append(Issue("warn", i, f"{cps:.1f} characters per second: hard to read (above {r.hard_cps:g})", "speed"))
        elif cps > r.warn_cps:
            issues.append(Issue("warn", i, f"{cps:.1f} characters per second (above {r.warn_cps:g})", "pace"))
        if master is not None and i <= len(master):
            m = master[i - 1]
            if abs(m.start - c.start) > tol or abs(m.end - c.end) > tol:
                issues.append(Issue("error", i, "timecode differs from the master", "timing"))
            if (m.color or None) != (c.color or None):
                issues.append(Issue("error", i, "question colour differs from the master", "colour"))
            lost = numbers(m.flat) - numbers(c.flat)
            if lost:
                issues.append(Issue("warn", i, f"numbers from the master missing: {', '.join(sorted(lost))}", "number"))
            for n in missing_names(m.flat, c.flat, names or []):
                issues.append(Issue("warn", i, f"name '{n}' from the master is missing", "name"))
    return issues


def typography(text: str, tag: str) -> str:
    """Fixes models often miss: French spacing and quotes, German quotes, Italian spacing."""
    if tag == "fr":
        text = re.sub(r"[  ]*([:?!;])", NBSP + r"\1", text)
        text = re.sub(NBSP + r"([:?!;])(?=\d)", r"\1", text)          # times such as 10:30
        text = re.sub(r'"\s*([^"]+?)\s*"', "«" + NBSP + r"\1" + NBSP + "»", text)
        text = re.sub(r"«\s*", "«" + NBSP, text)
        text = re.sub(r"\s*»", NBSP + "»", text)
        text = re.sub(r"^" + NBSP + r"([:?!;])", r"\1", text, flags=re.M)
    elif tag == "de":
        text = re.sub(r'"\s*([^"]+?)\s*"', "„" + r"\1" + "“", text)
    elif tag == "it":
        text = re.sub(r"[  ]+([:?!])", r"\1", text)
    return text
