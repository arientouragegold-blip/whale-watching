"""SQLite state: what has been alerted (dedup), alerts waiting to be sent, and small key-value state."""
import json
import sqlite3
import time
from pathlib import Path


class State:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.c = sqlite3.connect(path)
        self.c.executescript(
            """
            CREATE TABLE IF NOT EXISTS seen (key TEXT PRIMARY KEY, kind TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS outbox (key TEXT PRIMARY KEY, payload TEXT, ts INTEGER);
            CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
            """
        )
        self.c.commit()

    # --- dedup -------------------------------------------------------------
    def is_seen(self, key: str) -> bool:
        return self.c.execute("SELECT 1 FROM seen WHERE key=?", (key,)).fetchone() is not None

    def mark_seen(self, key: str, kind: str = ""):
        self.c.execute("INSERT OR IGNORE INTO seen VALUES (?,?,?)", (key, kind, int(time.time())))
        self.c.commit()

    def queue(self, alert) -> bool:
        """Queue an alert unless its key was already alerted. Returns True if queued."""
        if self.is_seen(alert.key):
            return False
        with self.c:
            self.c.execute("INSERT OR IGNORE INTO seen VALUES (?,?,?)", (alert.key, alert.section, int(time.time())))
            self.c.execute("INSERT OR REPLACE INTO outbox VALUES (?,?,?)", (alert.key, json.dumps(alert.to_dict()), int(time.time())))
        return True

    def pending(self):
        return [(k, json.loads(p)) for k, p in self.c.execute("SELECT key, payload FROM outbox ORDER BY ts")]

    def sent(self, keys):
        with self.c:
            self.c.executemany("DELETE FROM outbox WHERE key=?", [(k,) for k in keys])

    # --- key-value ---------------------------------------------------------
    def get(self, k, default=None):
        row = self.c.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(row[0]) if row else default

    def set(self, k, v):
        with self.c:
            self.c.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v)))

    def prune(self, days=90):
        with self.c:
            self.c.execute("DELETE FROM seen WHERE ts < ?", (int(time.time()) - days * 86400,))
