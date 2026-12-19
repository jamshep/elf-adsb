"""SQLite history: every overhead pass, and special aircraft (Boeing tests, Chinooks) seen near us.

The renderer keeps its working set in memory and flushes here every few
minutes and on shutdown, so the microSD sees a handful of small transactions
an hour. Startup reloads the recent window, so a restart (or the 04:00 reboot
after a kernel update) keeps the list and today's counts.

Nothing is deleted: this is the station's history. The devbox copies it to the
NAS every night (scripts/pull-to-nas.sh), but never the live file, which could
be caught mid-transaction: with a backup_dir, Store writes a consistent copy
there once a day after BACKUP_HOUR, and the devbox pulls that copy at 03:40.
To restore, stop the renderer and put the copy back as ticker.sqlite.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import threading
from collections.abc import Iterable
from pathlib import Path
from zoneinfo import ZoneInfo

from ticker.state import Pass

BACKUP_HOUR = 3  # local time; the devbox pulls data/renderer-backup/ at 03:40

SCHEMA = """
CREATE TABLE IF NOT EXISTS passes (
    zone TEXT NOT NULL,          -- "5km/10000ft": the overhead zone it was in
    hex TEXT NOT NULL,
    flight TEXT NOT NULL,        -- '' when no callsign was broadcast
    first_t REAL NOT NULL,       -- unix seconds
    last_t REAL NOT NULL,
    closest_km REAL NOT NULL,
    alt_at_closest INTEGER,      -- feet
    aircraft TEXT NOT NULL,      -- latest aircraft.json entry, as JSON
    PRIMARY KEY (zone, hex, flight, first_t)
);
CREATE INDEX IF NOT EXISTS passes_last_t ON passes (last_t);
CREATE TABLE IF NOT EXISTS boeing_near (  -- before 2026-12-06; copied into spotted
    hex TEXT NOT NULL,
    first_t REAL NOT NULL,
    PRIMARY KEY (hex, first_t)
);
CREATE TABLE IF NOT EXISTS spotted (
    kind TEXT NOT NULL,          -- events.SpotWatch.KIND: "boeing", "chinook"
    hex TEXT NOT NULL,
    first_t REAL NOT NULL,       -- first time within that watch's NEAR_NM
    PRIMARY KEY (kind, hex, first_t)
);
INSERT OR IGNORE INTO spotted SELECT 'boeing', hex, first_t FROM boeing_near;
"""


def zone_key(radius_km: float, ceiling_ft: int) -> str:
    return f"{radius_km:g}km/{ceiling_ft}ft"


class Store:
    def __init__(self, path: Path | str, backup_dir: Path | str | None = None):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)
        self._lock = threading.Lock()  # the poller flushes; shutdown may too
        self.backup_path = Path(backup_dir) / Path(path).name if backup_dir else None

    def backup_due(self, now: float, tz: ZoneInfo) -> bool:
        """Whether the copy in backup_dir is missing or older than the latest BACKUP_HOUR."""
        if not self.backup_path:
            return False
        local = dt.datetime.fromtimestamp(now, tz)
        cutoff = local.replace(hour=BACKUP_HOUR, minute=0, second=0, microsecond=0)
        if local < cutoff:
            cutoff -= dt.timedelta(days=1)
        try:
            return self.backup_path.stat().st_mtime < cutoff.timestamp()
        except FileNotFoundError:
            return True

    def backup(self) -> Path:
        """Write a consistent copy to backup_path with SQLite's backup API.

        It goes to a temporary file first and is renamed into place, so a reader
        (the devbox's rsync) sees either the old copy or the new one, never half.
        """
        assert self.backup_path, "Store has no backup_dir"
        self.backup_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.backup_path.with_name(self.backup_path.name + ".tmp")
        tmp.unlink(missing_ok=True)
        out = sqlite3.connect(tmp)
        try:
            with self._lock:
                self.db.backup(out)
        finally:
            out.close()
        os.replace(tmp, self.backup_path)
        return self.backup_path

    def save_passes(self, zone: str, passes: Iterable[Pass]) -> int:
        rows = [(zone, p.hex, p.flight or "", p.first_t, p.last_t, p.closest_km, p.alt_at_closest,
                 json.dumps(p.aircraft, separators=(",", ":"))) for p in passes]
        with self._lock, self.db:
            self.db.executemany("INSERT OR REPLACE INTO passes VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
        return len(rows)

    def load_passes(self, zone: str, since: float) -> list[Pass]:
        with self._lock:
            rows = self.db.execute(
                "SELECT hex, flight, first_t, last_t, closest_km, alt_at_closest, aircraft FROM passes"
                " WHERE zone = ? AND last_t >= ? ORDER BY first_t", (zone, since)).fetchall()
        return [Pass(h, f or None, ft, lt, km, alt, json.loads(ac)) for h, f, ft, lt, km, alt, ac in rows]

    def save_spotted(self, kind: str, near: dict[str, float]) -> None:
        with self._lock, self.db:
            self.db.executemany("INSERT OR IGNORE INTO spotted VALUES (?, ?, ?)",
                                [(kind, h, t) for h, t in near.items()])

    def load_spotted(self, kind: str, since: float) -> dict[str, float]:
        with self._lock:
            rows = self.db.execute("SELECT hex, MAX(first_t) FROM spotted WHERE kind = ? AND first_t >= ?"
                                   " GROUP BY hex", (kind, since)).fetchall()
        return dict(rows)

    def close(self) -> None:
        with self._lock:
            self.db.close()
