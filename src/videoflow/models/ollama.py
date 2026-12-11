"""Client for the local Ollama server. Two roles use it:

- translator (TranslateGemma): plain text in, plain text out, through `text()`;
- reviewer (Gemma): instructions plus a JSON schema, through `json()`; every answer is parsed and checked by
  the caller, never applied blindly.

Only the configured host is contacted, and check_host() allows only http(s) on this machine unless the
settings say otherwise (that is why the urlopen calls below carry "nosec B310"). Cloud models are refused.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from ..settings import Settings, SettingsError, check_host, is_cloud_model


class ModelError(RuntimeError):
    pass


@dataclass
class Usage:
    calls: int = 0
    seconds: float = 0.0


@dataclass
class Ollama:
    model: str
    host: str = "http://localhost:11434"
    num_ctx: int = 8192
    keep_alive: str = "10m"
    timeout: float = 300
    temperature: float = 0.1
    usage: Usage = field(default_factory=Usage)

    remote_ok: bool = False

    def __post_init__(self):
        if is_cloud_model(self.model):
            raise ModelError(f"refusing cloud model '{self.model}': text must stay on this machine")
        try:
            check_host(self.host, self.remote_ok)
        except SettingsError as e:
            raise ModelError(str(e)) from None

    # ------------------------------------------------------------------ calls
    def text(self, prompt: str) -> str:
        """One user message, no system prompt, plain-text answer (TranslateGemma's trained format)."""
        body = self._body([{"role": "user", "content": prompt}])
        return self._chat(body)

    def json(self, system: str, user: str, schema: dict) -> dict:
        """Instructions + content, answer constrained to `schema`. Returns {} when the answer is not a JSON object."""
        body = self._body([{"role": "system", "content": system}, {"role": "user", "content": user}])
        body["format"] = schema
        raw = self._chat(body)
        try:
            out = json.loads(raw)
        except ValueError:
            return {}
        return out if isinstance(out, dict) else {}

    # ---------------------------------------------------------------- plumbing
    def _body(self, messages: list[dict]) -> dict:
        return {"model": self.model, "stream": False, "keep_alive": self.keep_alive, "messages": messages,
                "options": {"temperature": self.temperature, "num_ctx": self.num_ctx}}

    def _chat(self, body: dict) -> str:
        t0 = time.time()
        raw = self._post("/api/chat", body)
        self.usage.calls += 1
        self.usage.seconds += time.time() - t0
        try:
            content = json.loads(raw)["message"]["content"]
        except (ValueError, KeyError, TypeError) as e:
            raise ModelError(f"unexpected answer from Ollama: {raw[:200]}") from e
        return re.sub(r"<think>.*?</think>", "", content, flags=re.S).strip()

    def _post(self, path: str, body: dict) -> str:
        req = urllib.request.Request(self.host.rstrip("/") + path, data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:  # nosec B310
                return r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            if e.code == 404 and "not found" in detail.lower():
                raise ModelError(f"model '{self.model}' is not pulled. Run: ollama pull {self.model}") from e
            raise ModelError(f"Ollama HTTP {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            raise ModelError(f"cannot reach Ollama at {self.host} ({e.reason}). Start the Ollama app.") from e


def local_models(host: str, timeout: float = 3, remote_ok: bool = False) -> list[str]:
    host = check_host(host, remote_ok)
    with urllib.request.urlopen(host.rstrip("/") + "/api/tags", timeout=timeout) as r:  # nosec B310
        return [m["name"] for m in json.loads(r.read()).get("models", [])]


def unload_all(host: str, remote_ok: bool = False) -> list[str]:
    """Ask Ollama to drop every loaded model, so Whisper gets the memory. Silent when Ollama is not running."""
    host = check_host(host, remote_ok)
    try:
        with urllib.request.urlopen(host.rstrip("/") + "/api/ps", timeout=3) as r:  # nosec B310
            loaded = [m["name"] for m in json.loads(r.read()).get("models", [])]
        for name in loaded:
            body = json.dumps({"model": name, "keep_alive": 0}).encode()
            req = urllib.request.Request(host.rstrip("/") + "/api/generate", data=body, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:  # nosec B310
                r.read()
        return loaded
    except (OSError, ValueError):
        return []


@dataclass
class Models:
    """The two model roles of a job."""
    translator: object
    reviewer: object

    @classmethod
    def from_settings(cls, s: Settings) -> "Models":
        kw = dict(host=s.get("models", "ollama_host"), num_ctx=int(s.get("models", "num_ctx")),
                  keep_alive=str(s.get("models", "keep_alive")), remote_ok=bool(s.raw["models"].get("ollama_remote_ok", False)))
        return cls(Ollama(s.get("models", "translator"), **kw), Ollama(s.get("models", "reviewer"), **kw))

    def summary(self) -> dict:
        return {role: {"model": m.model, "calls": m.usage.calls, "seconds": round(m.usage.seconds, 1)}
                for role, m in (("translator", self.translator), ("reviewer", self.reviewer))}
