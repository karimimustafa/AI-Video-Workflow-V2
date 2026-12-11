"""The worker's memory: one row per card it has taken, in a local SQLite file.

States: claimed (running), done (outputs made, waiting for review), failed (with the reason). A card is taken
again only when its row is removed (`videoflow ledger --release <card>`), so a crash never repeats work silently.
"""
from __future__ import annotations

import sqlite3
import time
from pathlib import Path

SCHEMA = """create table if not exists jobs (
  card_id text primary key, job_name text not null, state text not null check (state in ('claimed','done','failed')),
  message text default '', created real not null, updated real not null)"""


class Ledger:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.execute(SCHEMA)
        self.db.commit()

    def claim(self, card_id: str, job_name: str) -> bool:
        """True when the card was free and is now claimed by this worker."""
        now = time.time()
        try:
            self.db.execute("insert into jobs values (?, ?, 'claimed', '', ?, ?)", (card_id, job_name, now, now))
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    def finish(self, card_id: str, ok: bool, message: str = "") -> None:
        self.db.execute("update jobs set state = ?, message = ?, updated = ? where card_id = ?",
                        ("done" if ok else "failed", message[:2000], time.time(), card_id))
        self.db.commit()

    def release(self, card_id: str) -> bool:
        cur = self.db.execute("delete from jobs where card_id = ?", (card_id,))
        self.db.commit()
        return cur.rowcount > 0

    def taken(self) -> set[str]:
        return {r[0] for r in self.db.execute("select card_id from jobs")}

    def rows(self) -> list[dict]:
        cur = self.db.execute("select card_id, job_name, state, message, created, updated from jobs order by updated desc")
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]

    def close(self) -> None:
        self.db.close()
