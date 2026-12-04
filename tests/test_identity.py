import time

import pytest
from fastapi.testclient import TestClient

from docverify.api import create_app
from docverify.core import trusted_signature
from docverify.identity import LEGACY, bootstrap, digest
from docverify.storage import initialize, db

PASSWORD = "synthetic-passphrase-42"
DOC = {"document_id": "a" * 32, "sha256": "b" * 64, "document_type": "Certificate"}


def login(api, user, password=PASSWORD):
    return api.post("/api/auth/login", json={"username": user, "password": password})


def headers(response):
    assert response.status_code == 200, response.text
    return {"Authorization": "Bearer " + response.json()["token"]}


@pytest.fixture
def registry(tmp_path):
    home = tmp_path / "instance"
    initialize(home)
    with TestClient(create_app(home, "Legacy College")) as api:
        yield home, api


def setup(registry):
    home, api = registry
    bootstrap(home, "Legacy College", "root-user", PASSWORD)
    return headers(login(api, "root-user"))


def tenant(api, root, name, username, role="institution_admin", approve=True):
    response = api.post("/api/institutions", headers=root, json={"name": name})
    assert response.status_code == 201
    route = "/api/institutions/" + response.json()["id"]
    account = api.post(route + "/accounts", headers=root,
                       json={"username": username, "password": PASSWORD, "role": role})
    assert account.status_code == 201, account.text
    if approve:
        assert api.patch(route, headers=root, json={"status": "active"}).status_code == 200
    return route, account.json()["id"]


def test_upgrade_preserves_legacy_signature_and_disables_token(registry):
    home, api = registry
    legacy = {"Authorization": "Bearer " + (home / "admin.token").read_text()}
    old = api.post("/api/documents", json=DOC, headers=legacy).json()
    root = setup(registry)
    with pytest.raises(ValueError, match="already exists"):
        bootstrap(home, "Legacy College", "second-user", PASSWORD)
    denied = api.get("/api/admin/documents", headers=legacy)
    assert denied.status_code == 401
    assert denied.headers["cache-control"] == "no-store"
    old_id = DOC["document_id"]
    result = api.post(f"/api/documents/{old_id}/verify", json={"sha256": DOC["sha256"]}).json()
    assert result["record"]["signature"] == old["signature"]
    lookup = api.get(f"/api/documents/{old_id}")
    assert lookup.headers["cache-control"] == "no-store"
    assert "sha256" not in lookup.json() and "signature" not in lookup.json()
    assert api.post(f"/api/documents/{old_id}/verify",
                    json={"sha256": DOC["sha256"], "pdf": "private content"}).status_code == 422
    route = f"/api/institutions/{LEGACY}/accounts"
    assert api.post(route, headers=root, json={"username": "legacy-user", "password": PASSWORD,
                                               "role": "institution_admin"}).status_code == 201
    legacy_admin = headers(login(api, "legacy-user"))
    assert api.get("/api/admin/documents", headers=legacy_admin).json()["total"] == 1


def test_roles_tenant_scope_and_suspension(registry):
    _, api = registry
    root = setup(registry)
    a, _ = tenant(api, root, "College A", "alpha-admin", approve=False)
    b, _ = tenant(api, root, "College B", "beta-admin")
    assert login(api, "alpha-admin").status_code == 401
    assert api.patch(a, headers=root, json={"status": "active"}).status_code == 200
    alpha, beta = headers(login(api, "alpha-admin")), headers(login(api, "beta-admin"))
    assert api.post("/api/documents", json=DOC, headers=alpha).status_code == 201
    assert api.get("/api/admin/documents", headers=beta).json()["total"] == 0
    assert api.get("/api/admin/documents", headers=root).status_code == 403
    assert api.get(a + "/accounts", headers=beta).status_code == 404
    assert api.get(a + "/keys", headers=beta).status_code == 404
    revoke = f"/api/documents/{DOC['document_id']}/revoke"
    assert api.post(revoke, headers=beta).status_code == 404
    assert api.post(b + "/accounts", headers=beta, json={"username": "escalation",
                    "password": PASSWORD, "role": "institution_admin"}).status_code == 403
    response = api.post(a + "/accounts", headers=alpha, json={"username": "alpha-issuer", "password": PASSWORD})
    assert response.status_code == 201
    issuer = headers(login(api, "alpha-issuer"))
    assert api.post(revoke, headers=issuer).status_code == 403
    assert api.patch(a + "/accounts/" + response.json()["id"], headers=alpha, json={"enabled": False}).status_code == 200
    assert api.get("/api/admin/documents", headers=issuer).status_code == 401
    assert api.patch(a, headers=root, json={"status": "suspended"}).status_code == 200
    assert api.patch(a, headers=root, json={"status": "active"}).status_code == 200
    assert api.get("/api/admin/documents", headers=alpha).status_code == 401
    assert api.get(f"/api/documents/{DOC['document_id']}").json()["status"] == "active"


def test_revocation_expiry_password_change_and_secret_redaction(registry):
    home, api = registry
    root = setup(registry)
    token = root["Authorization"][7:]
    with db(home) as conn:
        assert conn.execute("SELECT digest FROM sessions").fetchone()[0] == digest(token)
        assert conn.execute("SELECT password_hash FROM accounts").fetchone()[0].startswith("$argon2id$")
        conn.execute("UPDATE sessions SET expires=?", (int(time.time()) - 1,))
    assert api.get("/api/admin/session", headers=root).status_code == 401
    root = headers(login(api, "root-user"))
    second = headers(login(api, "root-user"))
    assert api.post("/api/auth/logout", headers=second).status_code == 204
    assert api.get("/api/admin/session", headers=second).status_code == 401
    assert api.post("/api/auth/password", headers=root,
                    json={"current": PASSWORD, "replacement": PASSWORD + "new"}).status_code == 204
    assert api.get("/api/admin/session", headers=root).status_code == 401
    assert login(api, "root-user").status_code == 401
    assert login(api, "root-user", PASSWORD + "new").status_code == 200
    invalid = login(api, "root-user", "private" * 40)
    assert invalid.status_code == 422 and "private" not in invalid.text


def test_rotation_keeps_historical_keys_and_signed_tenant_binding(registry, tmp_path):
    _, api = registry
    root = setup(registry)
    route, _ = tenant(api, root, "College", "school-admin")
    admin = headers(login(api, "school-admin"))
    first = api.post("/api/documents", json=DOC, headers=admin).json()
    rotation = api.post(route + "/keys", headers=root)
    assert rotation.status_code == 201
    second = api.post("/api/documents", json=DOC | {"document_id": "c" * 32}, headers=admin).json()
    assert first["key_id"] != second["key_id"] == rotation.json()["key_id"]
    trust = tmp_path / "trust"
    trust.mkdir()
    assert not trusted_signature(first, trust)
    for key in api.get(route + "/keys", headers=admin).json():
        (trust / (key["key_id"] + ".pem")).write_text(key["public_key"])
    assert trusted_signature(first, trust) and trusted_signature(second, trust)
    assert not trusted_signature(first | {"institution_id": "f" * 32}, trust)
    assert not trusted_signature(first | {"key_id": "../public"}, trust)
    assert api.post(f"/api/documents/{DOC['document_id']}/revoke", headers=admin).status_code == 200
    revoked = api.post(f"/api/documents/{DOC['document_id']}/verify", json={"sha256": DOC["sha256"]}).json()
    assert revoked["result"] == "revoked" and trusted_signature(revoked["record"], trust)


def test_login_limit(registry, monkeypatch):
    from docverify import accounts_api

    _, api = registry
    clock = type("Clock", (), {"time": staticmethod(lambda: 1000)})
    monkeypatch.setattr(accounts_api, "time", clock)
    for _ in range(10):
        assert login(api, "unknown-user").status_code == 401
    assert login(api, "unknown-user").status_code == 429


def test_migrate_existing_phase_2_rows(tmp_path):
    from docverify.core import load_private, now, sign
    home = tmp_path / "legacy"
    initialize(home)
    row = DOC | {"issuer": "Original institution", "status": "active", "issued_at": now(), "revoked_at": None}
    signature = sign(row, load_private(home / "private.pem"))
    with db(home) as conn:
        conn.execute("""INSERT INTO documents VALUES(:document_id,:sha256,:issuer,:document_type,
                     :issued_at,:status,:revoked_at,:signature)""", row | {"signature": signature})
    with TestClient(create_app(home, "Original institution")) as api:
        result = api.post(f"/api/documents/{DOC['document_id']}/verify", json={"sha256": DOC["sha256"]})
        assert result.json()["record"]["signature"] == signature
    with db(home) as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0] == 1


def test_reports_are_tenant_scoped_and_aggregate_only(registry):
    _, api = registry
    root = setup(registry)
    tenant(api, root, "One", "one-admin")
    tenant(api, root, "Two", "two-admin")
    one, two = headers(login(api, "one-admin")), headers(login(api, "two-admin"))
    assert api.post("/api/documents", headers=one, json=DOC).status_code == 201
    assert api.get("/api/reports/registry", headers=two).json() == []
    assert api.get("/api/reports/registry").status_code == 401
    assert set(api.get("/api/reports/registry", headers=one).json()[0]) == {"day", "status", "count"}
    audit = api.get("/api/reports/audit", headers=one).json()
    assert all(set(row) == {"day", "event", "count"} for row in audit)
    assert any(row["event"] == "document_issued" for row in audit)
    assert not any(row["event"] == "document_issued" for row in api.get("/api/reports/audit", headers=two).json())


def test_audit_chain_and_backup_restore(registry, tmp_path):
    from docverify.maintenance import backup, maintain
    home, api = registry
    root = setup(registry)
    route, _ = tenant(api, root, "Backup university", "backup-admin")
    admin = headers(login(api, "backup-admin"))
    assert api.post("/api/documents", headers=admin, json=DOC).status_code == 201
    checked = maintain(home)
    assert checked["events"] > 0 and len(checked["head"]) == 64
    destination = tmp_path / "restore"
    backup(home, destination)
    with TestClient(create_app(destination)) as restored:
        assert restored.get("/api/admin/session", headers=admin).status_code == 401
        new_admin = headers(login(restored, "backup-admin"))
        assert restored.get("/api/admin/documents", headers=new_admin).json()["total"] == 1
        assert restored.get(route + "/keys", headers=new_admin).json() == api.get(route + "/keys", headers=admin).json()
    with db(home) as conn:
        conn.execute("UPDATE admin_audit SET event='changed' WHERE id=1")
    with pytest.raises(ValueError, match="Invalid audit chain"):
        maintain(home)


def test_missing_audit_key_fails_closed(registry):
    home, _ = registry
    (home / "audit.key").unlink()
    with pytest.raises(FileNotFoundError):
        create_app(home)
    assert not (home / "audit.key").exists()


def test_cli_recovers_superadmin_and_preserves_other_accounts(registry, monkeypatch, capsys):
    from docverify import cli
    from docverify.identity import audit_head

    home, api = registry
    root = setup(registry)
    tenant(api, root, "Recovery College", "recovery-admin")
    institution_admin = headers(login(api, "recovery-admin"))
    monkeypatch.setenv("DOCVERIFY_HOME", str(home))
    replacement = PASSWORD + "-recovered"
    prompts = iter([replacement, replacement])
    monkeypatch.setattr(cli, "getpass", lambda prompt: next(prompts))
    assert cli.main(["recover-superadmin", "ROOT-USER"]) == 0
    assert replacement not in capsys.readouterr().out
    assert api.get("/api/admin/session", headers=root).status_code == 401
    assert api.get("/api/admin/session", headers=institution_admin).status_code == 200
    assert login(api, "root-user", PASSWORD).status_code == 401
    assert login(api, "root-user", replacement).status_code == 200
    legacy = {"Authorization": "Bearer " + (home / "admin.token").read_text()}
    assert api.get("/api/admin/session", headers=legacy).status_code == 401
    with db(home) as conn:
        event = conn.execute("SELECT actor_id,target_id FROM admin_audit WHERE event='superadmin_recovered'").fetchone()
        assert event["actor_id"] is None
        assert event["target_id"] == conn.execute("SELECT id FROM accounts WHERE username='root-user'").fetchone()[0]
        assert audit_head(conn)["events"] > 0


def test_recovery_rejects_wrong_role_and_tampered_audit(registry):
    from docverify.identity import recover_superadmin

    home, api = registry
    root = setup(registry)
    tenant(api, root, "Recovery College", "recovery-admin")
    with pytest.raises(ValueError, match="No enabled superadmin"):
        recover_superadmin(home, "recovery-admin", PASSWORD + "-replacement")
    with pytest.raises(ValueError, match="different password"):
        recover_superadmin(home, "root-user", PASSWORD)
    with db(home) as conn:
        conn.execute("UPDATE admin_audit SET event='changed' WHERE id=1")
    with pytest.raises(ValueError, match="Invalid audit chain"):
        recover_superadmin(home, "root-user", PASSWORD + "-replacement")
    assert api.get("/api/admin/session", headers=root).status_code == 200


def test_recovery_without_terminal_keeps_password_hidden(registry, monkeypatch, capsys):
    from getpass import GetPassWarning
    from docverify import cli

    _, api = registry
    root = setup(registry)

    def unsafe_prompt(prompt):
        import warnings
        warnings.warn("terminal echo", GetPassWarning)
        pytest.fail("Recovery reached the password prompt without hidden input")

    monkeypatch.setattr(cli, "getpass", unsafe_prompt)
    assert cli.main(["recover-superadmin", "root-user"]) == 1
    assert "hidden password input" in capsys.readouterr().err
    assert api.get("/api/admin/session", headers=root).status_code == 200
