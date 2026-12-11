"""Synthetic Trello boards whose IDs match config/trello_board.json. No real card data."""
from __future__ import annotations

import copy
import itertools

from videoflow import settings
from videoflow.trello.board import Snapshot, load_map

_ids = (f"{n:024x}" for n in itertools.count(0xB000))
_CHOICE = {"video_cut_down_required", "required_16x9", "required_vertical", "required_4x5", "language_free",
           "language_included", "subtitles_required", "approval_required"}


class Board:
    def __init__(self):
        self.map = load_map(settings.load().path("trello", "board_map"))
        self.defs, self.opts = [], {}
        for key, ref in self.map.fields.items():
            d = {"id": ref.id, "name": ref.name, "type": "text"}
            if key in _CHOICE:
                d.update(type="list", options=[])
                for text in ("True", "False"):
                    oid = next(_ids)
                    d["options"].append({"id": oid, "value": {"text": text}})
                    self.opts[(key, text)] = oid
            self.defs.append(d)

    def card(self, name="Video Cut Down | Arsenal FC | Goal of the week", lane="in_progress", pos=1000, desc=None, **fields):
        base = {"video_cut_down_required": "True", "required_16x9": "True", "required_vertical": "True",
                "required_4x5": "False", "language_free": "True", "subtitles_required": "False",
                "placeholder_asset_id": "10900", "collection_id": "901", "time_code_in": "00:00:02",
                "time_code_out": "00:00:14", "content_title": "Goal of the week"}
        base.update(fields)
        items = []
        for key, value in base.items():
            if value is None:
                continue
            fid = self.map.fields[key].id
            items.append({"idCustomField": fid, "idValue": self.opts[(key, value)], "value": None}
                         if (key, value) in self.opts else {"idCustomField": fid, "idValue": None, "value": {"text": value}})
        if desc is None:
            desc = "- **Instructions:**\n- **Links to footage:**\n  654321\n- **Synopsis:**\n  A goal"
        cid = next(_ids)
        return {"id": cid, "name": name, "desc": desc, "idList": self.map.lists[lane].id, "pos": pos, "closed": False,
                "isTemplate": False, "shortUrl": f"https://trello.com/c/{cid[-8:]}", "customFieldItems": items}

    def lists(self):
        return [{"id": r.id, "name": r.name, "closed": False} for r in self.map.lists.values()]

    def snapshot(self, *cards, lists=None):
        return Snapshot({"id": self.map.board_id, "name": "test"}, lists if lists is not None else self.lists(),
                        copy.deepcopy(self.defs), list(cards), "test")

    def export(self, *cards) -> dict:
        return {"id": self.map.board_id, "name": "test", "shortLink": self.map.short_link, "lists": self.lists(),
                "customFields": copy.deepcopy(self.defs), "cards": list(cards)}
