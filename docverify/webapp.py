"""Local browser workspace. The public registry can be hosted separately."""
import argparse
import os
import secrets
import tempfile
import threading
import time
import warnings
import webbrowser
from getpass import getpass, GetPassWarning
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from cryptography.hazmat.primitives import serialization
from fastapi import HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from . import cli, identity
from .accounts_api import authenticate
from .api import create_app
from .client import issue_file, RegistrationUncertain
from .core import ID_RE
from .pdf import MAX_PDF_BYTES, PLACEMENTS, open_pdf, preview_pdf
from .reports import export_counts
from .storage import db, home_path, initialize

ASSETS = Path(__file__).with_name("web_assets")
IMAGE_LIMIT = 10 * 1024 * 1024
TYPES = ("Academic certificate", "Admission letter", "Transcript", "Employment letter", "Other document")
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' blob:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
}


def local_trust(home, directory):
    """Same-machine registry trust, derived from the protected local instance.
    Never import a public key from an untrusted HTTP response."""
    directory.mkdir()
    (directory / "public.pem").write_bytes((home / "public.pem").read_bytes())
    with db(home) as conn:
        keys = [row["id"] for row in conn.execute("SELECT id FROM signing_keys")]
    for key_id in keys:
        key = identity.signing_key(home, key_id).public_key()
        (directory / (key_id + ".pem")).write_bytes(key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo))
    return directory


def create_workspace(home, port=8000, issuer=None):
    home = Path(home).resolve()
    origin = f"http://127.0.0.1:{port}"
    host = urlsplit(origin).netloc
    secret = secrets.token_urlsafe(32)
    app = create_app(home, issuer)

    def local(request, write=False):
        if request.headers.get("host") != host:
            raise HTTPException(403, "Local workspace requires the printed loopback URL")
        if write and (request.headers.get("origin") != origin
                      or not secrets.compare_digest(request.headers.get("x-docverify-local", ""), secret)):
            raise HTTPException(403, "Invalid local workspace request")
        if request.headers.get("sec-fetch-site") == "cross-site":
            raise HTTPException(403, "Cross-site workspace requests are not allowed")

    def actor(request, roles):
        token = request.headers.get("authorization")
        with db(home) as conn:
            account = authenticate(conn, token)
        if account["role"] not in roles:
            raise HTTPException(403, "Insufficient permissions")
        return token[7:]

    async def receive_file(request, path, limit):
        if request.headers.get("content-type", "").split(";", 1)[0] != "application/octet-stream":
            raise HTTPException(415, "Select a local file")
        if request.headers.get("content-encoding", "identity").lower() != "identity":
            raise HTTPException(415, "Encoded file requests are unsupported")
        length = request.headers.get("content-length")
        if length is not None:
            if not length.isascii() or not length.isdecimal() or len(length) > 10:
                raise HTTPException(400, "Invalid file size")
            if int(length) > limit:
                raise HTTPException(413, "File exceeds the local processing limit")
        size = 0
        with path.open("xb") as stream:
            async for chunk in request.stream():
                size += len(chunk)
                if size > limit:
                    raise HTTPException(413, "File exceeds the local processing limit")
                stream.write(chunk)
        if not size:
            raise HTTPException(422, "Select a nonempty file")

    async def safe_work(fn, *args):
        try:
            return await run_in_threadpool(fn, *args)
        except RegistrationUncertain as exc:
            # Never return an unconfirmed PDF as an authenticated download.
            raise HTTPException(409, f"Registration unconfirmed. Do not distribute. Reference: {exc.document_id}. Ask an administrator to reconcile the record.") from exc
        except httpx.HTTPStatusError as exc:
            code = exc.response.status_code
            raise HTTPException(code if code in (401, 403, 404, 409, 422, 429) else 502,
                                "Registry rejected the operation; verify credentials and document reference") from exc
        except httpx.HTTPError as exc:
            raise HTTPException(503, "Registry connection unavailable") from exc
        except (OSError, ValueError, RuntimeError) as exc:
            message = str(exc) if isinstance(exc, ValueError) else "Local processing failed"
            raise HTTPException(422, message[:300]) from exc

    @app.middleware("http")
    async def workspace_headers(request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/workspace") or request.url.path == "/":
            for name, value in HEADERS.items():
                response.headers[name] = value
        return response

    @app.get("/", include_in_schema=False)
    def root(request: Request):
        local(request)
        return RedirectResponse("/workspace", status_code=303)

    @app.get("/workspace", include_in_schema=False)
    def workspace(request: Request):
        local(request)
        return HTMLResponse((ASSETS / "index.html").read_text(encoding="utf-8").replace("__LOCAL_TOKEN__", secret))

    @app.get("/workspace/assets/{name}", include_in_schema=False)
    def asset(name: str, request: Request):
        local(request)
        types = {"app.css": "text/css", "app.js": "text/javascript"}
        if name not in types:
            raise HTTPException(404, "Asset not found")
        return Response((ASSETS / name).read_bytes(), media_type=types[name])

    @app.post("/workspace/preview", include_in_schema=False)
    async def preview(request: Request, page: int = 1):
        local(request, True)
        with tempfile.TemporaryDirectory(prefix="docverify-local-") as tmp:
            source = Path(tmp) / "source.pdf"
            await receive_file(request, source, MAX_PDF_BYTES)
            def render():
                with open_pdf(source) as pdf:
                    count = pdf.page_count
                return count, preview_pdf(source, page)
            count, png = await safe_work(render)
            return Response(png, media_type="image/png", headers={"X-Page-Count": str(count)})

    @app.post("/workspace/issue", include_in_schema=False)
    async def issue(request: Request):
        local(request, True)
        token = actor(request, {"issuer", "institution_admin"})
        dtype = request.headers.get("x-document-type", TYPES[0])
        placement = request.headers.get("x-qr-placement", "append")
        if dtype not in TYPES or placement not in PLACEMENTS:
            raise HTTPException(422, "Choose a supported document type and QR placement")
        with tempfile.TemporaryDirectory(prefix="docverify-local-") as tmp:
            directory = Path(tmp)
            source, output = directory / "source.pdf", directory / "issued.pdf"
            await receive_file(request, source, MAX_PDF_BYTES)
            def process():
                trust = local_trust(home, directory / "trust")
                record = issue_file(source, output, origin, trust, token, dtype, placement)
                return record, output.read_bytes()
            record, data = await safe_work(process)
            return Response(data, media_type="application/pdf", headers={
                "Content-Disposition": 'attachment; filename="verified.pdf"',
                "X-Document-Reference": record["document_id"],
            })

    @app.post("/workspace/verify", include_in_schema=False)
    async def verify(request: Request):
        local(request, True)
        reference = request.headers.get("x-document-reference") or None
        if reference and not ID_RE.fullmatch(reference):
            raise HTTPException(422, "Invalid document reference")
        with tempfile.TemporaryDirectory(prefix="docverify-local-") as tmp:
            directory = Path(tmp)
            source = directory / "source.pdf"
            await receive_file(request, source, MAX_PDF_BYTES)
            def process():
                trust = local_trust(home, directory / "trust")
                return cli.check_file(source, origin, trust, reference)
            result = await safe_work(process)
            return JSONResponse(result)

    @app.post("/workspace/scan", include_in_schema=False)
    async def scan(request: Request):
        local(request, True)
        with tempfile.TemporaryDirectory(prefix="docverify-local-") as tmp:
            source = Path(tmp) / "qr-image"
            await receive_file(request, source, IMAGE_LIMIT)
            def process():
                from PIL import Image
                from .scanner import scan_reference
                with Image.open(source) as image:
                    if image.width * image.height > 12_000_000:
                        raise ValueError("QR image is too large")
                reference = scan_reference(origin, image=source)
                return cli.request(origin, "GET", f"/api/documents/{reference}")
            return JSONResponse(await safe_work(process))

    @app.post("/workspace/report/{kind}/{extension}", include_in_schema=False)
    async def report(kind: str, extension: str, request: Request):
        local(request, True)
        token = actor(request, {"superadmin", "institution_admin"})
        if kind not in {"registry", "audit"} or extension not in {"csv", "pdf"}:
            raise HTTPException(422, "Unsupported report")
        with tempfile.TemporaryDirectory(prefix="docverify-local-") as tmp:
            output = Path(tmp) / f"report.{extension}"
            def process():
                rows = cli.request(origin, "GET", f"/api/reports/{kind}", token=token)
                export_counts(output, kind, rows)
                return output.read_bytes()
            data = await safe_work(process)
            return Response(data, media_type="text/csv" if extension == "csv" else "application/pdf",
                            headers={"Content-Disposition": f'attachment; filename="{kind}-report.{extension}"'})

    return app


def prepare_instance(home, issuer):
    home = Path(home)
    if not (home / "records.sqlite3").exists():
        initialize(home)
    identity.migrate(home, issuer)
    with db(home) as conn:
        managed = identity.managed(conn)
    if not managed:
        print("First-time setup: create a platform administrator. No default password.")
        username = input("Administrator username: ").strip()
        with warnings.catch_warnings():
            warnings.simplefilter("error", GetPassWarning)
            password = getpass("Administrator password (12+ characters): ")
            if password != getpass("Confirm password: "):
                raise ValueError("Passwords do not match")
        identity.bootstrap(home, issuer, username, password)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start DocVerify browser UI and Python registry")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--home", type=Path, default=home_path())
    parser.add_argument("--issuer", default=os.environ.get("DOCVERIFY_ISSUER", "Demo Institution"))
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    if not 1024 <= args.port <= 65535:
        parser.error("Port must be between 1024 and 65535")
    try:
        prepare_instance(args.home, args.issuer)
        app = create_workspace(args.home, args.port, args.issuer)
    except (OSError, ValueError, GetPassWarning) as exc:
        parser.exit(1, f"DocVerify setup failed: {exc}\n")
    url = f"http://127.0.0.1:{args.port}"
    print(f"DocVerify is starting at {url} — keep this terminal open.")
    if not args.no_browser:
        def open_when_ready():
            for _ in range(40):
                try:
                    if httpx.get(url + "/health", timeout=.3, trust_env=False).status_code == 200:
                        webbrowser.open(url)
                        return
                except httpx.HTTPError:
                    pass
                time.sleep(.25)
        threading.Thread(target=open_when_ready, daemon=True).start()
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False, proxy_headers=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
