"""Burned-in subtitles in the house style, per output format, plus thumbnail and check frames.

House style: Formular Medium; white text on a ~50% black box per line; leading -3 as in Premiere;
journalist questions yellow; 6-frame fade to black with an audio fade at the end.
- horizontal 1920x1080: size 5% of height, bottom margin 5.5%, 2 lines of ~40 characters
- vertical   1080x1920 and 4:5 1080x1350: crop that follows the speaker per shot, size 6.4% of width,
  2 lines of ~26 characters; longer blocks become consecutive sub-blocks
"""
from __future__ import annotations

import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from ..house_rules import HouseRules
from ..subtitles.layout import split_to_width, wrap_lines
from ..subtitles.srt import Cue
from . import reframe
from .ffmpeg import Encoder, need, probe, run


@dataclass(frozen=True)
class Format:
    name: str
    w: int
    h: int
    suffix: str

    @property
    def narrow(self) -> bool:
        return self.w < self.h * 1.2


FORMATS = {
    "horizontal": Format("horizontal", 1920, 1080, ""),
    "vertical": Format("vertical", 1080, 1920, "_vertical"),
    "4x5": Format("4x5", 1080, 1350, "_4x5"),
}


def _colour(rgb: str, alpha: int = 0) -> str:
    rgb = rgb.lstrip("#")
    return f"&H{alpha:02X}{rgb[4:6]}{rgb[2:4]}{rgb[0:2]}".upper()


def _t(t: float) -> str:
    cs = int(round(max(t, 0) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _esc(line: str) -> str:
    return line.replace("\\", "⧵").replace("{", "(").replace("}", ")")


def layout_for(cues: list[Cue], fmt: Format, rules: HouseRules) -> list[Cue]:
    if fmt.narrow:
        return split_to_width(cues, rules.burn["vertical_chars"], rules.max_lines)
    out = []
    for c in cues:    # 16:9 safety net: text never runs off the screen
        if len(c.lines) <= rules.max_lines and all(len(l) <= rules.hard_chars for l in c.lines):
            out.append(c)
        else:
            ls = wrap_lines(c.flat, rules.max_chars, rules.max_lines) or wrap_lines(c.flat, rules.hard_chars, rules.max_lines)
            out.extend([Cue(c.start, c.end, "\n".join(ls), c.color)] if ls else split_to_width([c], rules.max_chars))
    return out


def build_ass(cues: list[Cue], fmt: Format, rules: HouseRules, margin_v: float | None = None) -> str:
    b, w, h = rules.burn, fmt.w, fmt.h
    if fmt.narrow:
        size, pad = round(w * 0.064), max(5, round(w * 0.011))
        mv = round(h * (margin_v if margin_v is not None else b["vertical_margin"]))
    else:
        size, pad = round(h * 0.050), max(4, round(h * 0.0075))
        mv = round(h * (margin_v if margin_v is not None else 0.055))
    mlr = round(w * 0.06)
    font = b["font"]
    header = (
        "[Script Info]\nScriptType: v4.00+\nWrapStyle: 2\nScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n"
        f"PlayResX: {w}\nPlayResY: {h}\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: Box,{font},{size},{_colour('FFFFFF')},{_colour('FFFFFF')},{_colour('000000', b['box_alpha'])},"
        f"{_colour('000000', b['box_alpha'])},0,0,0,0,100,100,0,0,3,{pad},0,2,{mlr},{mlr},{mv},1\n"
        f"Style: Default,{font},{size},{_colour('FFFFFF')},{_colour('FFFFFF')},{_colour('000000')},"
        f"{_colour('000000')},0,0,0,0,100,100,0,0,1,0,0,2,{mlr},{mlr},{mv},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")
    pitch = size + b["leading_px"] * ((w if fmt.narrow else h) / 1080)
    x, events = w // 2, []
    for c in layout_for(cues, fmt, rules):
        lines = c.lines
        n = len(lines)
        ys = [h - mv - round(i * pitch) for i in range(n)]
        bounds = [round(ys[i] - size / 2 - pitch / 2) for i in range(n - 1)]
        t0, t1 = _t(c.start), _t(c.end)
        col = f"\\c&H{c.color[4:6]}{c.color[2:4]}{c.color[0:2]}&" if c.color else ""
        for i, line in enumerate(reversed(lines)):
            bot = h if i == 0 else bounds[i - 1]
            top = 0 if i == n - 1 else bounds[i]
            txt = _esc(line)
            events.append(f"Dialogue: 0,{t0},{t1},Box,,0,0,0,,{{\\an2\\pos({x},{ys[i]})\\clip(0,{top},{w},{bot})\\1a&HFF&}}{txt}")
            events.append(f"Dialogue: 1,{t0},{t1},Default,,0,0,0,,{{\\an2\\pos({x},{ys[i]}){col}}}{txt}")
    return header + "\n".join(events) + "\n"


def geometry(info: dict, fmt: Format, shots: list | None = None, focus_x: float | None = None) -> str:
    """Narrow format from a wider source: a crop at the speaker (per shot) or at focus_x; else fit and pad."""
    W, H = fmt.w, fmt.h
    if fmt.narrow and info["w"] / max(info["h"], 1) > W / H:
        cw = f"trunc(ih*{W}/{H}/2)*2"
        if shots:
            return f"crop={cw}:ih:'{reframe.crop_x_expr(shots)}':0,scale={W}:{H}:flags=lanczos"
        if focus_x is not None:
            return f"crop={cw}:ih:'max(0,min(iw-ow,iw*{focus_x}-ow/2))':0,scale={W}:{H}:flags=lanczos"
        return f"crop={cw}:ih,scale={W}:{H}:flags=lanczos"
    return f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2"


def burn(video: str | Path, cues: list[Cue], dst: str | Path, fmt: Format, rules: HouseRules, encoder: Encoder,
         fonts_dir: str | Path | None = None, shots: list | None = None, focus_x: float | None = None,
         margin_v: float | None = None) -> dict:
    info = probe(video)
    fade_d = rules.burn["fade_out_frames"] / info["fps_num"]
    fade_st = max(0.0, info["duration"] - fade_d - 1 / info["fps_num"])
    with tempfile.TemporaryDirectory(prefix="burn_") as tmp:
        Path(tmp, "subs.ass").write_text(build_ass(cues, fmt, rules, margin_v), encoding="utf-8")
        ass = "ass=subs.ass"
        fonts = [f for f in Path(fonts_dir).iterdir() if f.suffix.lower() in (".otf", ".ttf")] \
            if fonts_dir and Path(fonts_dir).is_dir() else []
        if fonts:
            Path(tmp, "fonts").mkdir()
            for f in fonts:
                shutil.copy(f, Path(tmp, "fonts", f.name))
            ass += ":fontsdir=fonts"
        font_found = any(rules.burn["font"].lower().split()[0] in f.name.lower() for f in fonts)
        vf = (f"{geometry(info, fmt, shots, focus_x)},setsar=1,fps={info['fps']},{ass},format=yuv420p,"
              f"fade=t=out:st={fade_st:.3f}:d={fade_d:.4f}")
        err = ""
        for name, args in encoder.attempts():
            cmd = [need("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-i", str(Path(video).resolve()),
                   "-vf", vf, "-map", "0:v:0", "-map", "0:a:0?", "-c:a", "aac", "-b:a", "192k"]
            if info["has_audio"]:
                cmd += ["-af", f"afade=t=out:st={fade_st:.3f}:d={fade_d:.4f}"]
            cmd += [*args, "-movflags", "+faststart", str(Path(dst).resolve())]
            try:
                run(cmd, "burn-in", cwd=tmp)
                return {"encoder": name, "font_found": font_found, "format": fmt.name}
            except RuntimeError as e:
                err = str(e)
        raise RuntimeError(err)


def thumbnail(video: str | Path, dst: str | Path, fmt: Format, shots: list | None = None,
              focus_x: float | None = None) -> None:
    """Clean frame (no subtitles) with the same crop, around 35% into the clip."""
    info = probe(video)
    t = min(max(0.0, info["duration"] * 0.35), max(0.0, info["duration"] - 2.5))
    fx = reframe.focus_at(shots, t + 1.0) if shots else focus_x
    run([need("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", str(video),
         "-vf", f"{geometry(info, fmt, None, fx)},setsar=1,thumbnail=50", "-frames:v", "1", "-q:v", "2", str(dst)],
        "thumbnail")


def still(video: str | Path, dst: str | Path, at: float = 5.0) -> None:
    d = probe(video)["duration"]
    run([need("ffmpeg"), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{min(at, max(0.0, d / 2)):.3f}",
         "-i", str(video), "-frames:v", "1", "-q:v", "3", str(dst)], "check frame")
