import base64
import hashlib
import json
import re
import secrets
from pathlib import Path
from datetime import datetime, timezone
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

ID_RE = re.compile(r"[a-f0-9]{32}\Z")
HASH_RE = re.compile(r"[a-f0-9]{64}\Z")
FIELDS = ("document_id", "sha256", "issuer", "document_type", "issued_at", "status", "revoked_at")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def new_id():
    return secrets.token_hex(16)


def sha256_file(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def canonical(record):
    fields = FIELDS + ("institution_id", "key_id") if record.get("key_id") is not None else FIELDS
    return json.dumps({k: record[k] for k in fields}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def sign(record, key):
    return base64.b64encode(key.sign(canonical(record))).decode("ascii")


def valid_signature(record, key):
    try:
        key.verify(base64.b64decode(record["signature"], validate=True), canonical(record))
        return True
    except (InvalidSignature, ValueError, KeyError, TypeError):
        return False


def load_private(path):
    key = serialization.load_pem_private_key(Path(path).read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("Expected Ed25519 private key")
    return key


def load_public(path):
    key = serialization.load_pem_public_key(Path(path).read_bytes())
    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Expected Ed25519 public key")
    return key


def trusted_signature(record, source):
    """Use a pinned PEM, or a locally provisioned directory indexed by signing key ID."""
    source = Path(source)
    key_id = record.get("key_id")
    tenant = record.get("institution_id")
    if key_id is None and tenant is None:
        filename = "public.pem"
    elif isinstance(key_id, str) and isinstance(tenant, str) and ID_RE.fullmatch(key_id) and ID_RE.fullmatch(tenant):
        filename = key_id + ".pem"
    else:
        return False
    try:
        return valid_signature(record, load_public(source / filename if source.is_dir() else source))
    except (OSError, ValueError):
        return False
