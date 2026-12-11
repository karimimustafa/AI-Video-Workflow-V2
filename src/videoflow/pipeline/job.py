"""What one job asks for, independent of where it came from (command line or a Trello card)."""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..house_rules import HouseRules

FORMAT_NAMES = ("horizontal", "vertical", "4x5")
_SAFE = re.compile(r"[^\w\- .]+", re.UNICODE)


class JobError(ValueError):
    pass


def safe_name(text: str, limit: int = 80) -> str:
    name = _SAFE.sub("", text).strip().replace(" ", "-")
    return re.sub(r"-{2,}", "-", name)[:limit].strip("-.") or "job"


@dataclass
class JobSpec:
    video: str
    start: float
    end: float
    name: str
    speaker: str = ""
    context: str = ""
    names: list[str] = field(default_factory=list)
    languages: list[str] = field(default_factory=list)
    spoken_language: str | None = None   # force instead of detecting
    questions: bool = False              # mark journalist questions yellow
    burn: str | list[str] = "source"     # "source" | "all" | "none" | [tags]
    formats: list[str] = field(default_factory=lambda: ["horizontal", "vertical"])
    focus_x: str = "auto"                # "auto" | "centre" | "0.35"
    margin_v: float | None = None
    subtitles: bool = True               # False: language-free cut down, no transcript, SRTs or burned text
    card: dict = field(default_factory=dict)   # Trello card id, url, placeholder... when the job came from a card

    def validate(self, rules: HouseRules, duration: float) -> None:
        if not Path(self.video).is_file():
            raise JobError(f"source video not found: {self.video}")
        if not 0 <= self.start < self.end <= duration + 0.05:
            raise JobError(f"cut {self.start:.2f}-{self.end:.2f}s is outside the video (0-{duration:.2f}s)")
        self.languages = list(dict.fromkeys(rules.tag(l) for l in self.languages)) or list(rules.tags)
        if self.spoken_language:
            self.spoken_language = rules.tag(self.spoken_language)
        bad = [f for f in self.formats if f not in FORMAT_NAMES]
        if bad or not self.formats:
            raise JobError(f"unknown format(s) {bad}; use {', '.join(FORMAT_NAMES)}")
        if isinstance(self.burn, list):
            self.burn = [rules.tag(l) for l in self.burn]
        elif self.burn not in ("source", "all", "none"):
            raise JobError("burn must be source, all, none or a list of languages")
        if self.focus_x not in ("auto", "centre"):
            try:
                if not 0 <= float(self.focus_x) <= 1:
                    raise ValueError
            except ValueError:
                raise JobError("focus_x must be auto, centre or a number from 0 to 1") from None
        self.name = safe_name(self.name)

    def burn_languages(self, source: str | None) -> list[str]:
        if self.burn == "none" or not self.subtitles or not source:
            return []
        if self.burn == "source":
            return [source]
        if self.burn == "all":
            return [source] + [l for l in self.languages if l != source]
        return list(self.burn)

    def to_dict(self) -> dict:
        return asdict(self)
