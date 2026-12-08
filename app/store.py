import json
import os
import secrets
import sqlite3
import time
from contextlib import closing
from pathlib import Path

MAX_AGE = 24 * 60 * 60


def _connect():
    path = Path(os.environ.get("POLICYDIFF_DB", Path(__file__).parent.parent / "data" / "policydiff.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS sessions (id TEXT PRIMARY KEY, data TEXT NOT NULL, updated REAL NOT NULL)")
    return db


def create():
    sid = secrets.token_urlsafe(16)
    save(sid, {})
    return sid


def load(sid):
    with closing(_connect()) as db:
        row = db.execute("SELECT data FROM sessions WHERE id = ?", (sid,)).fetchone()
    return json.loads(row[0]) if row else None


def save(sid, session):
    with closing(_connect()) as db, db:
        db.execute("INSERT OR REPLACE INTO sessions VALUES (?, ?, ?)", (sid, json.dumps(session), time.time()))


def cleanup(now=None, max_age=MAX_AGE):
    """Delete everything not changed for max_age seconds. Returns how many comparisons were removed."""
    with closing(_connect()) as db, db:
        return db.execute("DELETE FROM sessions WHERE updated < ?", ((now or time.time()) - max_age,)).rowcount
