"""Regression coverage for final registry privacy and integrity boundaries."""
import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from docverify.api import create_app
from docverify.core import new_id
from docverify.identity import LEGACY, bootstrap
from docverify.maintenance import backup
from docverify.security import BoundedJSON, MAX_API_BODY
from docverify.storage import db, initialize

PASSWORD = "synthetic security passphrase"


@pytest.fixture
def registry(tmp_path):
    home = tmp_path / "instance"
    initialize(home)
    with TestClient(create_app(home, "Test College")) as api:
        yield home, api


def root_login(home, api):
    bootstrap(home, "Test College", "root-user", PASSWORD)
    response = api.post("/api/auth/login", json={"username": "root-user", "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["token"]}


def test_api_rejects_pdf_upload_and_oversize_without_echo(registry):
    home, api = registry
    headers = {"Authorization": "Bearer " + (home / "admin.token").read_text()}
    route = "/api/documents"
    upload = api.post(route, headers=headers, files={"pdf": ("private.pdf", b"private PDF contents", "application/pdf")})
    assert upload.status_code == 415
    assert "private PDF contents" not in upload.text
    oversized = api.post(route, headers=headers, json={"pdf": "secret" * MAX_API_BODY})
    assert oversized.status_code == 413 and "secret" not in oversized.text
    for response in (upload, oversized):
        assert response.headers["cache-control"] == "no-store"
    with db(home) as conn:
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 0


def test_streamed_oversized_body_is_bounded_before_application():
    called = False
    async def downstream(scope, receive, send):
        nonlocal called
        called = True

    messages = iter([
        {"type": "http.request", "body": b"x" * MAX_API_BODY, "more_body": True},
        {"type": "http.request", "body": b"y", "more_body": False},
    ])
    async def receive():
        return next(messages)
    sent = []
    async def send(message):
        sent.append(message)
    scope = {"type": "http", "method": "POST", "path": "/api/documents",
             "headers": [(b"content-type", b"application/json")]}
    asyncio.run(BoundedJSON(downstream)(scope, receive, send))
    assert not called
    assert sent[0]["status"] == 413


def test_chunked_json_and_bodyless_revocation(registry):
    home, api = registry
    auth = {"Authorization": "Bearer " + (home / "admin.token").read_text()}
    doc = {"document_id": new_id(), "sha256": "b" * 64, "document_type": "Certificate"}
    payload = json.dumps(doc).encode()
    response = api.post("/api/documents", headers=auth | {"Content-Type": "application/json"},
                        content=iter([payload[:20], payload[20:]]))
    assert response.status_code == 201
    assert api.post("/api/documents/" + doc["document_id"] + "/revoke", headers=auth).status_code == 200


def test_account_endpoints_reject_extra_fields_and_coerced_status(registry):
    home, api = registry
    root = root_login(home, api)
    route = f"/api/institutions/{LEGACY}/accounts"
    created = api.post(route, headers=root, json={"username": "test-issuer", "password": PASSWORD})
    assert created.status_code == 201
    account = route + "/" + created.json()["id"]
    response = api.patch(account, headers=root, json={"enabled": "false"})
    assert response.status_code == 422
    response = api.patch(account, headers=root, json={"enabled": False, "pdf": "private document"})
    assert response.status_code == 422 and "private document" not in response.text
    assert api.post("/api/auth/login", json={"username": "test-issuer", "password": PASSWORD,
                    "unexpected": "private field"}).status_code == 422
    with db(home) as conn:
        assert conn.execute("SELECT enabled FROM accounts WHERE username='test-issuer'").fetchone()[0] == 1


def test_invalid_password_hash_fails_closed(registry):
    home, api = registry
    root_login(home, api)
    with db(home) as conn:
        conn.execute("UPDATE accounts SET password_hash='invalid encoded hash'")
    response = api.post("/api/auth/login", json={"username": "root-user", "password": PASSWORD})
    assert response.status_code == 401
    assert PASSWORD not in response.text and "invalid encoded hash" not in response.text


def test_tampered_audit_blocks_report_restart_and_backup(registry, tmp_path):
    home, api = registry
    root = root_login(home, api)
    with db(home) as conn:
        conn.execute("UPDATE admin_audit SET event='changed' WHERE id=1")
    response = api.get("/api/reports/audit", headers=root)
    assert response.status_code == 409
    with pytest.raises(ValueError, match="Invalid audit chain"):
        create_app(home)
    destination = tmp_path / "backup"
    with pytest.raises(ValueError, match="Invalid audit chain"):
        backup(home, destination)
    assert not destination.exists()


def test_public_lookup_error_is_not_cached(registry):
    _, api = registry
    response = api.get("/verify/" + new_id())
    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
