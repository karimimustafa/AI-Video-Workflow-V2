"""The video team's house rules, loaded from house_rules/ and checked once.

languages.json    language tags, Whisper codes, display names
rules.json        role text, names rule, per-language style, football glossary (one column per language)
house_style.json  subtitle limits, reading speeds, burn style

These files belong to the video team: change them only with their approval. `version()` is a short hash of
the three files, written into every report so any output can be traced to the rules that made it.
"""
from __future__ import annotations

import functools
import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path

from .settings import ROOT

FILES = ("languages.json", "rules.json", "house_style.json")


class RulesError(ValueError):
    pass


def rules_dir() -> Path:
    return Path(os.environ.get("VIDEOFLOW_RULES_DIR") or ROOT / "house_rules")


@dataclass(frozen=True)
class HouseRules:
    tags: tuple[str, ...]
    whisper_to_tag: dict
    names: dict
    role: str
    names_rule: str
    lang_style: dict
    jargon: dict
    max_lines: int
    max_chars: int
    hard_chars: int
    min_cue: float
    max_cue: float
    gap_break: float
    question_color: str
    warn_cps: float
    hard_cps: float
    burn: dict
    version: str

    def tag(self, code: str) -> str:
        """'pt' -> 'pt-BR', 'EN' -> 'en-GB', 'de' -> 'de'. Raises on languages outside the house list."""
        c = code.strip().replace("_", "-")
        for t in self.tags:
            if c.lower() == t.lower():
                return t
        base = c.split("-")[0].lower()
        if base in self.whisper_to_tag:
            return self.whisper_to_tag[base]
        raise RulesError(f"language '{code}' is not one of the house languages: {', '.join(self.tags)}")

    def whisper_code(self, tag: str) -> str:
        return self.tag(tag).split("-")[0].lower()

    def name(self, tag: str) -> str:
        return self.names.get(tag, tag)

    def jargon_for(self, tag: str) -> str:
        return "\n".join(f"- {k}: {v[tag]}" for k, v in self.jargon.items() if tag in v)


def _need(d: dict, key: str, kind, file: str):
    if key not in d:
        raise RulesError(f"{file}: missing '{key}'")
    v = d[key]
    kinds = kind if isinstance(kind, tuple) else (kind,)
    if not isinstance(v, kinds) or (isinstance(v, bool) and bool not in kinds):
        raise RulesError(f"{file}: '{key}' has the wrong type ({type(v).__name__})")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and v <= 0 and key != "leading_px":
        raise RulesError(f"{file}: '{key}' must be greater than 0")
    return v


def _version(folder: Path) -> str:
    h = hashlib.sha256()
    for name in FILES:
        h.update((folder / name).read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:12]


def load(folder: str | Path | None = None) -> HouseRules:
    folder = Path(folder) if folder else rules_dir()
    raw = {}
    for name in FILES:
        try:
            raw[name] = json.loads((folder / name).read_text(encoding="utf-8"))
        except OSError as e:
            raise RulesError(f"{folder / name}: cannot read ({e.strerror or e})") from e
        except json.JSONDecodeError as e:
            raise RulesError(f"{folder / name}: not valid JSON ({e})") from e
    lang, rules, style = raw["languages.json"], raw["rules.json"], raw["house_style.json"]
    tags = _need(lang, "tags", list, "languages.json")
    w2t = _need(lang, "whisper_to_tag", dict, "languages.json")
    for code, t in w2t.items():
        if t not in tags:
            raise RulesError(f"languages.json: whisper_to_tag.{code} = '{t}' is not in tags")
    jargon = _need(rules, "jargon", dict, "rules.json")
    for term, cols in jargon.items():
        unknown = [t for t in cols if t not in tags]
        if unknown:
            raise RulesError(f"rules.json: jargon '{term}' has unknown languages {unknown}")
    sub = _need(style, "subtitles", dict, "house_style.json")
    speed = _need(style, "reading_speed", dict, "house_style.json")
    burn = _need(style, "burn", dict, "house_style.json")
    for k, kind in (("font", str), ("vertical_chars", int), ("vertical_margin", (int, float)), ("box_alpha", int),
                    ("leading_px", int), ("fade_out_frames", int)):
        _need(burn, k, kind, "house_style.json")
    hr = HouseRules(
        tags=tuple(tags), whisper_to_tag=dict(w2t), names=dict(_need(lang, "names", dict, "languages.json")),
        role=_need(rules, "role", str, "rules.json"), names_rule=_need(rules, "names_rule", str, "rules.json"),
        lang_style=dict(_need(rules, "lang_style", dict, "rules.json")), jargon=jargon,
        max_lines=_need(sub, "max_lines", int, "house_style.json"), max_chars=_need(sub, "max_chars", int, "house_style.json"),
        hard_chars=_need(sub, "hard_chars", int, "house_style.json"),
        min_cue=_need(sub, "min_cue_seconds", (int, float), "house_style.json"),
        max_cue=_need(sub, "max_cue_seconds", (int, float), "house_style.json"),
        gap_break=_need(sub, "gap_break_seconds", (int, float), "house_style.json"),
        question_color=_need(sub, "question_color", str, "house_style.json").upper().lstrip("#"),
        warn_cps=_need(speed, "warn_cps", (int, float), "house_style.json"),
        hard_cps=_need(speed, "hard_cps", (int, float), "house_style.json"),
        burn=dict(burn), version=_version(folder))
    if hr.hard_chars < hr.max_chars:
        raise RulesError("house_style.json: hard_chars must be at least max_chars")
    if hr.warn_cps > hr.hard_cps:
        raise RulesError("house_style.json: warn_cps must not exceed hard_cps")
    return hr


@functools.lru_cache(maxsize=1)
def get() -> HouseRules:
    return load()
