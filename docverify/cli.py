import argparse
from getpass import getpass
import os
import json
import sys
from urllib.parse import urlsplit
from pathlib import Path
import httpx
from .core import sha256_file, trusted_signature
from .storage import home_path, initialize
from .pdf import extract_id, verification_url, preview_pdf, PLACEMENTS, open_pdf


def request(base, method, route, body=None, token=None):
    # Reject unencrypted remote connections, including accidental token disclosure.
    verification_url(base, "0" * 32)
    headers = {"Authorization": "Bearer " + token} if token else {}
    with httpx.Client(timeout=20, follow_redirects=False,
                      trust_env=urlsplit(base).hostname not in {'127.0.0.1', 'localhost', '::1'}) as client:
        res = client.request(method, base.rstrip("/") + route, json=body, headers=headers)
        res.raise_for_status()
        return None if res.status_code == 204 else res.json()


def check_file(path, base, public_key, doc_id=None):
    if doc_id:
        with open_pdf(path):
            pass
    doc_id = doc_id or extract_id(path)
    digest = sha256_file(path)
    from .core import ID_RE
    if not ID_RE.fullmatch(doc_id):
        raise ValueError("Invalid document ID")
    result = request(base, "POST", f"/api/documents/{doc_id}/verify", {"sha256": digest})
    if result.get("result") in ("authentic", "revoked"):
        r = result.get("record", {})
        if (not trusted_signature(r, public_key) or r.get("document_id") != doc_id or r.get("sha256") != digest or
            r.get("status") != ("active" if result["result"] == "authentic" else "revoked")):
            raise ValueError("Signed record failed local validation; document not verified")
    elif result.get("result") != "hash_mismatch":
        raise ValueError("Unexpected verification response")
    return result


def with_session(args, operation):
    if not args.username:
        if not args.token_file:
            raise ValueError("Supply --username or --token-file")
        return operation(args.token_file.read_text().strip())
    auth = request(args.base_url, "POST", "/api/auth/login",
                   {"username": args.username, "password": getpass("Password: ")})
    try:
        return operation(auth["token"])
    finally:
        try:
            request(args.base_url, "POST", "/api/auth/logout", token=auth["token"])
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 401:
                print("Could not confirm session logout.", file=sys.stderr)
        except httpx.HTTPError:
            print("Could not confirm session logout.", file=sys.stderr)


def main(argv=None):
    p = argparse.ArgumentParser(prog="docverify")
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Generate local keys, token and database")
    bootstrap = sub.add_parser("bootstrap", help="Enable managed accounts and disable the legacy token")
    bootstrap.add_argument("username")
    recovery = sub.add_parser("recover-superadmin", help="Reset a superadmin using local instance access")
    recovery.add_argument("username")
    manage = sub.add_parser("manage", help="Call account and institution management operations")
    manage.add_argument("method", choices=("GET", "POST", "PATCH"))
    manage.add_argument("route")
    manage.add_argument("--name")
    manage.add_argument("--user")
    manage.add_argument("--role", choices=("institution_admin", "issuer"), default="issuer")
    manage.add_argument("--status", choices=("active", "suspended", "enabled", "disabled"))
    scan = sub.add_parser("scan", help="Decode a QR image or camera locally and check registration")
    source = scan.add_mutually_exclusive_group(required=True)
    source.add_argument("--image", type=Path)
    source.add_argument("--camera", type=int)
    report = sub.add_parser("report", help="Export aggregate counts as CSV or PDF")
    report.add_argument("kind", choices=("registry", "audit"))
    report.add_argument("output", type=Path)
    report.add_argument("--token-file", type=Path)
    backup = sub.add_parser("backup", help="Back up an offline instance into a new directory")
    backup.add_argument("destination", type=Path)
    sub.add_parser("maintain", help="Verify the audit chain and purge expired credentials")
    serve = sub.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--tls-cert", type=Path)
    serve.add_argument("--tls-key", type=Path)
    serve.add_argument("--trusted-proxy", help="Single trusted reverse-proxy address")
    issue = sub.add_parser("issue")
    issue.add_argument("source", type=Path)
    issue.add_argument("output", type=Path)
    issue.add_argument("--type", default="Academic certificate")
    issue.add_argument("--token-file", type=Path, default=home_path()/"admin.token")
    issue.add_argument("--public-key", type=Path, default=home_path()/"public.pem")
    issue.add_argument("--placement", choices=PLACEMENTS, default="append")
    batch = sub.add_parser("issue-batch", help="Issue 1–100 PDFs locally")
    batch.add_argument("sources", type=Path, nargs="+")
    batch.add_argument("--output-dir", required=True, type=Path)
    batch.add_argument("--type", default="Academic certificate")
    batch.add_argument("--placement", choices=PLACEMENTS, default="append")
    batch.add_argument("--token-file", type=Path, default=home_path()/"admin.token")
    batch.add_argument("--public-key", type=Path, default=home_path()/"public.pem")
    preview = sub.add_parser("preview", help="Render a local PDF page to a new PNG")
    preview.add_argument("file", type=Path)
    preview.add_argument("output", type=Path)
    preview.add_argument("--page", type=int, default=1)
    verify = sub.add_parser("verify")
    verify.add_argument("file", type=Path)
    verify.add_argument("--id", help="Reference from QR page, if PDF text was modified")
    verify.add_argument("--public-key", type=Path, default=home_path()/"public.pem")
    revoke = sub.add_parser("revoke")
    revoke.add_argument("id")
    revoke.add_argument("--token-file", type=Path, default=home_path()/"admin.token")
    for parser in (issue, batch, verify, revoke, manage, scan, report):
        parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    for parser in (issue, batch, revoke, manage, report):
        parser.add_argument("--username", help="Sign in interactively and revoke the session on exit")
    manage.add_argument("--token-file", type=Path)
    a = p.parse_args(argv)
    try:
        if a.command == "init":
            initialize(home_path())
            print(f"Initialized {home_path()}. Keep private.pem and admin.token secret.")
        elif a.command == "bootstrap":
            from .identity import bootstrap
            password = getpass("Superadmin password: ")
            if password != getpass("Repeat password: "):
                raise ValueError("Passwords do not match")
            bootstrap(home_path(), os.environ.get("DOCVERIFY_ISSUER", "Demo Institution"), a.username, password)
            print("Managed accounts enabled.")
        elif a.command == "recover-superadmin":
            import warnings
            from getpass import GetPassWarning
            from .identity import recover_superadmin

            with warnings.catch_warnings():
                warnings.simplefilter("error", GetPassWarning)
                try:
                    password = getpass("New superadmin password: ")
                    confirmation = getpass("Repeat password: ")
                except GetPassWarning as exc:
                    raise ValueError("Recovery requires a terminal with hidden password input") from exc
            if password != confirmation:
                raise ValueError("Passwords do not match")
            recover_superadmin(home_path(), a.username, password)
            print("Superadmin password reset. Previous sessions for this account were revoked.")
        elif a.command == "manage":
            if a.route not in {"/api/institutions", "/api/auth/password"} and not a.route.startswith("/api/institutions/"):
                raise ValueError("Select an institution or password management route")
            body = None
            if a.name:
                body = {"name": a.name}
            elif a.user:
                body = {"username": a.user, "role": a.role, "password": getpass("Initial password: ")}
            elif a.status:
                institution_route = a.route.count("/") == 3
                if institution_route != (a.status in {"active", "suspended"}):
                    raise ValueError("Use active/suspended for institutions and enabled/disabled for accounts")
                body = {"status": a.status} if institution_route else {"enabled": a.status == "enabled"}
            elif a.route == "/api/auth/password":
                body = {"current": getpass("Current password: "), "replacement": getpass("New password: ")}
            print(json.dumps(with_session(a, lambda token: request(a.base_url, a.method, a.route, body, token)), indent=2))
        elif a.command == "scan":
            from .scanner import scan_reference
            reference = scan_reference(a.base_url, image=a.image, camera=a.camera)
            print(json.dumps(request(a.base_url, "GET", f"/api/documents/{reference}"), indent=2))
        elif a.command == "report":
            from .reports import export_counts
            rows = with_session(a, lambda token: request(a.base_url, "GET", f"/api/reports/{a.kind}", token=token))
            export_counts(a.output, a.kind, rows)
        elif a.command == "backup":
            from .maintenance import backup
            backup(home_path(), a.destination)
        elif a.command == "maintain":
            from .maintenance import maintain
            print(json.dumps(maintain(home_path()), indent=2))
        elif a.command == "serve":
            import uvicorn
            from .api import create_app
            if bool(a.tls_cert) != bool(a.tls_key):
                raise ValueError("Supply both the TLS certificate and private key")
            if a.trusted_proxy:
                from ipaddress import ip_address
                ip_address(a.trusted_proxy)
            app = create_app()
            if a.host not in {"127.0.0.1", "::1", "localhost"}:
                from .identity import managed
                from .storage import db
                with db(home_path()) as conn:
                    if not managed(conn):
                        raise ValueError("Enable managed accounts before binding a non-loopback interface")
                if not a.tls_cert:
                    raise ValueError("Use TLS on a non-loopback interface or bind a local HTTPS proxy")
            uvicorn.run(app, host=a.host, port=a.port, access_log=False,
                        proxy_headers=bool(a.trusted_proxy), forwarded_allow_ips=a.trusted_proxy,
                        ssl_certfile=a.tls_cert, ssl_keyfile=a.tls_key)
        elif a.command == "issue":
            from .client import issue_file
            r = with_session(a, lambda token: issue_file(a.source, a.output, a.base_url, a.public_key, token, a.type, a.placement))
            print(json.dumps({"result":"issued","document_id":r["document_id"],"output":str(a.output)},indent=2))
        elif a.command == "issue-batch":
            from .client import issue_batch
            rows = with_session(a, lambda token: issue_batch(a.sources, a.output_dir, a.base_url, a.public_key, token, a.type, a.placement))
            print(json.dumps(rows, indent=2))
            return 0 if all(row["result"] == "issued" for row in rows) else 2
        elif a.command == "preview":
            if a.output.suffix.lower() != ".png":
                raise ValueError("Preview output must have a .png extension")
            png = preview_pdf(a.file, a.page)
            with a.output.open("xb") as out:
                out.write(png)
        elif a.command == "verify":
            r = check_file(a.file,a.base_url,a.public_key,a.id)
            print(json.dumps(r,indent=2))
            return 0 if r["result"] == "authentic" else 2
        elif a.command == "revoke":
            from .core import ID_RE
            if not ID_RE.fullmatch(a.id):
                raise ValueError("Invalid document ID")
            print(json.dumps(with_session(a, lambda token: request(a.base_url, "POST", f"/api/documents/{a.id}/revoke", token=token)),indent=2))
        return 0
    except (OSError, ValueError, RuntimeError, httpx.HTTPError) as exc:
        print(f"Error: {exc}",file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
