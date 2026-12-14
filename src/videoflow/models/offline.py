"""Stand-in for the language model, for test runs without Ollama (`videoflow run --offline`).
Translations are the master text prefixed with the target language; every other answer changes nothing."""
from __future__ import annotations

import re

from .ollama import Usage


class OfflineLLM:
    model = "offline"

    def __init__(self):
        self.usage = Usage()

    def json(self, system: str, user: str, schema: dict) -> dict:
        self.usage.calls += 1
        if "translations" in schema.get("required", []):
            m = re.search(r"subtitles into ([^.\n]+)\.", system)
            lang = m.group(1) if m else "xx"
            blocks = re.findall(r"^(\d+) \(max \d+\): (.*)$", user, re.M)
            return {"translations": [{"block": int(k), "text": f"[{lang}] {t}"} for k, t in blocks]}
        return {key: [] if spec.get("type") == "array" else "" for key, spec in schema.get("properties", {}).items()}
