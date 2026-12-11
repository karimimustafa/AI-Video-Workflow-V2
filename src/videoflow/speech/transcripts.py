"""Full-video transcripts, made once per source video and reused by every later cut of it.

A source is identified by its size and a hash of its first and last 4 MB, so a renamed or copied file is
still recognised. The cache records which Whisper backend and model made it; another one means a new run.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..video import ffmpeg


def video_key(path: str | Path, chunk: int = 4 * 1024 * 1024) -> str:
    p = Path(path)
    size = p.stat().st_size
    h = hashlib.sha256(str(size).encode())
    with open(p, "rb") as f:
        h.update(f.read(chunk))
        if size > chunk:
            f.seek(max(chunk, size - chunk))
            h.update(f.read(chunk))
    return h.hexdigest()[:16]


def words_between(words: list, start: float, end: float) -> list[tuple[float, float, str]]:
    """Words whose middle falls inside [start, end], shifted so the excerpt starts at 0."""
    out = []
    for s, e, w in words:
        mid = (s + e) / 2
        if start <= mid <= end:
            out.append((round(max(0.0, s - start), 3), round(min(end, e) - start, 3), w))
    return out


def get_or_make(video: str | Path, folder: str | Path, transcriber, allowed: tuple[str, ...], excerpt: tuple[float, float],
                language: str | None = None, prompt: str | None = None, before=None, redo: bool = False) -> dict:
    """Returns the transcript dict plus "cached" and "path". `before()` runs right before Whisper loads."""
    folder = Path(folder)
    key = video_key(video)
    path = folder / f"{Path(video).stem[:60]}_{key}.json"
    if path.exists() and not redo:
        t = json.loads(path.read_text(encoding="utf-8"))
        if t.get("backend") == transcriber.name and (language is None or t.get("language") == language):
            t["words"] = [tuple(w) for w in t["words"]]
            return {**t, "cached": True, "path": str(path)}
    folder.mkdir(parents=True, exist_ok=True)
    wav, probe = path.with_suffix(".wav"), path.with_suffix(".probe.wav")
    try:
        ffmpeg.extract_audio(video, wav)
        if language is None:
            ffmpeg.extract_audio(video, probe, excerpt[0], min(excerpt[1], excerpt[0] + 30))
        if before:
            before()
        t = transcriber.transcribe(str(wav), language, prompt, None if language else str(probe), allowed)
    finally:
        for f in (wav, probe):
            if f.exists():
                os.remove(f)
    t = {**t, "video": Path(video).name, "key": key, "duration": ffmpeg.duration(video)}
    path.write_text(json.dumps({**t, "words": [list(w) for w in t["words"]]}, ensure_ascii=False), encoding="utf-8")
    return {**t, "cached": False, "path": str(path)}
