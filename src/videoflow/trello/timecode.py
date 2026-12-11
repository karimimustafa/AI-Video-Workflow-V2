"""Timecodes as editors type them on cards.

  SS, SS.mmm            seconds
  MM:SS(.mmm)           minutes, seconds
  HH:MM:SS(.mmm)        hours, minutes, seconds            (three_part = "hms", default)
  MM:SS:FF              minutes, seconds, frames            (three_part = "msf")
  HH:MM:SS:FF / ;FF     hours, minutes, seconds, frames

Three-part values are ambiguous ("00:30:00" is 30 minutes or 30 seconds), so the reading is a setting and
the result says when a value was ambiguous.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

_TC = re.compile(r"^\s*(\d{1,3}(?:[:;]\d{1,2}){0,3})(?:[.,](\d{1,3}))?\s*$")
_IN_TEXT = re.compile(r"(?<![\d:])\d{1,2}:\d{2}(?:[:;]\d{2}){0,2}(?:[.,]\d{1,3})?(?![\d:])")


@dataclass(frozen=True)
class Timecode:
    raw: str
    seconds: float
    ambiguous: bool = False

    def __str__(self) -> str:
        return hms(self.seconds)


def parse(value: str, three_part: str = "hms", fps: float = 25) -> Timecode:
    m = _TC.match(str(value or ""))
    if not m:
        raise ValueError(f"not a timecode: {value!r}")
    parts = [int(p) for p in re.split(r"[:;]", m.group(1))]
    frac = float("0." + m.group(2)) if m.group(2) else 0.0
    ambiguous = False
    if len(parts) == 1:
        secs = parts[0] + frac
    elif len(parts) == 2:
        _ok(parts[1] < 60, value)
        secs = parts[0] * 60 + parts[1] + frac
    elif len(parts) == 3:
        ambiguous = frac == 0.0
        if three_part == "msf" and not frac:
            mm, ss, ff = parts
            _ok(ss < 60 and ff < fps, value)
            secs = mm * 60 + ss + ff / fps
        else:
            hh, mm, ss = parts
            _ok(mm < 60 and ss < 60, value)
            secs = hh * 3600 + mm * 60 + ss + frac
    else:
        hh, mm, ss, ff = parts
        _ok(mm < 60 and ss < 60 and ff < fps and not frac, value)
        secs = hh * 3600 + mm * 60 + ss + ff / fps
    return Timecode(str(value).strip(), round(secs, 3), ambiguous)


def _ok(cond: bool, value) -> None:
    if not cond:
        raise ValueError(f"timecode out of range: {value!r}")


def hms(seconds: float) -> str:
    whole = int(seconds)
    ms = int(round((seconds - whole) * 1000))
    h, rem = divmod(whole, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" + (f".{ms:03d}" if ms else "")


def find(text: str) -> list[str]:
    """Timecode-looking tokens in free text, in order (ignores '16:9')."""
    return _IN_TEXT.findall(text or "")
