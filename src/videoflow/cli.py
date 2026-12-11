"""videoflow: the command line.

  videoflow check                                   is this machine ready?
  videoflow run VIDEO --in 00:10:38 --out 00:11:52  one job from a local video
  videoflow board [--export FILE] [--json]          what the worker would do with each Trello card
  videoflow worker [--export FILE] [--go] [--write] one worker pass (dry run unless --go)
  videoflow ledger [--release CARD_ID]              cards the worker has taken
"""
from __future__ import annotations

import argparse
import json
import sys

from . import doctor, house_rules
from . import settings as settings_mod
from .models.offline import OfflineReviewer, OfflineTranslator
from .models.ollama import Models
from .pipeline.job import JobSpec, safe_name
from .pipeline.runner import STEPS, Context, run_job
from .trello import board as tboard
from .trello import timecode
from .trello.cards import card_jobs


def _context(s, offline: bool, transcriber=None) -> Context:
    from .speech.whisper import from_settings
    models = Models(OfflineTranslator(), OfflineReviewer()) if offline else Models.from_settings(s)
    return Context(s, house_rules.get(), models, transcriber or from_settings(s))


def _tc(v: str) -> float:
    return timecode.parse(v).seconds


def cmd_run(a, s, transcriber=None) -> int:
    start, end = _tc(a.start), _tc(a.end)
    name = a.name or safe_name(f"{a.video.rsplit('/', 1)[-1].rsplit('.', 1)[0]}_{int(start) // 60:02d}m{int(start) % 60:02d}s")
    burn = a.burn if a.burn in ("source", "all", "none") else [x.strip() for x in a.burn.split(",") if x.strip()]
    spec = JobSpec(video=a.video, start=start, end=end, name=name, speaker=a.speaker, context=a.context,
                   names=[n.strip() for n in a.names.split(",") if n.strip()],
                   languages=[l.strip() for l in (a.langs or ",".join(s.get("pipeline", "languages"))).split(",") if l.strip()],
                   spoken_language=a.language, questions=a.questions, burn=burn,
                   formats=[f.strip() for f in (a.formats or ",".join(s.get("pipeline", "formats"))).split(",") if f.strip()],
                   focus_x=a.focus_x, margin_v=a.margin_v, subtitles=not a.no_subtitles)
    rep = run_job(spec, _context(s, a.offline, transcriber), a.redo)
    print(f"\nDone: {s.path('paths', 'output') / spec.name}\nStatus: {rep['status']}. Open review.md.")
    return 0


def _snapshot(a, s, m):
    if a.export:
        return tboard.load_export(a.export)
    return tboard.Trello().snapshot(m.board_id, [r.id for r in m.lists.values()])


def cmd_board(a, s) -> int:
    m = tboard.load_map(s.path("trello", "board_map"))
    snap = _snapshot(a, s, m)
    errors, warnings = tboard.check_board(snap, m)
    jobs = card_jobs(snap, m)
    if a.json:
        print(json.dumps({"source": snap.source, "errors": errors, "warnings": warnings,
                          "jobs": [j.to_dict() for j in jobs]}, ensure_ascii=False, indent=2))
        return 1 if errors else 0
    print(f"Board: {snap.source}")
    for e in errors:
        print(f"  ERROR {e}")
    for w in warnings:
        print(f"  warn  {w}")
    for j in jobs:
        if j.status == "out_of_scope" and not a.all:
            continue
        cut = f"{timecode.hms(j.start)}-{timecode.hms(j.end)}" if j.start is not None and j.end is not None else "no cut"
        print(f"\n[{j.status}] {j.name}\n  {j.url} | {j.lane} | source {j.source_id or '-'} | {cut} | {', '.join(j.formats) or 'no format'}")
        for r in j.reasons:
            print(f"  - {r}")
        for w in j.warnings:
            print(f"  ! {w}")
    hidden = sum(j.status == "out_of_scope" for j in jobs)
    if hidden and not a.all:
        print(f"\n({hidden} cards out of scope; --all shows them)")
    return 1 if errors else 0


def cmd_worker(a, s, transcriber=None) -> int:
    from .worker.ledger import Ledger
    from .worker.worker import run_pass
    m = tboard.load_map(s.path("trello", "board_map"))
    write = bool(a.write)
    if write and not s.get("trello", "allow_writes"):
        raise RuntimeError("--write needs [trello] allow_writes = true in config/settings.local.toml")
    client = None if a.export else tboard.Trello(writes_enabled=write)
    snap = tboard.load_export(a.export) if a.export else client.snapshot(m.board_id, [r.id for r in m.lists.values()])
    errors, _ = tboard.check_board(snap, m)
    if errors:
        raise RuntimeError("board does not match config/trello_board.json:\n  " + "\n  ".join(errors))
    ledger = Ledger(s.path("paths", "ledger"))
    try:
        res = run_pass(card_jobs(snap, m), _context(s, a.offline, transcriber), ledger, s.path("paths", "media"),
                       list(s.get("pipeline", "languages")), client, dry_run=not a.go, write=write)
    finally:
        ledger.close()
    print(f"[{res.action}] {res.card.name if res.card else ''}\n{res.message}")
    if res.comment:
        print(f"\nCard comment{' (posted)' if write else ' (not posted)'}:\n{res.comment}")
    return 1 if res.action == "failed" else 0


def cmd_ledger(a, s) -> int:
    from .worker.ledger import Ledger
    led = Ledger(s.path("paths", "ledger"))
    try:
        if a.release:
            print("released" if led.release(a.release) else "not in the ledger")
        for r in led.rows():
            print(f"{r['state']:8} {r['card_id']} {r['job_name']} {r['message'][:80]}")
    finally:
        led.close()
    return 0


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="videoflow", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--settings", help="settings file (default config/settings.toml + settings.local.toml)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="check this machine")

    r = sub.add_parser("run", help="run one job on a local video")
    r.add_argument("video")
    r.add_argument("--in", dest="start", required=True, help="cut start, e.g. 00:10:38 or 10:38.5")
    r.add_argument("--out", dest="end", required=True, help="cut end")
    r.add_argument("--name", help="job name (default: <video>_<mm>m<ss>s)")
    r.add_argument("--speaker", default="", help="name, role, club")
    r.add_argument("--context", default="", help="true facts only, e.g. press conference before X v Y")
    r.add_argument("--names", default="", help="comma-separated names (spelling for Whisper and the reviewer)")
    r.add_argument("--langs", help="languages to deliver (default: settings)")
    r.add_argument("--language", help="spoken language, instead of detecting it")
    r.add_argument("--questions", action="store_true", help="press conference: mark journalist questions yellow")
    r.add_argument("--burn", default="source", help="source | all | none | list such as en-GB,pt-BR")
    r.add_argument("--formats", help="horizontal,vertical,4x5 (default: settings)")
    r.add_argument("--focus-x", default="auto", help="narrow formats: auto (follow the speaker) | centre | 0-1")
    r.add_argument("--margin-v", type=float, help="subtitle distance from the bottom, fraction of height")
    r.add_argument("--no-subtitles", action="store_true", help="language-free: cut and reframe only")
    r.add_argument("--redo", choices=STEPS, help="run this step and every later step again")
    r.add_argument("--offline", action="store_true", help="no language models (test run)")

    b = sub.add_parser("board", help="list cards and what the worker would do")
    b.add_argument("--export", help="read a board JSON export instead of the live board")
    b.add_argument("--json", action="store_true")
    b.add_argument("--all", action="store_true", help="also list out-of-scope cards")

    w = sub.add_parser("worker", help="one worker pass")
    w.add_argument("--export", help="read a board JSON export instead of the live board")
    w.add_argument("--go", action="store_true", help="really run the job (default: dry run)")
    w.add_argument("--write", action="store_true", help="post the card comment (needs allow_writes)")
    w.add_argument("--offline", action="store_true", help="no language models (test run)")

    l = sub.add_parser("ledger", help="cards the worker has taken")
    l.add_argument("--release", help="forget a card so the worker may take it again")
    return p


def main(argv: list[str] | None = None, transcriber=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except AttributeError:
            pass
    a = parser().parse_args(argv)
    try:
        s = settings_mod.load(a.settings)
        if a.cmd == "check":
            return 0 if doctor.run(s) else 1
        if a.cmd == "run":
            return cmd_run(a, s, transcriber)
        if a.cmd == "board":
            return cmd_board(a, s)
        if a.cmd == "worker":
            return cmd_worker(a, s, transcriber)
        return cmd_ledger(a, s)
    except (settings_mod.SettingsError, house_rules.RulesError, ValueError, RuntimeError, OSError) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
