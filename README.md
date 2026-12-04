# DocVerify — Phase 2

**Academic project:** Development of a Privacy-Preserving Digital Document Verification System Using QR-Based Authentication and Cryptographic Hashing.

A Python-first working prototype. The local client appends a verification page to a PDF, hashes the exact final bytes, and registers only a random reference, hash and minimal metadata. A FastAPI service signs the record with Ed25519 and stores it in SQLite. A phone browser can check registration status; the local Python client checks the full PDF and validates the signed record against a separately trusted public key.

## Desktop application — new in Phase 2

Install and start the server using the commands below. If upgrading from Phase 1, preserve your existing instance folder (or set DOCVERIFY_HOME to its location), reinstall the package, and restart the server. Do not initialize again. In a second terminal with the same virtual environment, run:

```bash
python -m docverify.gui
```

Alternatively use `docverify-gui`. The desktop UI uses Python's standard Tkinter/ttk toolkit (no CustomTkinter dependency). On Windows use the official Python installer with Tcl/Tk enabled; on Linux install the distribution's Python Tk package if needed (e.g. `python3-tk` on Debian/Ubuntu). A graphical desktop session is required.

1. Keep the default local server URL, or enter your trusted HTTPS endpoint. Select the trusted `instance/public.pem`.
2. For administration, click **Load token file**, select `instance/admin.token`, then sign in. For public verification, choose **Public verifier** without a token.
3. **Overview** lists issued, active and revoked counts. **Issue document** selects a PDF, a new destination filename, and a generic type. **Manage documents** lists signed records in pages of 100 and supports confirmed revocation. **Verify PDF** checks the complete file locally; **QR / reference lookup** checks registration only by manually entered reference. Scan QR codes with a phone browser once a reachable HTTPS service is configured.
4. Sign out to clear the in-memory administrator session. The application does not save a token or original PDF to server storage.

The graphical client is single-institution and uses the Phase 1 token; individual user accounts, roles, camera scanning, advanced audit analytics and production deployment remain future phases. The desktop app is intentionally not a web uploader. The dashboard counts registry rows, not verification activity. The QR lookup uses the configured trusted server and is not a full file or signature validation on the client. Signed record pagination checks signatures for each returned page; aggregate counts are not cryptographically signed.

## 1. Installation (Python 3.10+)

Extract this ZIP and open the project folder in VS Code. In its terminal:

```bash
python -m venv .venv
```

Windows PowerShell: `.\.venv\Scripts\Activate.ps1`

Linux/macOS: `source .venv/bin/activate`

```bash
python -m pip install -e ".[test]"
python -m pytest -q
python -m docverify.cli init
python -m docverify.cli serve
```

The server listens on `http://127.0.0.1:8000`. Visit `/docs` for the generated API reference. Leave it running. Open a second terminal in the same directory, activate the virtual environment again, and run:

```bash
python scripts/create_sample.py sample.pdf
python -m docverify.cli issue sample.pdf verified.pdf --type "Academic certificate"
python -m docverify.cli verify verified.pdf
```

The issue command prints a random document ID. Open the resulting PDF and visit its printed QR URL in a browser on the same computer. The page explicitly says file integrity has not been checked. To revoke the sample, use its actual ID:

```bash
python -m docverify.cli revoke YOUR_DOCUMENT_ID
python -m docverify.cli verify verified.pdf
```

The verifier returns exit code 0 for authentic, 2 for mismatch or revoked, and 1 for execution/verification errors. An unknown ID produces an HTTP 404 error rather than an authenticity claim. If PDF reference text has been removed, supply the actual QR ID with `verify --id YOUR_DOCUMENT_ID`.

For a phone on a different device, the default loopback QR address will not work. A shared deployment must use a real HTTPS hostname, and issuance must use `--base-url https://your-hostname`. Remote client operations must use that same URL. Do not expose this development server directly to the internet.

## 2. Configuration and security boundaries

- `DOCVERIFY_HOME`: instance directory (default `./instance`). Use the same setting for commands and server; initialize only once.
- `DOCVERIFY_ISSUER`: institution name configured before server startup (default Demo Institution). The prototype has a single trusted issuing authority.
- `instance/private.pem`: server signing key; never distribute or commit. Stored unencrypted on disk with restrictive file permissions where supported. Production requires a hardened key store, access controls and rotation.
- `instance/public.pem`: public verification key. Distribute through a trusted channel; remote clients use `--public-key PATH`. Do not trust a key obtained solely from a potentially fraudulent QR URL.
- `instance/admin.token`: secret bearer credential used for issue and revoke. Keep confidential. Remote authorized issuers use `--token-file PATH`. This is a development credential, not a replacement for accounts/RBAC/MFA.
- `instance/records.sqlite3`: stores document IDs, SHA-256 hashes, issuer, generic document type, timestamps, status, signatures and issuance/revocation events. Do not supply personal names in document type. No PDF uploads or server-side document file storage.
- The public QR lookup does not expose the registered digest or claim file authenticity. Full verification sends only ID and locally calculated digest; matching responses include signed record metadata. Hashes are not encryption or anonymity, and anyone with the document/ID may attempt verification. Network access logs can contain IDs/IPs; production needs a retention policy.
- Signed records detect ordinary unauthorized database edits but do not detect rollback to an older valid signed record, record deletion or signing-key compromise. Live status relies on the trusted server; revocation is not an offline proof. A production system needs protected audit logs, key rotation, rate limits, backups, TLS, and proper identity governance.
- The generated QR is on an appended verification page, not stamped on top of existing content. Only unlocked, nonempty PDFs are supported; modifying an already digitally signed PDF may invalidate prior signatures. Existing external signatures are not validated. Photographs, printouts, resaved files and metadata changes do not preserve the original byte hash.
- If issuance fails after the output was created, do not distribute that PDF until registration is confirmed. The command preserves the output to allow recovery from uncertain network outcomes.

## 3. Project structure

```
docverify/
  core.py       # Random identifiers, SHA-256, Ed25519 and canonical records
  storage.py    # Local initialization, SQLite schema, transactions
  pdf.py        # QR generation, appended PDF page, reference extraction
  api.py        # FastAPI issuance, lookup, verification and revocation
  cli.py        # Local document processing and API client
  client.py     # Shared issuance and desktop operations
  gui.py        # Python Tkinter desktop interface
scripts/
  create_sample.py
 tests/
  test_docverify.py
  test_desktop_client.py
```

## 4. Next phases

1. Python desktop GUI for issuance, local verification and management — completed. A separate browser dashboard may be added later.
2. Individual accounts, roles, institution onboarding and per-issuer keys, credential lifecycle, improved logs and access limits.
3. QR camera/image scanner, responsive public lookup, document management dashboard and reports.
4. Deployment, threat-model-based testing, performance experiments, methodology and academic documentation.

The prototype uses a Python-generated minimal HTML status page and FastAPI's built-in docs; no separately authored JavaScript application is required. All cryptographic, document, database and client logic is Python. This is a local academic prototype, not a production security certification.

## Phase 2 validation

Run `python -m pytest -q` (18 tests). For the live desktop smoke test, run `python scripts/smoke_gui.py` after installation in a graphical session, or `xvfb-run -a python scripts/smoke_gui.py` on Linux. The script uses a temporary database and a disposable loopback backend and does not modify existing records.
