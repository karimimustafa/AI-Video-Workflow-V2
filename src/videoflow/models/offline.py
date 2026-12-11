"""Stand-ins for the two model roles, for test runs without Ollama (`videoflow run --offline`).
The translator prefixes each line with the target language; the reviewer changes nothing."""
from __future__ import annotations

import re

from .ollama import Usage


class OfflineTranslator:
    model = "offline-translator"

    def __init__(self):
        self.usage = Usage()

    def text(self, prompt: str) -> str:
        self.usage.calls += 1
        m = re.search(r"into ([^:\n]+):\n\n\n", prompt)
        lang = m.group(1) if m else "xx"
        body = prompt.split("\n\n\n", 1)[-1]
        return "\n".join(f"[{lang}] {line}" for line in body.split("\n"))


class OfflineReviewer:
    model = "offline-reviewer"

    def __init__(self):
        self.usage = Usage()

    def json(self, system: str, user: str, schema: dict) -> dict:
        self.usage.calls += 1
        out = {}
        for key, spec in schema.get("properties", {}).items():
            out[key] = [] if spec.get("type") == "array" else ""
        return out
