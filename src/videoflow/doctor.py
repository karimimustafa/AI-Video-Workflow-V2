"""`videoflow check`: is this machine ready? Each line says what to do when something is missing."""
from __future__ import annotations

import importlib.util
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

from . import house_rules
from .models.ollama import local_models
from .settings import Settings
from .speech.whisper import apple_silicon
from .video import reframe


def _memory_gb() -> float | None:
    try:
        if sys.platform == "darwin":
            return int(subprocess.run(["/usr/sbin/sysctl", "-n", "hw.memsize"], capture_output=True, text=True).stdout) / 2**30
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
    except (ValueError, OSError):
        return None


_PYPI = re.compile(r"^- pypi: (?!\.)\S+\n  name: (\S+)\n  version: (\S+)", re.M)


def locked_pypi(lock: Path) -> dict[str, set[str]]:
    """PyPI package name -> versions in pixi.lock (all platforms and environments)."""
    out: dict[str, set[str]] = {}
    for name, version in _PYPI.findall(lock.read_text(encoding="utf-8")):
        out.setdefault(name.lower(), set()).add(version.strip("'\""))
    return out


def lock_mismatches(lock: Path) -> list[str]:
    """Installed packages whose version is not the one in pixi.lock."""
    from importlib import metadata
    out = []
    for name, versions in sorted(locked_pypi(lock).items()):
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            continue    # e.g. a dev-only or Mac-only package in another environment
        if have not in versions:
            out.append(f"{name} {have} (lock: {', '.join(sorted(versions))})")
    return out


def run(s: Settings, out=print) -> bool:
    ok = True

    def line(good, label, detail="", required=True):
        nonlocal ok
        ok &= bool(good) or not required
        out(f"[{'OK ' if good else ('FIX' if required else '---')}] {label}{': ' + detail if detail else ''}")

    line(sys.version_info >= (3, 11), "Python", sys.version.split()[0])
    mem = _memory_gb()
    line(True, "Machine", f"{platform.system()} {platform.machine()}"
         + (", Apple Silicon" if apple_silicon() else "") + (f", {mem:.0f} GB memory" if mem else ""))
    if sys.platform == "darwin":
        ver = platform.mac_ver()[0]
        line(ver and int(ver.split(".")[0]) >= 14, "macOS", ver + ("" if ver and int(ver.split(".")[0]) >= 14 else ": 14 or newer is needed"))
    lock = s.root / "pixi.lock"
    in_pixi = bool(os.environ.get("PIXI_ENVIRONMENT_NAME"))
    line(in_pixi, "Pixi environment", os.environ.get("PIXI_ENVIRONMENT_NAME", "") if in_pixi
         else "not running inside it: use `pixi run check` (setup: bash scripts/setup_mac.sh)")
    if lock.is_file():
        diff = lock_mismatches(lock)
        line(not diff, "Python packages match pixi.lock", "" if not diff else
             f"{len(diff)} differ, e.g. {'; '.join(diff[:3])}. Run: pixi install --locked")
    ff = shutil.which("ffmpeg")
    from_env = bool(ff) and Path(ff).resolve().is_relative_to(Path(sys.prefix).resolve())
    line(ff, "ffmpeg", ("from the Pixi environment" if from_env else f"{ff} (not the locked one: use `pixi run`)")
         if ff else "missing: pixi install --locked")
    if ff:
        filters = subprocess.run([ff, "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        encoders = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
        line(" ass " in filters, "ffmpeg subtitles (libass)", "" if " ass " in filters else "this ffmpeg has no libass; brew install ffmpeg")
        line("libx264" in encoders, "ffmpeg x264 encoder")
        line("h264_videotoolbox" in encoders, "ffmpeg VideoToolbox encoder", "optional ([video] encoder = \"videotoolbox\")", required=False)
    try:
        hr = house_rules.get()
        line(True, "House rules", f"{', '.join(hr.tags)} (version {hr.version})")
    except house_rules.RulesError as e:
        line(False, "House rules", str(e))
    backend = str(s.get("speech", "backend"))
    if backend == "auto":
        backend = "mlx" if apple_silicon() else "openai"
    mod = "mlx_whisper" if backend == "mlx" else "whisper"
    line(importlib.util.find_spec(mod) is not None, f"Whisper ({backend})",
         "installed" if importlib.util.find_spec(mod) else "missing: pixi install --locked")
    host = s.get("models", "ollama_host")
    try:
        models = local_models(host, remote_ok=bool(s.raw["models"].get("ollama_remote_ok", False)))
        line(True, "Ollama", host)
        for role in ("translator", "reviewer"):
            name = s.get("models", role)
            have = name in models or f"{name}:latest" in models
            line(have, f"Model for {role}", name if have else f"{name} not pulled: ollama pull {name}")
    except OSError:
        line(False, "Ollama", f"not reachable at {host}: start the Ollama app (brew install ollama)")
    line(reframe.MODEL.exists(), "Face model (YuNet)", str(reframe.MODEL.name))
    line(importlib.util.find_spec("cv2") is not None, "OpenCV", "" if importlib.util.find_spec("cv2") else "pixi install --locked")
    fonts = s.path("video", "fonts_dir")
    try:
        font = house_rules.get().burn["font"].lower().split()[0]
    except house_rules.RulesError:
        font = "formular"
    found = fonts.is_dir() and any(font in f.name.lower() for f in fonts.iterdir())
    line(found, "Subtitle font", f"{font} in {fonts}" if found else f"put the licensed {font} font file in {fonts}", required=False)
    from .trello.board import read_env
    creds = (os.environ.get("TRELLO_API_KEY") or read_env().get("TRELLO_API_KEY")) and \
            (os.environ.get("TRELLO_TOKEN") or read_env().get("TRELLO_TOKEN"))
    line(bool(creds), "Trello credentials", "set" if creds else "only needed for the worker: copy .env.example to .env", required=False)
    out("\nReady." if ok else "\nFix the lines marked FIX, then run `videoflow check` again.")
    return ok
