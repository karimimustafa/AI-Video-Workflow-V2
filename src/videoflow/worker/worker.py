"""One worker pass: read the board, take the top-most ready card, run its job, record the result.

Until the Reach Engine client exists, the source video is looked up on disk as <paths.media>/<asset id>.<ext>.
Card comments are composed every time and shown; they are posted only when writes are allowed in settings
AND the run asked for them (--write). Nothing is ever delivered automatically: jobs end as "needs review".
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..pipeline.job import JobSpec, safe_name
from ..pipeline.runner import Context, run_job
from ..trello.cards import CardJob, next_ready

VIDEO_EXT = (".mp4", ".mov", ".mxf", ".mkv", ".m4v")


@dataclass
class PassResult:
    card: CardJob | None
    action: str             # idle | dry-run | missing-media | done | failed | busy
    message: str
    comment: str = ""
    report: dict | None = None


def find_media(folder: Path, asset_id: str) -> Path | None:
    if not folder.is_dir():
        return None
    hits = sorted(p for p in folder.iterdir() if p.stem == asset_id and p.suffix.lower() in VIDEO_EXT)
    return hits[0] if hits else None


def spec_for(card: CardJob, video: Path, languages: list[str]) -> JobSpec:
    return JobSpec(
        video=str(video), start=card.start, end=card.end,
        name=safe_name(f"{card.title or card.name}-{card.card_id[-6:]}"),
        speaker="", context=card.instructions[:500], languages=languages,
        burn="source" if card.subtitles else "none", formats=card.formats, subtitles=card.subtitles,
        card={"id": card.card_id, "url": card.url, "placeholder": card.placeholder_id,
              "collection": card.collection_id, "source": card.source_id})


def comment_for(card: CardJob, report: dict | None, error: str = "") -> str:
    if error:
        return f"AI job failed: {error[:300]}\nThe card was not changed. A person needs to look at it."
    videos = ", ".join(v["file"] for v in (report or {}).get("videos", {}).values())
    return (f"AI draft ready for review (not delivered).\nJob: {report['job']['name']}\nVideos: {videos}\n"
            f"Placeholder: {card.placeholder_id} / Collection: {card.collection_id}")


def run_pass(jobs: list[CardJob], ctx: Context, ledger, media: Path, languages: list[str], trello=None,
             dry_run: bool = True, write: bool = False) -> PassResult:
    card = next_ready(jobs, ledger.taken())
    if not card:
        return PassResult(None, "idle", "no ready card that has not been taken already")
    video = find_media(media, card.source_id)
    if not video:
        return PassResult(card, "missing-media", f"source {card.source_id} not found in {media} "
                          f"(expected {card.source_id}.mp4 or another video extension)")
    spec = spec_for(card, video, languages)
    if dry_run:
        return PassResult(card, "dry-run", f"would run {spec.name}: {video.name} {spec.start}-{spec.end}s, "
                          f"formats {', '.join(spec.formats)}, subtitles {'yes' if spec.subtitles else 'no'}")
    if not ledger.claim(card.card_id, spec.name):
        return PassResult(card, "busy", "card already claimed")
    try:
        report = run_job(spec, ctx)
    except Exception as e:
        ledger.finish(card.card_id, False, str(e))
        res = PassResult(card, "failed", str(e), comment_for(card, None, str(e)))
    else:
        ledger.finish(card.card_id, True, report["status"])
        res = PassResult(card, "done", f"{spec.name}: {report['status']}", comment_for(card, report), report)
    if write and trello is not None:
        trello.comment(card.card_id, res.comment)
    return res
