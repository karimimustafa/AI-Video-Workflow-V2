"""Line breaking and block building, to the house subtitle rules.

- wrap_lines: up to N balanced lines of at most `width` characters, never ending a line on a short word.
- blocks_from_words: Whisper words -> subtitle blocks of 1-6 s that fit two lines; a pause starts a new block.
- split_to_width: a block too long for a narrow format becomes consecutive sub-blocks, time shared by text.
"""
from __future__ import annotations

import re
from functools import lru_cache

from ..house_rules import HouseRules, get as house
from .srt import Cue

_PUNCT_END = re.compile(r"[.?!…;:,]$")


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def wrap_lines(text: str, width: int, max_lines: int = 2) -> list[str] | None:
    text = _norm(text)
    if len(text) <= width:
        return [text]
    words = text.split(" ")

    @lru_cache(maxsize=None)
    def options(start: int, left: int) -> tuple:
        if left == 1:
            line = " ".join(words[start:])
            return ((line,),) if len(line) <= width else ()
        out = []
        for i in range(start + 1, len(words)):
            first = " ".join(words[start:i])
            if len(first) > width:
                break
            out += [(first,) + rest for rest in options(i, left - 1)]
        return tuple(out)

    def penalty(ls: tuple) -> float:
        lens = [len(l) for l in ls]
        pen = max(lens) - min(lens) + (2 if len(ls) == 2 and lens[0] > lens[1] else 0)
        for l in ls[:-1]:
            last = l.rsplit(" ", 1)[-1]
            if len(last) <= 2 and not last.endswith((",", ".")):
                pen += 6
            if _PUNCT_END.search(l):
                pen -= 4
        return pen

    for n in range(2, max_lines + 1):
        found = options(0, n)
        if found:
            return list(min(found, key=penalty))
    return None


def wrap(text: str, rules: HouseRules | None = None) -> str:
    """House width first, then the hard limit; unchanged (one line) if nothing fits, so checks flag it."""
    r = rules or house()
    for w in (r.max_chars, r.hard_chars):
        ls = wrap_lines(text, w, r.max_lines)
        if ls:
            return "\n".join(ls)
    return _norm(text)


def fits(text: str, rules: HouseRules | None = None) -> bool:
    r = rules or house()
    lines = text.split("\n")
    return len(lines) <= r.max_lines and all(len(l) <= r.hard_chars for l in lines)


def blocks_from_words(words: list[tuple[float, float, str]], rules: HouseRules | None = None,
                      slack: float = 0.15) -> list[Cue]:
    r = rules or house()
    ws = [(s, e, w.strip()) for s, e, w in words if w.strip()]
    groups: list[list[tuple[float, float, str]]] = []
    cur: list[tuple[float, float, str]] = []

    def text(g):
        return " ".join(w for _, _, w in g)

    def close():
        if cur:
            groups.append(list(cur))
            cur.clear()

    def split_point(nxt: str) -> int:
        full = len(text(cur))
        for j in range(len(cur) - 1, 0, -1):          # last punctuation in the second half
            if _PUNCT_END.search(cur[j - 1][2]) and len(text(cur[:j])) >= 0.5 * full:
                return j
        k, following = len(cur), nxt
        for _ in range(2):                             # do not leave a short word or split a name
            if k <= 1:
                break
            last = cur[k - 1][2]
            if len(last) <= 3 or (last[:1].isupper() and following[:1].isupper()):
                following, k = last, k - 1
            else:
                break
        return k

    for w in ws:
        if cur:
            if w[0] - cur[-1][1] > r.gap_break:
                close()
            elif wrap_lines(text(cur + [w]), r.max_chars, r.max_lines) is None or w[1] - cur[0][0] > r.max_cue:
                k = split_point(w[2])
                rest = cur[k:]
                del cur[k:]
                close()
                cur.extend(rest)
        cur.append(w)
        t = text(cur)
        if (re.search(r"[.?!…]$", t) and len(t) >= 18) or (t.endswith(",") and len(t) >= 55):
            close()
    close()

    out = []
    for i, g in enumerate(groups):
        start, end = g[0][0], max(g[-1][1], g[0][0] + r.min_cue) + slack
        if i + 1 < len(groups) and end > groups[i + 1][0][0] - 0.04:
            end = max(start + 0.3, groups[i + 1][0][0] - 0.04)
        t = text(g)
        out.append(Cue(round(start, 3), round(end, 3), "\n".join(wrap_lines(t, r.max_chars, r.max_lines) or [t])))
    return out


def split_to_width(cues: list[Cue], width: int, max_lines: int = 2) -> list[Cue]:
    """For narrow formats: blocks that do not fit `width` become consecutive sub-blocks, split at punctuation
    where possible, with the block's time shared by the amount of text."""
    out: list[Cue] = []
    for c in cues:
        lines = wrap_lines(c.flat, width, max_lines)
        if lines:
            out.append(Cue(c.start, c.end, "\n".join(lines), c.color))
            continue
        words = c.flat.split()
        best = None
        for parts in range(2, 7):
            cands: list[list[str]] = []

            def rec(start: int, left: int, acc: list[str]):
                if left == 1:
                    part = " ".join(words[start:])
                    if wrap_lines(part, width, max_lines):
                        cands.append(acc + [part])
                    return
                for i in range(start + 1, len(words)):
                    part = " ".join(words[start:i])
                    if len(part) > width * max_lines:
                        break
                    if wrap_lines(part, width, max_lines):
                        rec(i, left - 1, acc + [part])

            rec(0, parts, [])
            if cands:
                def score(ps):
                    lens = [len(p) for p in ps]
                    pen = max(lens) - min(lens)
                    for p in ps[:-1]:
                        last = p.rsplit(" ", 1)[-1]
                        pen += -15 if _PUNCT_END.search(last) else (12 if len(last) <= 3 else 0)
                    return pen
                best = min(cands, key=score)
                break
        best = best or [c.flat]
        total, t = sum(len(p) for p in best) or 1, c.start
        for n, part in enumerate(best):
            end = c.end if n == len(best) - 1 else t + c.duration * len(part) / total
            out.append(Cue(round(t, 3), round(end, 3), "\n".join(wrap_lines(part, width, max_lines) or [part]), c.color))
            t = end
    return out
