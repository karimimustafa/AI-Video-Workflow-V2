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


def lock_mismatches(lock: Path) -> list[str]:
    """Installed packages that differ from the lock file (name==version lines)."""
    from importlib import metadata
    out = []
    for line in lock.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==([^\s;\\]+)", line)
        if not m:
            continue
        name, want = m.groups()
        try:
            have = metadata.version(name)
        except metadata.PackageNotFoundError:
            have = None
        if have != want:
            out.append(f"{name} {have or 'missing'} (lock: {want})")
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
    lock = s.root / "requirements" / ("mac.txt" if apple_silicon() else "ci.txt")
    if lock.is_file():
        diff = lock_mismatches(lock)
        line(not diff, "Python packages match the lock", lock.name if not diff else
             f"{len(diff)} differ, e.g. {'; '.join(diff[:3])}. Run: .venv/bin/pip install --require-hashes --no-deps -r requirements/{lock.name}")
    ff = shutil.which("ffmpeg")
    line(ff, "ffmpeg", "found" if ff else "missing. Mac: brew install ffmpeg")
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
         "installed" if importlib.util.find_spec(mod) else f"missing: pip install -e '.[{'mac' if backend == 'mlx' else 'torch'}]'")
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
    line(importlib.util.find_spec("cv2") is not None, "OpenCV", "" if importlib.util.find_spec("cv2") else "pip install -e .")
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
