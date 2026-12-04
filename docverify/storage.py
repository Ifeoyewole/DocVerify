import os
import sqlite3
import secrets
from pathlib import Path
from contextlib import contextmanager
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
 document_id TEXT PRIMARY KEY, sha256 TEXT NOT NULL, issuer TEXT NOT NULL,
 document_type TEXT NOT NULL, issued_at TEXT NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('active','revoked')), revoked_at TEXT,
 signature TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
 id INTEGER PRIMARY KEY, document_id TEXT NOT NULL, event TEXT NOT NULL,
 occurred_at TEXT NOT NULL
);
"""


def home_path():
    return Path(os.environ.get("DOCVERIFY_HOME", "./instance")).resolve()


def private_write(path, data):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)


def initialize(home):
    home = Path(home)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    names = ["private.pem", "public.pem", "admin.token", "records.sqlite3"]
    if any((home / name).exists() for name in names):
        raise ValueError("Instance already exists or is incomplete; refusing to overwrite secrets")
    key = Ed25519PrivateKey.generate()
    private_write(home / "private.pem", key.private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    private_write(home / "public.pem", key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    private_write(home / "admin.token", secrets.token_urlsafe(32).encode())
    private_write(home / "records.sqlite3", b"")
    with db(home) as conn:
        conn.executescript(SCHEMA)


@contextmanager
def db(home):
    conn = sqlite3.connect(Path(home) / "records.sqlite3", timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def get_record(conn, doc_id):
    row = conn.execute("SELECT * FROM documents WHERE document_id=?", (doc_id,)).fetchone()
    return dict(row) if row else None
