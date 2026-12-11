"""Cards to job requests, and whether the worker may take each one.

  ready         all inputs present: the worker would take it
  waiting       in the trigger lane, but an ID the system adds (placeholder, collection) is missing
  needs_input   a person must fix the card (source ID, timecodes, output format)
  out_of_scope  not for the worker (other lane, other request type, cut down not requested)
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field

from . import timecode
from .board import BoardMap, Snapshot

READY, WAITING, NEEDS_INPUT, OUT_OF_SCOPE = "ready", "waiting", "needs_input", "out_of_scope"
_ORDER = {READY: 0, WAITING: 1, NEEDS_INPUT: 2, OUT_OF_SCOPE: 3}
_HEADING = re.compile(r"^\s*(?:[-*]\s*)?\*\*\s*([^*\d][^*]*?)\s*(?::\s*\*\*|\*\*\s*:)\s*(.*)$")
_ASSET = re.compile(r"(?<![\w/.-])\d{4,7}(?![\w/-])")
_URL = re.compile(r"https?://\S+")
_LABELLED = re.compile(r"time\s*code\s*(in|out)\s*:?\s*(.*)", re.I)
OUTPUT_FIELDS = (("required_16x9", "horizontal"), ("required_vertical", "vertical"), ("required_4x5", "4x5"))


@dataclass
class CardJob:
    card_id: str
    url: str
    name: str
    request_type: str
    club: str
    title: str
    lane: str
    lane_key: str | None
    pos: float
    cut_down: bool | None
    placeholder_id: str | None
    collection_id: str | None
    source_ids: list[str]
    start: float | None
    end: float | None
    timecode_source: str
    formats: list[str]
    subtitles: bool
    language_free: bool | None
    instructions: str
    metadata: dict
    status: str = OUT_OF_SCOPE
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def source_id(self) -> str | None:
        return self.source_ids[0] if len(self.source_ids) == 1 else None

    def to_dict(self) -> dict:
        return asdict(self)


def as_bool(v) -> bool | None:
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        return v
    t = str(v).strip().lower()
    return True if t in ("true", "yes", "y", "1") else False if t in ("false", "no", "n", "0") else None


def split_name(name: str) -> tuple[str, str, str]:
    """'Video Cut Down | Arsenal FC | Title' -> ('Video Cut Down', 'Arsenal FC', 'Title')."""
    parts = [p.strip() for p in (name or "").split("|")]
    if len(parts) > 2:
        return parts[0], parts[1], " | ".join(parts[2:])
    return parts[0], "", parts[1] if len(parts) == 2 else ""


def sections(desc: str) -> dict[str, str]:
    """The request template's bold headings ('**Links to footage:**') -> lower-case key: text."""
    out: dict[str, list[str]] = {}
    cur = None
    for line in (desc or "").splitlines():
        m = _HEADING.match(line)
        if m:
            cur = m.group(1).strip().rstrip(":").lower()
            out[cur] = [m.group(2).strip()] if m.group(2).strip() else []
        elif cur is not None:
            out[cur].append(line.strip())
    return {k: "\n".join(x for x in v if x).strip() for k, v in out.items()}


def section(secs: dict[str, str], *names: str) -> str:
    return next((t for want in names for k, t in secs.items() if k.startswith(want)), "")


def source_ids(text: str) -> list[str]:
    """Reach Engine asset IDs under 'Links to footage'; numbers in URLs and timecodes are not IDs."""
    cleaned = _URL.sub(" ", text or "").replace("*", " ")
    for tc in timecode.find(cleaned):
        cleaned = cleaned.replace(tc, " ")
    return list(dict.fromkeys(_ASSET.findall(cleaned)))


def timecodes_in(instructions: str) -> tuple[str | None, str | None, str]:
    tin = tout = None
    for line in (instructions or "").splitlines():
        m = _LABELLED.search(line)
        if m and (found := timecode.find(m.group(2))):
            if m.group(1).lower() == "in":
                tin = tin or found[0]
            else:
                tout = tout or found[0]
    if tin or tout:
        return tin, tout, "labelled lines in Instructions"
    found = timecode.find(instructions)
    if len(found) >= 2:
        return found[0], found[1], "first two timecodes in Instructions"
    return (found[0] if found else None), None, ("one timecode in Instructions" if found else "no timecodes in Instructions")


class FieldReader:
    def __init__(self, snap: Snapshot, m: BoardMap):
        self.defs = {f["id"]: f for f in snap.custom_fields}
        self.options = {o["id"]: (o.get("value") or {}).get("text") for f in snap.custom_fields for o in f.get("options") or []}
        self.key_by_id = {r.id: k for k, r in m.fields.items()}

    def read(self, card: dict) -> tuple[dict, dict]:
        by_key, by_name = {}, {}
        for item in card.get("customFieldItems") or []:
            if item.get("idValue"):
                v = self.options.get(item["idValue"], item["idValue"])
            else:
                val = item.get("value") or {}
                v = (val["text"].strip() if "text" in val else val.get("number") if "number" in val else
                     val.get("date") if "date" in val else str(val.get("checked")).lower() == "true" if "checked" in val else None)
            fid = item.get("idCustomField")
            if fid in self.key_by_id:
                by_key[self.key_by_id[fid]] = v
            if fid in self.defs:
                by_name[self.defs[fid]["name"].strip()] = v
        return by_key, by_name


def card_job(card: dict, snap: Snapshot, m: BoardMap, reader: FieldReader) -> CardJob:
    f, by_name = reader.read(card)
    rtype, club, title = split_name(card.get("name", ""))
    secs = sections(card.get("desc", ""))
    links, instructions = section(secs, "links to footage"), section(secs, "instructions")
    reasons, warnings = [], []

    raw_in, raw_out, tc_src = f.get("time_code_in") or None, f.get("time_code_out") or None, "Time Code fields"
    if not raw_in and not raw_out:
        raw_in, raw_out, how = timecodes_in(instructions)
        tc_src = f"description ({how})"
    parsed = {}
    for label, raw in (("in", raw_in), ("out", raw_out)):
        if raw:
            try:
                parsed[label] = timecode.parse(str(raw), m.three_part, m.fps)
            except ValueError as e:
                reasons.append(f"Time code {label} not readable: {e}")
    tin, tout = parsed.get("in"), parsed.get("out")
    if tin and tout:
        length = tout.seconds - tin.seconds
        if length <= 0:
            reasons.append(f"Time code out ({raw_out}) is not after time code in ({raw_in})")
            tin = tout = None
        elif length < m.min_duration:
            warnings.append(f"Cut is {length:.0f} s, under the {m.min_duration:g} s house minimum")
        if (tin and tin.ambiguous) or (tout and tout.ambiguous):
            warnings.append(f"Three-part timecodes read as {'HH:MM:SS' if m.three_part == 'hms' else 'MM:SS:FF'}; confirm the team's format")

    job = CardJob(
        card_id=card["id"], url=card.get("shortUrl") or card.get("url", ""), name=card.get("name", ""),
        request_type=rtype, club=club, title=title, lane=snap.list_name(card.get("idList", "")),
        lane_key=m.list_key(card.get("idList", "")), pos=float(card.get("pos") or 0),
        cut_down=as_bool(f.get("video_cut_down_required")),
        placeholder_id=str(f["placeholder_asset_id"]).strip() if f.get("placeholder_asset_id") else None,
        collection_id=str(f["collection_id"]).strip() if f.get("collection_id") else None,
        source_ids=source_ids(links), start=tin.seconds if tin else None, end=tout.seconds if tout else None,
        timecode_source=tc_src, formats=[fmt for key, fmt in OUTPUT_FIELDS if as_bool(f.get(key))],
        subtitles=bool(as_bool(f.get("subtitles_required"))), language_free=as_bool(f.get("language_free")),
        instructions=instructions, metadata={k: v for k, v in by_name.items() if k.startswith("Content ")},
        reasons=reasons, warnings=warnings)
    _assess(job, m, links)
    return job


def _assess(job: CardJob, m: BoardMap, links: str) -> None:
    scope = []
    if job.lane_key != m.trigger_list:
        scope.append(f"in '{job.lane}'; the worker only takes cards from '{m.lists[m.trigger_list].name}'")
    if job.request_type not in m.job_types:
        scope.append(f"request type '{job.request_type}' is not handled (handled: {', '.join(m.job_types)})")
    if job.cut_down is not True:
        scope.append("Video Cut Down Required is not True")
    if scope:
        job.status, job.reasons = OUT_OF_SCOPE, scope + job.reasons
        return
    needs, waiting = list(job.reasons), []
    if not job.placeholder_id:
        waiting.append("no Video Asset ID (placeholder) yet")
    if not job.collection_id:
        waiting.append("no RE Collection ID yet")
    if not job.source_ids:
        needs.append("'Links to footage' has a web link but no Reach Engine asset ID" if "http" in links
                     else "no source asset ID under 'Links to footage'")
    elif len(job.source_ids) > 1:
        needs.append(f"several source asset IDs ({', '.join(job.source_ids)}); a cut down needs one")
    else:
        if job.source_ids[0] in m.dummy_source_ids:
            job.warnings.append(f"source asset ID {job.source_ids[0]} looks like a dummy value")
        if job.source_ids[0] == job.placeholder_id:
            needs.append("source asset ID is the same as the placeholder")
    if (job.start is None or job.end is None) and not any(r.startswith("Time code") for r in needs):
        needs.append(f"missing time code {'in' if job.start is None else 'out'} ({job.timecode_source})")
    if not job.formats:
        needs.append("no output format ticked (16:9, Vertical or 4:5 Required)")
    if needs:
        job.status, job.reasons = NEEDS_INPUT, needs + waiting
    elif waiting:
        job.status, job.reasons = WAITING, waiting
    else:
        job.status, job.reasons = READY, []


def card_jobs(snap: Snapshot, m: BoardMap) -> list[CardJob]:
    reader = FieldReader(snap, m)
    jobs = [card_job(c, snap, m, reader) for c in snap.cards if not c.get("isTemplate") and not c.get("closed")]
    return sorted(jobs, key=lambda j: (_ORDER[j.status], j.lane, j.pos))


def next_ready(jobs: list[CardJob], skip: set[str] = frozenset()) -> CardJob | None:
    """Top-most ready card (the team sets priority by dragging cards), not already handled."""
    ready = [j for j in jobs if j.status == READY and j.card_id not in skip]
    return min(ready, key=lambda j: j.pos) if ready else None
