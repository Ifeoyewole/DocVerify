import re
from pathlib import Path

import fitz
import pytest
from fastapi.testclient import TestClient

from docverify import cli
from docverify.identity import LEGACY, bootstrap
from docverify.storage import initialize
from docverify.webapp import create_workspace

ORIGIN = "http://127.0.0.1:8000"
PASSWORD = "synthetic web passphrase 123"


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    home = tmp_path / "instance"
    initialize(home)
    bootstrap(home, "Demo College", "root-user", PASSWORD)
    with TestClient(create_workspace(home), base_url=ORIGIN) as api:
        def request(base, method, route, body=None, token=None):
            assert base == ORIGIN
            r = api.request(method, route, json=body, headers={"Authorization": "Bearer " + token} if token else {})
            r.raise_for_status()
            return None if r.status_code == 204 else r.json()
        monkeypatch.setattr(cli, "request", request)
        html = api.get("/workspace").text
        local = re.search(r'name="docverify-local" content="([^"]+)"', html)[1]
        headers = {"Origin": ORIGIN, "X-DocVerify-Local": local, "Content-Type": "application/octet-stream"}
        yield home, api, headers


def auth(api, username):
    r = api.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def sample():
    with fitz.open() as pdf:
        pdf.new_page().insert_text((40, 40), "Fictional certificate")
        return pdf.tobytes()


def test_workspace_assets_and_origin_guard(workspace):
    _, api, headers = workspace
    assert api.get("/").status_code == 200
    page = api.get("/workspace")
    assert "DocVerify" in page.text and "__LOCAL_TOKEN__" not in page.text
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert api.get("/workspace/assets/app.js").status_code == 200
    assert api.get("/workspace/assets/app.css").status_code == 200
    assert api.get("/workspace", headers={"Host": "example.test"}).status_code == 403
    assert api.post("/workspace/preview", content=sample()).status_code == 403
    assert api.post("/workspace/preview", content=sample(), headers=headers | {"Origin": "https://example.test"}).status_code == 403
    assert api.post("/workspace/preview", content=sample(), headers=headers | {"X-DocVerify-Local": "bad"}).status_code == 403


def test_web_issue_verify_tamper_and_revoke(workspace):
    home, api, headers = workspace
    root = auth(api, "root-user")
    route = api.post("/api/institutions", headers=root, json={"name": "Web College"}).json()["id"]
    assert api.patch("/api/institutions/"+route, headers=root, json={"status": "active"}).status_code == 200
    assert api.post("/api/institutions/"+route+"/accounts", headers=root, json={"username": "college-admin", "password": PASSWORD, "role": "institution_admin"}).status_code == 201
    admin = auth(api, "college-admin")
    original = sample()
    assert api.post("/workspace/issue", headers=headers, content=original).status_code == 401
    assert api.post("/workspace/issue", headers=headers | root, content=original).status_code == 403
    issued = api.post("/workspace/issue", headers=headers | admin | {"X-QR-Placement": "bottom-right"}, content=original)
    assert issued.status_code == 200, issued.text[:300]
    ref = issued.headers["X-Document-Reference"]
    assert issued.headers["content-type"] == "application/pdf"
    with fitz.open(stream=issued.content, filetype="pdf") as pdf:
        page = pdf[-1]
        qr_rects = [rect for item in page.get_images() for rect in page.get_image_rects(item[0])]
        assert len(qr_rects) == 1, qr_rects
        qr_clip = qr_rects[0] + (-8, -8, 8, 8)
        qr_image = page.get_pixmap(matrix=fitz.Matrix(8, 8), clip=qr_clip, alpha=False).tobytes("png")
    scanned = api.post("/workspace/scan", headers=headers, content=qr_image)
    assert scanned.status_code == 200, scanned.text
    assert scanned.json()["document_id"] == ref
    assert scanned.json()["integrity"] == "not_checked"
    with fitz.open(stream=issued.content, filetype="pdf") as pdf:
        assert pdf.page_count == 1
        pdf[0].insert_text((40,100), "Changed content")
        tampered = pdf.tobytes()
    assert api.post("/workspace/verify", headers=headers, content=issued.content).json()["result"] == "authentic"
    assert api.post("/workspace/verify", headers=headers, content=tampered).json()["result"] == "hash_mismatch"
    assert api.get("/api/documents/"+ref).json()["integrity"] == "not_checked"
    assert api.post("/api/documents/"+ref+"/revoke", headers=admin).status_code == 200
    assert api.post("/workspace/verify", headers=headers, content=issued.content).json()["result"] == "revoked"
    assert not list(home.rglob("*.pdf"))
    assert api.post("/workspace/report/registry/csv", headers=headers | admin).status_code == 200


def test_web_preview_and_invalid_file(workspace):
    _, api, headers = workspace
    result = api.post("/workspace/preview", headers=headers, content=sample())
    assert result.status_code == 200
    assert result.headers["X-Page-Count"] == "1"
    assert result.content.startswith(b"\x89PNG")
    assert api.post("/workspace/preview?page=2", headers=headers, content=sample()).status_code == 422
    assert api.post("/workspace/preview", headers=headers, content=b"broken").status_code == 422
    assert api.post("/workspace/preview", headers=headers | {"Content-Length": str(101*1024*1024)}, content=b"x").status_code == 413
