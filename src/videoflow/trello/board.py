"""The Trello board: its map (config/trello_board.json), where card data comes from (live API or a JSON
export), and the client.

The client reads with GET. It can post a card comment, and nothing else, and only when writes are enabled
in settings AND requested for the run. Credentials come from the environment or a git-ignored .env file
and travel in the Authorization header, never in URLs or logs.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from ..settings import ROOT

API = "https://api.trello.com/1"
CARD_FIELDS = "name,desc,idList,pos,closed,isTemplate,shortUrl,dateLastActivity"


# ---------------------------------------------------------------------------------- board map
@dataclass(frozen=True)
class Ref:
    key: str
    id: str
    name: str


@dataclass(frozen=True)
class BoardMap:
    board_id: str
    short_link: str
    lists: dict[str, Ref]
    fields: dict[str, Ref]
    trigger_list: str
    job_types: tuple[str, ...]
    min_duration: float = 30
    dummy_source_ids: tuple[str, ...] = ()
    three_part: str = "hms"
    fps: float = 25

    def list_key(self, list_id: str) -> str | None:
        return next((r.key for r in self.lists.values() if r.id == list_id), None)


def load_map(path: str | Path) -> BoardMap:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    refs = lambda sec: {k: Ref(k, v["id"], v["name"]) for k, v in raw.get(sec, {}).items() if not k.startswith("_")}
    r = raw.get("rules", {})
    m = BoardMap(raw["board"]["id"], raw["board"].get("short_link", raw["board"]["id"]), refs("lists"), refs("fields"),
                 r.get("trigger_list", "in_progress"), tuple(r.get("job_types", [])), float(r.get("min_duration_seconds", 30)),
                 tuple(str(x) for x in r.get("dummy_source_ids", [])), r.get("three_part_timecode", "hms"),
                 float(r.get("frame_rate", 25)))
    if m.three_part not in ("hms", "msf"):
        raise ValueError("board map: rules.three_part_timecode must be 'hms' or 'msf'")
    if m.trigger_list not in m.lists:
        raise ValueError(f"board map: trigger_list '{m.trigger_list}' is not one of the lists")
    return m


# -------------------------------------------------------------------------------- snapshots
@dataclass
class Snapshot:
    board: dict
    lists: list[dict]
    custom_fields: list[dict]
    cards: list[dict]
    source: str = ""

    def list_name(self, list_id: str) -> str:
        return next((l["name"] for l in self.lists if l["id"] == list_id), "?")


def load_export(path: str | Path) -> Snapshot:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if "lists" not in d or "cards" not in d:
        raise ValueError(f"{path} is not a Trello board export")
    return Snapshot({k: d.get(k) for k in ("id", "name", "shortLink")}, d["lists"], d.get("customFields", []),
                    d["cards"], f"export:{Path(path).name}")


def check_board(snap: Snapshot, m: BoardMap) -> tuple[list[str], list[str]]:
    """The board still matches the map? (errors, warnings). Renames are warnings, missing items errors."""
    errors, warnings = [], []
    if snap.board.get("id") and snap.board["id"] != m.board_id:
        errors.append(f"board {snap.board['id']} is not the mapped board {m.board_id}")
    for kind, items, refs in (("list", snap.lists, m.lists), ("field", snap.custom_fields, m.fields)):
        by_id = {x["id"]: x for x in items}
        for ref in refs.values():
            x = by_id.get(ref.id)
            if not x:
                errors.append(f"{kind} '{ref.name}' ({ref.id}) is not on the board")
            elif x.get("closed"):
                errors.append(f"{kind} '{ref.name}' is archived")
            elif x["name"].strip() != ref.name.strip():
                warnings.append(f"{kind} {ref.id} is now called '{x['name']}' (map: '{ref.name}')")
    return errors, warnings


# ------------------------------------------------------------------------------------ client
def read_env(path: Path = ROOT / ".env") -> dict[str, str]:
    out: dict[str, str] = {}
    if not path.is_file():
        return out
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            k, v = k.strip().removeprefix("export ").strip(), v.strip()
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out[k] = v
    return out


@dataclass
class Trello:
    key: str = ""
    token: str = ""
    writes_enabled: bool = False
    timeout: float = 30
    retries: int = 4
    opener: object = field(default=None, repr=False)   # tests inject a fake urlopen

    def __post_init__(self):
        env = read_env()
        self.key = self.key or os.environ.get("TRELLO_API_KEY") or env.get("TRELLO_API_KEY", "")
        self.token = self.token or os.environ.get("TRELLO_TOKEN") or env.get("TRELLO_TOKEN", "")
        if not (self.key and self.token):
            raise RuntimeError("Trello credentials missing: copy .env.example to .env and fill in TRELLO_API_KEY and TRELLO_TOKEN")
        self.opener = self.opener or urllib.request.urlopen

    def _call(self, method: str, path: str, params: dict | None = None):
        url = f"{API}/{path.lstrip('/')}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        req = urllib.request.Request(url, method=method, headers={
            "Accept": "application/json",
            "Authorization": f'OAuth oauth_consumer_key="{self.key}", oauth_token="{self.token}"'})
        delay = 2.0
        for attempt in range(self.retries + 1):
            try:
                with self.opener(req, timeout=self.timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                retry = e.code == 429 or 500 <= e.code < 600
                if not retry or attempt == self.retries or method != "GET":
                    raise RuntimeError(f"Trello {method} {path}: HTTP {e.code} {e.read().decode('utf-8', 'replace')[:200]}") from None
            except urllib.error.URLError as e:
                if attempt == self.retries or method != "GET":
                    raise RuntimeError(f"Trello {method} {path}: {e.reason}") from None
            time.sleep(delay)
            delay *= 2

    def get(self, path: str, **params):
        return self._call("GET", path, {k: v for k, v in params.items() if v is not None})

    def comment(self, card_id: str, text: str) -> dict:
        if not self.writes_enabled:
            raise PermissionError("Trello writes are off: set [trello] allow_writes = true and run with --write")
        return self._call("POST", f"cards/{card_id}/actions/comments", {"text": text})

    def snapshot(self, board: str, list_ids: list[str] | None = None) -> Snapshot:
        b = self.get(f"boards/{board}", fields="name,shortLink")
        lists = self.get(f"boards/{b['id']}/lists", filter="all", fields="name,closed,pos")
        fields = self.get(f"boards/{b['id']}/customFields")
        cards = []
        for lid in list_ids or [l["id"] for l in lists if not l.get("closed")]:
            cards += self.get(f"lists/{lid}/cards", customFieldItems="true", fields=CARD_FIELDS)
        return Snapshot(b, lists, fields, cards, f"live:{b.get('shortLink', board)}")
