"""Runs one job as a sequence of steps. Each finished step is recorded in the job's report.json, so a re-run
continues where the last one stopped; `redo` reruns a step and every step after it. Nothing already made is
deleted when a step fails.

  transcribe  Whisper on the full source video, once per video (cached)        output/_transcripts/
  cut         frame-accurate excerpt                                           <job>/<job>.mp4
  master      excerpt words -> blocks; reviewer fixes names and terms          <job>/legendas/<job>_<src>.srt
  translate   TranslateGemma per language, then reviewer fixes rule breaks     <job>/legendas/<job>_<lang>.srt
  check       house-rule checks, reviewer suggestions, team validator          report.json, review.md
  editorial   title + 25-45-word description per language                      <job>/<job>_editorial.md
  render      burned-in videos per format, thumbnail, check stills             <job>/horizontal|vertical|4x5/
"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

from ..house_rules import HouseRules
from ..models.ollama import unload_all
from ..settings import Settings
from ..speech import transcripts
from ..subtitles import srt
from ..subtitles.checks import check
from ..subtitles.layout import blocks_from_words
from ..text import editorial, review, translate
from ..video import ffmpeg, render
from ..video import reframe
from . import report as reporting
from .job import JobError, JobSpec

STEPS = ("transcribe", "cut", "master", "translate", "check", "editorial", "render")
TEXT_STEPS = ("transcribe", "master", "translate", "check", "editorial")


@dataclass
class Context:
    settings: Settings
    rules: HouseRules
    models: object            # .translator / .reviewer / .summary()
    transcriber: object
    log: callable = print


class Job:
    def __init__(self, spec: JobSpec, ctx: Context):
        self.spec, self.ctx, self.s, self.r = spec, ctx, ctx.settings, ctx.rules
        self.report: dict = {}

    def _paths(self) -> None:
        """Called after the spec is validated (validation makes the name safe for file names)."""
        self.dir = self.s.path("paths", "output") / self.spec.name
        self.legendas, self.work = self.dir / "legendas", self.dir / "_work"
        self.clip = self.dir / f"{self.spec.name}.mp4"
        self.report_path = self.dir / "report.json"

    # ------------------------------------------------------------------ helpers
    def srt_path(self, lang: str) -> Path:
        return self.legendas / f"{self.spec.name}_{lang}.srt"

    @property
    def source(self) -> str:
        return self.report["master_language"]

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.report["models"] = self.ctx.models.summary()
        self.report_path.write_text(json.dumps(self.report, ensure_ascii=False, indent=2), encoding="utf-8")
        (self.dir / "review.md").write_text(reporting.review_markdown(self.report), encoding="utf-8")

    # --------------------------------------------------------------------- run
    def run(self, redo: str | None = None) -> dict:
        spec = self.spec
        spec.validate(self.r, ffmpeg.duration(spec.video))
        spec.video = str(Path(spec.video).resolve())
        self._paths()
        if self.report_path.exists():
            self.report = json.loads(self.report_path.read_text(encoding="utf-8"))
            before = self.report.get("job", {})
            if (before.get("video"), before.get("start"), before.get("end")) != (spec.video, spec.start, spec.end):
                raise JobError(f"{self.dir} belongs to another cut; choose another --name")
        if redo:
            if redo not in STEPS:
                raise JobError(f"unknown step '{redo}'; steps: {', '.join(STEPS)}")
            self.report["done"] = [s for s in self.report.get("done", []) if STEPS.index(s) < STEPS.index(redo)]
        self.report.update(job=spec.to_dict(), rules_version=self.r.version, status="running")
        self.report.setdefault("done", [])
        self.report.setdefault("timings", {})
        for d in (self.legendas, self.work):
            d.mkdir(parents=True, exist_ok=True)
        t_all = time.time()
        for n, step in enumerate(STEPS, 1):
            if step in self.report["done"]:
                self.ctx.log(f"{n}/{len(STEPS)} {step}: already done")
                continue
            if step in TEXT_STEPS and not spec.subtitles:
                self.ctx.log(f"{n}/{len(STEPS)} {step}: skipped (no subtitles for this job)")
                self.report["done"].append(step)
                continue
            self.ctx.log(f"{n}/{len(STEPS)} {step}")
            t0 = time.time()
            try:
                getattr(self, f"step_{step}")()
            except Exception as e:
                self.report.update(status="failed", failed_step=step, error=str(e))
                self.save()
                raise
            self.report["timings"][step] = round(time.time() - t0, 1)
            self.report["done"].append(step)
            self.save()
        self.report["timings"]["total_this_run"] = round(time.time() - t_all, 1)
        self.report.update(status="needs review", failed_step=None, error=None)
        self.save()
        return self.report

    # ------------------------------------------------------------------- steps
    def step_transcribe(self):
        s, spec = self.s, self.spec
        remote_ok = bool(s.raw["models"].get("ollama_remote_ok", False))
        before = (lambda: self._unloaded(unload_all(s.get("models", "ollama_host"), remote_ok))) \
            if s.get("models", "unload_before_whisper") else None
        t = transcripts.get_or_make(
            spec.video, s.path("paths", "transcripts"), self.ctx.transcriber, tuple(self.r.whisper_to_tag),
            (spec.start, spec.end), self.r.whisper_code(spec.spoken_language) if spec.spoken_language else None,
            ", ".join(spec.names) or None, before)
        self.report["transcript"] = {k: t[k] for k in ("path", "cached", "language", "backend", "model", "device", "seconds", "duration")}
        self.ctx.log(f"   {'reused' if t['cached'] else 'made'}: {len(t['words'])} words, language {t['language']}, "
                     f"{t['backend']} on {t['device']}")

    def _unloaded(self, names):
        if names:
            self.ctx.log(f"   unloaded from memory: {', '.join(names)}")

    def step_cut(self):
        ffmpeg.cut(self.spec.video, self.clip, self.spec.start, self.spec.end, int(self.s.get("video", "crf")))

    def step_master(self):
        t = json.loads(Path(self.report["transcript"]["path"]).read_text(encoding="utf-8"))
        words = transcripts.words_between(t["words"], self.spec.start, self.spec.end)
        if not words:
            raise JobError("no speech in this cut; check the timecodes")
        lang = t["language"]
        src = self.r.whisper_to_tag.get(lang)
        if not src:
            raise JobError(f"spoken language '{lang}' is not a house language; set it with --language")
        raw = blocks_from_words(words, self.r)
        srt.write(raw, self.work / f"{self.spec.name}_{src}_whisper.srt")
        master, log = review.review_master(raw, src, self.ctx.models.reviewer, self.r, self.spec.names,
                                           self.spec.speaker, self.spec.context, self.spec.questions)
        srt.write(master, self.srt_path(src))
        self.report.update(master_language=src, blocks=len(master), master_review=log)
        self.ctx.log(f"   {src}: {len(master)} blocks, {len(log['corrections'])} corrections, "
                     f"{len(log['rejected'])} not applied, {len(log['questions'])} question blocks")

    def step_translate(self):
        src, master = self.source, srt.read(self.srt_path(self.source))
        template = self.s.get("models", "translator_prompt")
        targets = [l for l in self.spec.languages if l != src]
        drafts = {}
        for lang in targets:                 # all translator calls first, then the reviewer: fewer model swaps
            drafts[lang] = translate.translate(master, src, lang, self.ctx.models.translator, self.r, template)
            self.ctx.log(f"   {lang}: translated" + (f", {len(drafts[lang].untranslated)} blocks failed" if drafts[lang].untranslated else ""))
        langs = self.report.setdefault("languages", {})
        for lang, d in drafts.items():
            cues, fixes = review.fix_rules(master, d.cues, src, lang, self.ctx.models.reviewer, self.r,
                                           self.spec.names, skip=d.untranslated)
            srt.write(cues, self.srt_path(lang))
            langs[lang] = {"file": f"legendas/{self.srt_path(lang).name}", "untranslated": d.untranslated,
                           "translated_alone": d.single, "rule_fixes": fixes}
            self.ctx.log(f"   {lang}: {len(fixes['fixed'])} blocks fixed by the reviewer, {len(fixes['unfixed'])} still breaking a rule")

    def step_check(self):
        src = self.source
        master = srt.read(self.srt_path(src))
        langs = self.report.setdefault("languages", {})
        for lang in [src] + [l for l in self.spec.languages if l != src]:
            cues = srt.read(self.srt_path(lang))
            e = langs.setdefault(lang, {"file": f"legendas/{self.srt_path(lang).name}"})
            issues = check(cues, None if lang == src else master, self.spec.names, self.r)
            issues += [_issue_untranslated(b) for b in e.get("untranslated", [])]
            e["issues"] = [str(i) for i in sorted(issues, key=lambda i: (i.block, i.level))]
            e["errors"] = sum(i.level == "error" for i in issues)
            e["warnings"] = sum(i.level == "warn" for i in issues)
            e["suggestions"] = []
            if lang != src and self.s.get("pipeline", "translation_check"):
                e["suggestions"] = review.check_translation(master, cues, src, lang, self.ctx.models.reviewer, self.r,
                                                            self.spec.names, self.spec.context)
            self.ctx.log(f"   {lang}: {e['errors']} errors, {e['warnings']} warnings, {len(e['suggestions'])} suggestions")
        validator = self.s.path("pipeline", "team_validator")
        if validator.is_file():
            # the team's own validator script, from a path in the machine's settings (trusted, local)
            r = subprocess.run([sys.executable, str(validator), str(self.dir), src], capture_output=True, text=True)
            self.report["team_validator"] = {"passed": r.returncode == 0, "output": r.stdout.strip().splitlines()}
            self.ctx.log(f"   team validator: {'PASS' if r.returncode == 0 else 'FAIL'}")

    def step_editorial(self):
        transcript = " ".join(c.flat for c in srt.read(self.srt_path(self.source)))
        out = {}
        for lang in [self.source] + [l for l in self.spec.languages if l != self.source]:
            out[lang] = editorial.write(transcript, lang, self.ctx.models.reviewer, self.r, self.spec.speaker, self.spec.context)
        (self.dir / f"{self.spec.name}_editorial.md").write_text(editorial.markdown(self.spec.name, out), encoding="utf-8")
        self.report["editorial"] = {l: {"words": e["words"], "problems": e["problems"]} for l, e in out.items()}

    def step_render(self):
        spec, s = self.spec, self.s
        burn_langs = spec.burn_languages(self.report.get("master_language"))
        enc = ffmpeg.Encoder(s.get("video", "encoder"), int(s.get("video", "crf")), str(s.get("video", "videotoolbox_bitrate")))
        fonts = s.path("video", "fonts_dir")
        shots, focus = None, None
        narrow = [f for f in spec.formats if render.FORMATS[f].narrow]
        if narrow:
            if spec.focus_x == "auto":
                shots, info = reframe.follow_speaker(str(self.clip))
                self.report["crop"] = {"mode": "auto", **info}
            elif spec.focus_x != "centre":
                focus = float(spec.focus_x)
                self.report["crop"] = {"mode": "fixed", "focus_x": focus}
            else:
                self.report["crop"] = {"mode": "centre"}
        videos = {}
        for lang in burn_langs or [None]:      # None: clean version without subtitles
            cues = srt.read(self.srt_path(lang)) if lang else []
            for fname in spec.formats:
                fmt = render.FORMATS[fname]
                folder = self.dir / fname
                folder.mkdir(exist_ok=True)
                dst = folder / (f"{spec.name}_{lang}_legendado{fmt.suffix}.mp4" if lang else f"{spec.name}{fmt.suffix}.mp4")
                info = render.burn(self.clip, cues, dst, fmt, self.r, enc, fonts, shots, focus, spec.margin_v)
                key = f"{lang or 'clean'} {fname}"
                videos[key] = {"file": f"{fname}/{dst.name}", "size_mb": round(dst.stat().st_size / 1e6, 1), **info}
                self.ctx.log(f"   {key}: {info['encoder']}, {videos[key]['size_mb']} MB")
                if lang == (burn_langs or [None])[0]:
                    render.still(dst, self.work / f"check_{fname}.jpg")
        self.report["videos"] = videos
        if narrow:
            fmt = render.FORMATS[narrow[0]]
            thumb = self.dir / narrow[0] / f"{spec.name}_thumbnail.jpg"
            render.thumbnail(self.clip, thumb, fmt, shots, focus)
            self.report["thumbnail"] = f"{narrow[0]}/{thumb.name}"
        if burn_langs and not next(iter(videos.values()))["font_found"]:
            self.ctx.log(f"   NOTE: {self.r.burn['font']} not found in {fonts}; a substitute font was used")


def _issue_untranslated(block: int):
    from ..subtitles.checks import Issue
    return Issue("error", block, "translation failed: block left in the master language", "untranslated")


def run_job(spec: JobSpec, ctx: Context, redo: str | None = None) -> dict:
    return Job(spec, ctx).run(redo)
