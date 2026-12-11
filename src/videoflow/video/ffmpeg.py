"""ffmpeg and ffprobe: probing, audio extraction, frame-accurate cuts, and the video encoder choice."""
from __future__ import annotations

import functools
import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path


def need(tool: str) -> str:
    path = shutil.which(tool)
    if not path:
        raise RuntimeError(f"{tool} not found: run videoflow through Pixi (pixi run ...) after pixi install --locked")
    return path


def run(cmd: list[str], what: str, cwd: str | Path | None = None) -> subprocess.CompletedProcess:
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=cwd)
    if r.returncode:
        raise RuntimeError(f"{what} failed: {r.stderr.strip()[-400:]}")
    return r


def probe(path: str | Path) -> dict:
    r = run([need("ffprobe"), "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
            f"ffprobe on {Path(path).name}")
    d = json.loads(r.stdout)
    v = next((s for s in d["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in d["streams"] if s["codec_type"] == "audio"), None)
    dur = float(d.get("format", {}).get("duration", 0) or 0)
    if not v:
        return {"w": 0, "h": 0, "fps": "25/1", "fps_num": 25.0, "has_audio": a is not None, "duration": dur}
    fr = v.get("avg_frame_rate") or v.get("r_frame_rate") or "25/1"
    num, den = (fr.split("/") + ["1"])[:2]
    fps = float(num) / float(den) if float(den or 0) else 25.0
    if not 5 < fps < 121:
        fps, fr = 25.0, "25/1"
    return {"w": int(v["width"]), "h": int(v["height"]), "fps": fr, "fps_num": fps, "has_audio": a is not None,
            "duration": float(v.get("duration") or dur)}


def duration(path: str | Path) -> float:
    return probe(path)["duration"]


def extract_audio(src: str | Path, wav: str | Path, start: float | None = None, end: float | None = None) -> None:
    cmd = [need("ffmpeg"), "-y", "-loglevel", "error"]
    if start:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", str(src)]
    if end is not None:
        cmd += ["-t", f"{end - (start or 0):.3f}"]
    run(cmd + ["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)], "audio extraction")


@dataclass(frozen=True)
class Encoder:
    """Ordered encoder attempts; the first that works is used, libx264 is always the last resort."""
    choice: str = "auto"
    crf: int = 18
    vt_bitrate: str = "12M"

    def attempts(self) -> list[tuple[str, list[str]]]:
        x264 = ("libx264", ["-c:v", "libx264", "-crf", str(self.crf), "-preset", "medium", "-profile:v", "high"])
        nvenc = ("h264_nvenc", ["-c:v", "h264_nvenc", "-cq", str(self.crf), "-preset", "p5", "-profile:v", "high"])
        vt = ("h264_videotoolbox", ["-c:v", "h264_videotoolbox", "-b:v", self.vt_bitrate, "-maxrate", self.vt_bitrate,
                                    "-profile:v", "high", "-allow_sw", "1"])
        if self.choice == "videotoolbox":
            return [vt, x264]
        if self.choice == "nvenc" or (self.choice == "auto" and "h264_nvenc" in available_encoders()):
            return [nvenc, x264]
        if self.choice in ("auto", "libx264"):
            return [x264]
        raise ValueError(f"settings: [video] encoder must be auto, libx264, videotoolbox or nvenc, not '{self.choice}'")


@functools.lru_cache(maxsize=1)
def available_encoders() -> str:
    return subprocess.run([need("ffmpeg"), "-hide_banner", "-encoders"], capture_output=True, text=True).stdout


def cut(src: str | Path, dst: str | Path, start: float, end: float, crf: int = 18) -> None:
    """Frame-accurate cut, re-encoded with x264 at high quality (it is the master for all later renders)."""
    run([need("ffmpeg"), "-y", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", str(src), "-t", f"{end - start:.3f}",
         "-c:v", "libx264", "-crf", str(max(1, crf - 2)), "-preset", "fast", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)], "cut")
