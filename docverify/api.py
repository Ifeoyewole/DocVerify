import hmac
import html
import os
from pathlib import Path
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.exceptions import RequestValidationError
from . import identity
from .accounts_api import authenticate, install
from pydantic import BaseModel, ConfigDict, Field
from .core import ID_RE, HASH_RE, load_private, sign, valid_signature, now
from .storage import db, get_record, home_path
from .security import BoundedJSON

class Register(BaseModel):
    model_config = ConfigDict(extra="forbid")
    document_id: str = Field(min_length=32, max_length=32)
    sha256: str = Field(min_length=64, max_length=64)
    document_type: str = Field(min_length=1, max_length=80)

class Check(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str = Field(min_length=64, max_length=64)


def create_app(home=None, issuer=None):
    home = Path(home or home_path())
    issuer = issuer or os.environ.get("DOCVERIFY_ISSUER", "Demo Institution")
    private = load_private(home / "private.pem")
    identity.migrate(home, issuer)
    with db(home) as conn:
        conn.execute("BEGIN")
        identity.audit_head(conn)
    token_path = home / "admin.token"
    token = token_path.read_text().strip() if token_path.exists() else None
    app = FastAPI(title="DocVerify", version="0.3.0")
    install(app, home)
    app.add_middleware(BoundedJSON)

    @app.middleware("http")
    async def api_response_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith(("/api/", "/verify/")):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({"detail": "Invalid request parameters"}, status_code=422)

    def admin(conn, auth, *, revoke=False):
        actor = authenticate(conn, auth, token)
        allowed = {"administrator", "institution_admin"} if revoke else {
            "administrator", "institution_admin", "issuer"
        }
        if actor["role"] not in allowed:
            raise HTTPException(403, "Insufficient permissions")
        return actor

    def document_key(conn, r):
        if r["key_id"] is None and r["institution_id"] is None:
            return private
        if not conn.execute("SELECT 1 FROM signing_keys WHERE id=? AND institution_id=?",
                            (r["key_id"], r["institution_id"])).fetchone():
            raise HTTPException(409, "Unknown record signing key")
        try:
            return identity.signing_key(home, r["key_id"])
        except (OSError, ValueError) as exc:
            raise HTTPException(409, "Record signing key unavailable") from exc

    def validate(conn, r):
        if not valid_signature(r, document_key(conn, r).public_key()):
            raise HTTPException(409, "Record signature invalid")
        return r

    def record(conn, doc_id, actor=None):
        if not ID_RE.fullmatch(doc_id):
            raise HTTPException(404, "Document not found")
        r = get_record(conn, doc_id)
        if not r or (actor and (r["institution_id"] or identity.LEGACY) != actor["institution_id"]):
            raise HTTPException(404, "Document not found")
        return validate(conn, r)

    def audit(conn, doc_id, event):
        conn.execute("INSERT INTO audit(document_id,event,occurred_at) VALUES(?,?,?)", (doc_id,event,now()))

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/admin/session")
    def session(authorization: str | None = Header(default=None)):
        with db(home) as conn:
            actor = authenticate(conn, authorization, token)
        return actor | {"issuer": actor["issuer"] or "Platform administration"}

    @app.get("/api/admin/documents")
    def documents(offset: int = 0, limit: int = 100, authorization: str | None = Header(default=None)):
        if offset < 0 or not 1 <= limit <= 100:
            raise HTTPException(422, "Invalid pagination")
        with db(home) as conn:
            conn.execute("BEGIN")
            actor = admin(conn, authorization)
            tenant = actor["institution_id"]
            scope = None if tenant == identity.LEGACY else tenant
            total, revoked = conn.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN status='revoked' THEN 1 END) "
                "FROM documents WHERE institution_id IS ?", (scope,)).fetchone()
            rows = [validate(conn, dict(row)) for row in conn.execute(
                "SELECT * FROM documents WHERE institution_id IS ? "
                "ORDER BY issued_at DESC, document_id DESC LIMIT ? OFFSET ?", (scope, limit, offset))]
        return {"total": total, "active": total-revoked, "revoked": revoked, "offset": offset, "records": rows}

    @app.post("/api/documents", status_code=201)
    def register(body: Register, authorization: str | None = Header(default=None)):
        if not ID_RE.fullmatch(body.document_id) or not HASH_RE.fullmatch(body.sha256):
            raise HTTPException(422, "Invalid identifier or SHA-256 digest")
        dtype = body.document_type.strip()
        if not dtype or any(ord(c) < 32 for c in dtype):
            raise HTTPException(422, "Invalid document type")
        with db(home) as conn:
            conn.execute("BEGIN IMMEDIATE")
            actor = admin(conn, authorization)
            if get_record(conn, body.document_id):
                raise HTTPException(409, "Identifier already registered")
            tenant = actor["institution_id"]
            r = dict(document_id=body.document_id, sha256=body.sha256, issuer=actor["issuer"],
                     document_type=dtype, issued_at=now(), status="active", revoked_at=None,
                     institution_id=None if tenant == identity.LEGACY else tenant, key_id=actor["active_key"])
            r["signature"] = sign(r, document_key(conn, r))
            conn.execute("""INSERT INTO documents(document_id,sha256,issuer,document_type,issued_at,status,
                           revoked_at,signature,institution_id,key_id) VALUES(:document_id,:sha256,:issuer,
                           :document_type,:issued_at,:status,:revoked_at,:signature,:institution_id,:key_id)""", r)
            audit(conn, body.document_id, "issued")
            identity.audit(conn, actor["id"], tenant, body.document_id, "document_issued")
        return r

    @app.get("/api/documents/{doc_id}")
    def lookup(doc_id: str):
        with db(home) as conn:
            r = record(conn, doc_id)
        return {k: r[k] for k in ("document_id", "issuer", "document_type", "issued_at", "status", "revoked_at")} | {"integrity": "not_checked"}

    @app.post("/api/documents/{doc_id}/verify")
    def verify(doc_id: str, body: Check):
        if not HASH_RE.fullmatch(body.sha256):
            raise HTTPException(422, "Invalid SHA-256 digest")
        with db(home) as conn:
            r = record(conn, doc_id)
        match = hmac.compare_digest(r["sha256"], body.sha256)
        if not match:
            return {"result": "hash_mismatch", "record_status": r["status"]}
        return {"result": "authentic" if r["status"] == "active" else "revoked", "record": r}

    @app.post("/api/documents/{doc_id}/revoke")
    def revoke(doc_id: str, authorization: str | None = Header(default=None)):
        with db(home) as conn:
            conn.execute("BEGIN IMMEDIATE")
            actor = admin(conn, authorization, revoke=True)
            r = record(conn, doc_id, actor)
            if r["status"] == "active":
                r.update(status="revoked", revoked_at=now())
                r["signature"] = sign(r, document_key(conn, r))
                conn.execute("UPDATE documents SET status=:status, revoked_at=:revoked_at, signature=:signature WHERE document_id=:document_id", r)
                audit(conn, doc_id, "revoked")
                identity.audit(conn, actor["id"], actor["institution_id"], doc_id, "document_revoked")
        return {"document_id": doc_id, "status": "revoked"}

    @app.get("/verify/{doc_id}", response_class=HTMLResponse)
    def qr_page(doc_id: str):
        result = lookup(doc_id)
        state = "Registered — file integrity not checked" if result["status"] == "active" else "Revoked — do not accept"
        fields = "".join(f"<dt>{html.escape(label)}</dt><dd>{html.escape(str(result[key]))}</dd>" for label,key in [("Issuer","issuer"),("Document type","document_type"),("Issued at (UTC)","issued_at"),("Reference","document_id")])
        # A Python-generated, script-free public status page. No upload form.
        return HTMLResponse(f"""<!doctype html><html lang='en'><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>DocVerify — document status</title>
<style>body{{font:1rem/1.5 system-ui,sans-serif;background:#f2f5f9;color:#172c44;margin:0;padding:clamp(1rem,5vw,3rem)}}
main{{max-width:42rem;margin:auto;background:white;padding:clamp(1rem,5vw,2rem);border:1px solid #dce4ec;border-radius:.75rem}}
h1{{font-size:1rem}}h2{{font-size:clamp(1.4rem,4vw,2rem)}}dt{{font-weight:600;margin-top:.75rem}}
dd{{margin:0;overflow-wrap:anywhere}}p{{margin-bottom:0}}</style><body><main><h1>DocVerify</h1><h2>{state}</h2><dl>{fields}</dl><p>A QR code can be copied. Use the original digital PDF and the local DocVerify tool to check its SHA-256 hash and issuer signature. No file is uploaded to this page.</p></main></body></html>""", headers={"Cache-Control":"no-store", "Referrer-Policy":"no-referrer", "X-Content-Type-Options":"nosniff", "Content-Security-Policy":"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"})

    return app
