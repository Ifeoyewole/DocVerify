"""SQLite identity migration, credentials, tenant signing keys and audit events."""
import hashlib
import hmac
import json
import re
import secrets
import time
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .core import load_private, new_id, now
from .storage import db, private_write

LEGACY = "0" * 32
USERNAME = re.compile(r"[a-z0-9][a-z0-9_.-]{2,63}")
SESSION_SECONDS = 8 * 3600
PASSWORDS = PasswordHasher()
SCHEMA = (
    """CREATE TABLE IF NOT EXISTS institutions (
      id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
      status TEXT NOT NULL CHECK(status IN ('pending','active','suspended')),
      active_key TEXT)""",
    """CREATE TABLE IF NOT EXISTS accounts (
      id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
      role TEXT NOT NULL CHECK(role IN ('superadmin','institution_admin','issuer')),
      institution_id TEXT REFERENCES institutions(id),
      enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
      CHECK((role = 'superadmin') = (institution_id IS NULL)))""",
    """CREATE TABLE IF NOT EXISTS sessions (
      digest TEXT PRIMARY KEY, account_id TEXT NOT NULL REFERENCES accounts(id),
      expires INTEGER NOT NULL)""",
    "CREATE INDEX IF NOT EXISTS session_account ON sessions(account_id)",
    """CREATE TABLE IF NOT EXISTS signing_keys (
      id TEXT PRIMARY KEY, institution_id TEXT NOT NULL REFERENCES institutions(id))""",
    """CREATE TABLE IF NOT EXISTS admin_audit (
      id INTEGER PRIMARY KEY, actor_id TEXT, institution_id TEXT, target_id TEXT,
      event TEXT NOT NULL, occurred_at TEXT NOT NULL, mac TEXT)""",
    """CREATE TABLE IF NOT EXISTS login_limits (
      address TEXT PRIMARY KEY, window INTEGER NOT NULL, attempts INTEGER NOT NULL)""",
)


def migrate(home, issuer):
    with db(home) as conn:
        conn.execute("BEGIN IMMEDIATE")
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version == 2:
            return
        # Create the local HMAC key only on first import. Losing it after migration is an error.
        key_path = Path(home) / "audit.key"
        if not key_path.exists():
            private_write(key_path, secrets.token_bytes(32))
        if version == 1:
            conn.execute("ALTER TABLE admin_audit ADD COLUMN mac TEXT")
            previous = ""
            for row in conn.execute("SELECT * FROM admin_audit ORDER BY id"):
                values = tuple(row[column] for column in ("id", "actor_id", "institution_id", "target_id", "event", "occurred_at"))
                previous = audit_mac(conn, previous, values)
                conn.execute("UPDATE admin_audit SET mac=? WHERE id=?", (previous, row["id"]))
            conn.execute("PRAGMA user_version = 2")
            return
        if version != 0:
            raise ValueError("Unsupported database schema version")
        for statement in SCHEMA:
            conn.execute(statement)
        conn.execute("ALTER TABLE documents ADD COLUMN institution_id TEXT REFERENCES institutions(id)")
        conn.execute("ALTER TABLE documents ADD COLUMN key_id TEXT REFERENCES signing_keys(id)")
        conn.execute("CREATE INDEX documents_tenant ON documents(institution_id, issued_at, document_id)")
        conn.execute("INSERT INTO institutions VALUES(?,?,?,'active',NULL)",
                     (LEGACY, issuer, issuer.casefold()))
        conn.execute("PRAGMA user_version = 2")


def audit_key(conn):
    database = Path(conn.execute("PRAGMA database_list").fetchone()[2])
    key = (database.parent / "audit.key").read_bytes()
    if len(key) != 32:
        raise ValueError("Invalid audit key")
    return key


def audit_mac(conn, previous, fields):
    payload = json.dumps([previous, *fields], separators=(",", ":"), ensure_ascii=False).encode()
    return hmac.digest(audit_key(conn), payload, "sha256").hex()


def audit(conn, actor, tenant, target, event):
    row = conn.execute("SELECT id,mac FROM admin_audit ORDER BY id DESC LIMIT 1").fetchone()
    fields = (row["id"] + 1 if row else 1, actor, tenant, target, event, now())
    conn.execute(
        "INSERT INTO admin_audit(id,actor_id,institution_id,target_id,event,occurred_at,mac) VALUES(?,?,?,?,?,?,?)",
        (*fields, audit_mac(conn, row["mac"] if row else "", fields)),
    )


def audit_head(conn):
    previous = ""
    audit_key(conn)
    count = 0
    for row in conn.execute("SELECT * FROM admin_audit ORDER BY id"):
        count += 1
        fields = tuple(row[column] for column in ("id", "actor_id", "institution_id", "target_id", "event", "occurred_at"))
        expected = audit_mac(conn, previous, fields)
        if row["id"] != count or not row["mac"] or not hmac.compare_digest(expected, row["mac"]):
            raise ValueError(f"Invalid audit chain at event {count}")
        previous = expected
    return {"events": count, "head": previous}


def normalize(username):
    return username.strip().lower()


def password_hash(password):
    if not 12 <= len(password) <= 128:
        raise ValueError("Password must contain 12–128 characters")
    return PASSWORDS.hash(password)


def verify_password(encoded, password):
    try:
        return PASSWORDS.verify(encoded, password)
    except (InvalidHashError, VerificationError):
        return False


def managed(conn):
    return conn.execute("SELECT 1 FROM accounts WHERE role='superadmin'").fetchone() is not None


def insert_account(conn, username, encoded, role, tenant):
    username = normalize(username)
    if not USERNAME.fullmatch(username):
        raise ValueError("Use 3–64 letters, digits, dots, hyphens or underscores for the username")
    account_id = new_id()
    conn.execute("INSERT INTO accounts(id,username,password_hash,role,institution_id) VALUES(?,?,?,?,?)",
                 (account_id, username, encoded, role, tenant))
    return account_id


def bootstrap(home, issuer, username, password):
    if not all((Path(home) / filename).is_file() for filename in ("private.pem", "public.pem", "records.sqlite3")):
        raise ValueError("Initialize DocVerify before bootstrapping accounts")
    migrate(home, issuer)
    encoded = password_hash(password)
    with db(home) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if managed(conn):
            raise ValueError("A superadmin already exists")
        account_id = insert_account(conn, username, encoded, "superadmin", None)
        audit(conn, account_id, None, account_id, "bootstrapped")


def recover_superadmin(home, username, password):
    """Reset an existing enabled superadmin through local instance access."""
    if not (Path(home) / "records.sqlite3").is_file():
        raise ValueError("Managed instance database not found")
    username = normalize(username)
    encoded = password_hash(password)
    with db(home) as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("PRAGMA user_version").fetchone()[0] != 2:
            raise ValueError("Recovery requires the current managed database schema")
        row = conn.execute(
            "SELECT id,password_hash FROM accounts WHERE username=? AND role='superadmin' AND enabled=1",
            (username,),
        ).fetchone()
        if row is None:
            raise ValueError("No enabled superadmin matches that username")
        audit_head(conn)
        if verify_password(row["password_hash"], password):
            raise ValueError("Choose a different password")
        conn.execute("UPDATE accounts SET password_hash=? WHERE id=?", (encoded, row["id"]))
        conn.execute("DELETE FROM sessions WHERE account_id=?", (row["id"],))
        audit(conn, None, None, row["id"], "superadmin_recovered")


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def create_session(conn, account_id):
    timestamp = int(time.time())
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM sessions WHERE expires<=?", (timestamp,))
    conn.execute("INSERT INTO sessions VALUES(?,?,?)",
                 (digest(token), account_id, timestamp + SESSION_SECONDS))
    return token


def new_signing_key(home, conn, tenant):
    key_id = new_id()
    directory = Path(home) / "signing-keys"
    directory.mkdir(mode=0o700, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    private_write(directory / (key_id + ".pem"), key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    conn.execute("INSERT INTO signing_keys VALUES(?,?)", (key_id, tenant))
    conn.execute("UPDATE institutions SET active_key=? WHERE id=?", (key_id, tenant))
    return key_id


def signing_key(home, key_id):
    if not re.fullmatch(r"[a-f0-9]{32}", key_id):
        raise ValueError("Invalid key identifier")
    return load_private(Path(home) / "signing-keys" / (key_id + ".pem"))
