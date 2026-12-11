"""Speaker-following crop for narrow formats (9:16, 4:5), per camera shot.

Frames sampled 4 times a second (read through ffmpeg) go through OpenCV's YuNet face detector
(assets/models/face_detection_yunet_2023mar.onnx, opencv_zoo, MIT licence). Camera cuts come from frame
differences. Per shot, the crop centre is the area-weighted median position of the largest face. The crop
holds still inside a shot and moves only at a cut, as an editor would; shots without a face borrow the
nearest shot's position.
"""
from __future__ import annotations

import os
import subprocess

from ..settings import ROOT
from .ffmpeg import need, probe

os.environ.setdefault("OPENCV_LOG_LEVEL", "ERROR")
MODEL = ROOT / "assets" / "models" / "face_detection_yunet_2023mar.onnx"
FPS, CUT_DIFF, MIN_SHOT = 4.0, 28.0, 1.0


def weighted_median(picks: list[tuple[float, float]]) -> float | None:
    if not picks:
        return None
    picks, acc = sorted(picks), 0.0
    total = sum(a for _, a in picks)
    for x, a in picks:
        acc += a
        if acc >= total / 2:
            return round(x, 3)
    return round(picks[-1][0], 3)


def plan_shots(times: list[float], faces: list[list[tuple[float, float]]], cuts: list[int], end: float) -> list[dict]:
    """Per sampled frame: time and faces [(centre_x 0-1, area)]; cuts = indices where a shot starts."""
    bounds = [0] + [c for c in cuts if 0 < c < len(times)] + [len(times)]
    shots: list[dict] = []
    for a, b in zip(bounds, bounds[1:]):
        if b > a:
            picks = [max(f, key=lambda x: x[1]) for f in faces[a:b] if f]
            if shots:
                shots[-1]["end"] = times[a]
            shots.append({"start": 0.0 if not shots else times[a], "end": end, "focus_x": weighted_median(picks)})
    merged: list[dict] = []
    for s in shots:                                    # fold flashes and quick cutaways into the previous shot
        if merged and s["end"] - s["start"] < MIN_SHOT:
            merged[-1]["end"] = s["end"]
        else:
            merged.append(s)
    known = [(i, s["focus_x"]) for i, s in enumerate(merged) if s["focus_x"] is not None]
    for i, s in enumerate(merged):
        if s["focus_x"] is None and known:
            s["focus_x"] = min(known, key=lambda k: abs(k[0] - i))[1]
    out: list[dict] = []
    for s in merged:                                   # no needless jumps between near-identical positions
        if out and s["focus_x"] is not None and out[-1]["focus_x"] is not None and abs(s["focus_x"] - out[-1]["focus_x"]) < 0.03:
            out[-1]["end"] = s["end"]
        else:
            out.append(dict(s))
    return out


def _analyse(video: str, width: int = 640, min_score: float = 0.7, min_face: float = 0.04):
    import cv2
    import numpy as np
    info = probe(video)
    w, h = width, int(round(info["h"] * width / info["w"] / 2) * 2)
    raw = subprocess.run([need("ffmpeg"), "-v", "error", "-i", video, "-vf", f"fps={FPS},scale={w}:{h}",
                          "-f", "rawvideo", "-pix_fmt", "bgr24", "-"], capture_output=True).stdout
    det = cv2.FaceDetectorYN.create(str(MODEL), "", (w, h), min_score, 0.3, 50)
    size = w * h * 3
    times, faces, cuts, prev = [], [], [], None
    for i in range(len(raw) // size):
        img = np.frombuffer(raw, np.uint8, size, i * size).reshape(h, w, 3)
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (64, 36), interpolation=cv2.INTER_AREA).astype(np.float32)
        if prev is not None and float(np.mean(np.abs(small - prev))) > CUT_DIFF:
            cuts.append(i)
        prev = small
        _, found = det.detect(img)
        faces.append([((float(f[0]) + float(f[2]) / 2) / w, float(f[2]) * float(f[3]) / (w * h))
                      for f in (found if found is not None else []) if float(f[3]) / h >= min_face])
        times.append(i / FPS)
    return times, faces, cuts, info["duration"]


def follow_speaker(video: str) -> tuple[list[dict] | None, dict]:
    """(shots, summary); shots is None when a centre crop is the better choice. Never raises."""
    if not MODEL.exists():
        return None, {"reason": f"face model missing: {MODEL}"}
    try:
        times, faces, cuts, d = _analyse(video)
    except Exception as e:  # a codec or frame problem must not stop the job
        return None, {"reason": f"face detection failed: {e}"}
    rate = sum(1 for f in faces if f) / len(faces) if faces else 0.0
    shots = plan_shots(times, faces, cuts, d)
    summary = {"face_rate": round(rate, 2), "camera_cuts": len(cuts),
               "positions": [s["focus_x"] for s in shots]}
    if rate < 0.2 or all(s["focus_x"] is None for s in shots):
        return None, {**summary, "reason": "too few faces: centre crop"}
    return shots, summary


def crop_x_expr(shots: list[dict]) -> str:
    pts = [(s["start"], s["focus_x"] if s["focus_x"] is not None else 0.5) for s in shots]
    expr = f"{pts[-1][1]}"
    for (_, fx), (t1, _) in reversed(list(zip(pts, pts[1:]))):
        expr = f"if(lt(t,{t1:.3f}),{fx},{expr})"
    return f"max(0,min(iw-ow,iw*({expr})-ow/2))"


def focus_at(shots: list[dict], t: float) -> float | None:
    for s in shots:
        if s["start"] <= t < s["end"]:
            return s["focus_x"]
    return shots[-1]["focus_x"] if shots else None
