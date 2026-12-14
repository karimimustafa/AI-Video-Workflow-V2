"""Machine settings: config/settings.toml, overridden by config/settings.local.toml (git-ignored).

Relative paths in the settings are resolved from the repository root, so commands work from any folder.
"""
from __future__ import annotations

import copy
import ipaddress
import os
import tomllib
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(os.environ.get("VIDEOFLOW_ROOT") or Path(__file__).resolve().parents[2])


class SettingsError(ValueError):
    pass


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def check_host(url: str, remote_ok: bool = False) -> str:
    """The Ollama address must be http(s) and, unless remote_ok, on this machine (loopback). Returns it unchanged."""
    u = urllib.parse.urlparse(str(url))
    if u.scheme not in ("http", "https") or not u.hostname:
        raise SettingsError(f"Ollama address '{url}' must start with http:// or https://")
    host = u.hostname.lower()
    try:
        local = ipaddress.ip_address(host).is_loopback
    except ValueError:
        local = host == "localhost"
    if not (local or remote_ok):
        raise SettingsError(f"Ollama address '{url}' is not on this machine. Footage text must stay local; "
                            "set [models] ollama_remote_ok = true only for a server the team controls.")
    return str(url)


def is_cloud_model(name: str) -> bool:
    n = name.lower()
    return n.endswith(":cloud") or "-cloud" in n


@dataclass(frozen=True)
class Settings:
    raw: dict
    root: Path

    def get(self, section: str, key: str):
        try:
            return self.raw[section][key]
        except KeyError:
            raise SettingsError(f"settings: missing [{section}] {key}") from None

    def path(self, section: str, key: str) -> Path:
        p = Path(os.path.expanduser(str(self.get(section, key))))
        return p if p.is_absolute() else self.root / p

    def with_overrides(self, **sections: dict) -> "Settings":
        return Settings(_merge(self.raw, sections), self.root)


def load(path: str | Path | None = None, local: str | Path | None = None) -> Settings:
    base = Path(path) if path else ROOT / "config" / "settings.toml"
    try:
        raw = tomllib.loads(base.read_text(encoding="utf-8"))
    except OSError as e:
        raise SettingsError(f"{base}: cannot read ({e.strerror or e})") from e
    except tomllib.TOMLDecodeError as e:
        raise SettingsError(f"{base}: not valid TOML ({e})") from e
    loc = Path(local) if local else base.with_name("settings.local.toml")
    if loc.is_file():
        try:
            raw = _merge(raw, tomllib.loads(loc.read_text(encoding="utf-8")))
        except tomllib.TOMLDecodeError as e:
            raise SettingsError(f"{loc}: not valid TOML ({e})") from e
    s = Settings(raw, ROOT)
    check_host(s.get("models", "ollama_host"), bool(s.raw["models"].get("ollama_remote_ok", False)))
    for old in ("translator", "reviewer", "translator_prompt"):
        if old in s.raw.get("models", {}):
            raise SettingsError(f"settings: [models] {old} is no longer used (spec 005): set [models] llm instead")
    if is_cloud_model(s.get("models", "llm")):
        raise SettingsError(f"settings: [models] llm = '{s.get('models', 'llm')}' is a cloud model; only local models are allowed")
    return s
