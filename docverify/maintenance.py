"""Offline instance backup and short-lived credential cleanup."""
from pathlib import Path
import sqlite3
import time
from contextlib import closing
from tempfile import TemporaryDirectory

from .identity import audit_head
from .storage import db, private_write


def backup(home, destination):
    home, destination = Path(home).resolve(), Path(destination).resolve()
    if destination == home or home in destination.parents:
        raise ValueError("Use a new backup destination outside the instance")
    if not (home / "records.sqlite3").is_file():
        raise ValueError("Instance database missing")
    with TemporaryDirectory() as work:
        snapshot_path = Path(work) / "snapshot.sqlite3"
        with db(home) as conn, closing(sqlite3.connect(snapshot_path)) as snapshot:
            audit_head(conn)
            conn.backup(snapshot)
            if snapshot.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Database integrity check failed")
        database = snapshot_path.read_bytes()
    keys = [home / name for name in ("private.pem", "public.pem", "admin.token", "audit.key")]
    keys += list((home / "signing-keys").glob("*.pem"))
    # Read the source first, before reserving the new destination.
    files = [(key.relative_to(home), key.read_bytes()) for key in keys if key.exists()]
    destination.mkdir(mode=0o700)
    for relative, content in files:
        target = destination / relative
        target.parent.mkdir(mode=0o700, exist_ok=True)
        private_write(target, content)
    private_write(destination / "records.sqlite3", database)
    with db(destination) as conn:
        audit_head(conn)
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM login_limits")


def maintain(home):
    with db(home) as conn:
        conn.execute("BEGIN IMMEDIATE")
        head = audit_head(conn)
        timestamp = int(time.time())
        conn.execute("DELETE FROM sessions WHERE expires<=?", (timestamp,))
        conn.execute("DELETE FROM login_limits WHERE window<?", (timestamp // 60,))
        return head
