"""Subtitle blocks and SRT files.

A Cue's text uses '\\n' between display lines and carries no tags; the journalist-question colour is a
separate field, written as <font color="#..."> in the file.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path

_TS = re.compile(r"(\d+):(\d\d):(\d\d)[,.](\d{1,3})\s*-->\s*(\d+):(\d\d):(\d\d)[,.](\d{1,3})")
_FONT = re.compile(r'<font\s+color\s*=\s*"?#?([0-9A-Fa-f]{6})"?\s*>')
_TAG = re.compile(r"</?font[^>]*>")


@dataclass(frozen=True)
class Cue:
    start: float
    end: float
    text: str
    color: str | None = None

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def flat(self) -> str:
        return " ".join(self.text.split()).strip()

    @property
    def lines(self) -> list[str]:
        return self.text.split("\n")

    def with_text(self, text: str) -> "Cue":
        return replace(self, text=text)


def timestamp(t: float) -> str:
    ms = round(max(0.0, t) * 1000)
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def _secs(h, m, s, ms) -> float:
    return int(h) * 3600 + int(m) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse(text: str) -> list[Cue]:
    text = text.lstrip("﻿").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    cues = []
    for n, block in enumerate(re.split(r"\n\s*\n", text), 1):
        lines = block.strip().split("\n")
        idx = 0 if _TS.search(lines[0]) else 1
        m = _TS.search(lines[idx]) if idx < len(lines) else None
        if not m:
            raise ValueError(f"SRT block {n}: no timestamp line")
        body = "\n".join(l.strip() for l in lines[idx + 1:] if l.strip())
        color = _FONT.search(body)
        g = m.groups()
        cues.append(Cue(_secs(*g[:4]), _secs(*g[4:]), _TAG.sub("", body).strip(), color.group(1).upper() if color else None))
    return cues


def dumps(cues: list[Cue]) -> str:
    out = []
    for i, c in enumerate(cues, 1):
        body = f'<font color="#{c.color}">{c.text}</font>' if c.color else c.text
        out.append(f"{i}\n{timestamp(c.start)} --> {timestamp(c.end)}\n{body}\n")
    return "\n".join(out)


def read(path: str | Path) -> list[Cue]:
    return parse(Path(path).read_text(encoding="utf-8-sig"))


def write(cues: list[Cue], path: str | Path) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(dumps(cues), encoding="utf-8", newline="\n")
