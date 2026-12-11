# DocVerify

**Academic project** · Development of a Privacy-Preserving Digital Document Verification System Using QR-Based Authentication and Cryptographic Hashing.

DocVerify appends a QR verification page to a PDF locally. It then hashes the exact saved PDF with SHA-256 and sends the random document reference, digest, and generic document type to a FastAPI registry. The registry signs records with Ed25519. The Tkinter or command-line client verifies the full PDF by comparing its locally computed digest and verifying the returned signature with an independently trusted public key.

## Recommended: browser workspace

Install Python 3.10+ and dependencies once:

```bash
python -m pip install -e ".[test,scanner]"
```

Then start the complete application with **one command**:

```bash
python run.py
```

The launcher creates a new instance when needed, prompts for a platform administrator on first use, starts the registry and browser workspace on `http://127.0.0.1:8000`, and opens the browser. Use `--no-browser`, `--port 8080`, `--home PATH`, or `--issuer NAME` as needed. Keep the terminal open and use Ctrl+C to stop. No EXE, Node build, separate frontend server or external service is required. Sign in as the platform administrator, approve an institution or use the existing legacy institution, and create an institution administrator to issue documents. Public verification requires no login.

The workspace is **loopback-only**: the browser passes file bytes to a Python process on the same computer, where they are staged temporarily and removed when processing ends. The JSON registry receives only digests and metadata. This is not a public hosted file-processing application. The separate registry can be deployed with HTTPS as described in operations.md; never expose the local workspace routes through a proxy. A loopback QR URL is not accessible from another device. For a future remote workflow, independently provision trusted issuer keys and use a local client with the public registry URL, or implement browser-local processing. Existing Tkinter and CLI clients remain available but are not required to start the browser version.

The local browser trusts the protected same-machine instance keys, not keys from an arbitrary HTTP response. Login tokens are kept in browser memory only; reload requires sign-in again. An unconfirmed registration produces no authenticated download and must be reconciled by reference before retrying. A local operating-system compromise or an operator with access to the instance remains outside the privacy boundary.

## Legacy desktop and CLI workflows (optional)

The Tkinter desktop application remains available for compatibility; the browser workspace is the primary user interface.

Python 3.10 or newer is required. In a virtual environment:

```bash
python -m pip install -e ".[test,scanner]"
python -m pytest -q
python -m docverify.cli init
python -m docverify.cli bootstrap platform-admin
python -m docverify.cli serve
```

Initialize only for a new instance. Bootstrap prompts for a password twice, creates the first superadmin, and disables the global bearer token immediately. Start the Tkinter desktop client with `python -m docverify.gui`. Tk support and a graphical session are needed on Linux. The default endpoint is `http://127.0.0.1:8000`, and its OpenAPI reference is at `/docs`. The scanner extra is optional for application use.

## Account and institution workflows

In the legacy desktop app, enter the server URL, trusted key file or directory, username, and password. Use **Public verifier** for lookup and full-file verification without an account.

- The **superadmin** registers pending institutions, approves or suspends them, assigns institution administrators, and runs reports. Platform administration cannot issue, list, or revoke institution records.
- An **institution administrator** can manage issuer accounts, issue and revoke records, and view reports in their institution.
- An **issuer** can issue and list records in their institution. Public lookup and full-file verification remain available without a session.
- Account suspension and institution suspension invalidate affected sessions. Previously registered documents remain publicly verifiable and keep their explicit document status. Sign-out revokes the current account session. Changing a password invalidates all sessions for that account.

Equivalent CLI operations prompt for credentials. Replace the placeholder IDs with the values returned by DocVerify.

```bash
docverify manage POST /api/institutions --username platform-admin --name "Example College"
docverify manage PATCH /api/institutions/INSTITUTION_ID --username platform-admin --status active
docverify manage POST /api/institutions/INSTITUTION_ID/accounts --username platform-admin --user college-admin --role institution_admin
docverify manage GET /api/institutions/INSTITUTION_ID/keys --username college-admin
python scripts/create_sample.py sample.pdf
docverify issue sample.pdf verified.pdf --username college-admin --public-key trusted-keys
docverify verify verified.pdf --public-key trusted-keys
docverify revoke DOCUMENT_ID --username college-admin
docverify report registry registry.csv --username college-admin
docverify report audit activity.pdf --username college-admin
docverify scan --image qr.png
docverify scan --camera 0
```

The client binds scanned URLs to its configured origin and DocVerify route. A scanned QR only checks registration and revocation status. Verify the original digital PDF to check its bytes. For a remote service, use `--base-url https://your-hostname` for all operations, including issuance, so the QR embeds a reachable URL. CLI verification exits with 0 for authentic, 2 for a mismatch or revoked record, and 1 for an execution error.

## Upgrade from Phase 2

1. Stop the server and copy the entire existing instance directory to a restricted backup location. Keep the original `private.pem`, `public.pem`, and database together.
2. Install the current package and use the original `DOCVERIFY_HOME`. Run `docverify bootstrap platform-admin` once. The transactional SQLite migration appends tenant and key fields. Existing signed payloads remain intact and map to the legacy institution `00000000000000000000000000000000`. Set `DOCVERIFY_ISSUER` to the original configured issuer before the first migration.
3. Assign an institution administrator to the legacy institution to continue managing legacy records. Its existing signing key and pinned `public.pem` continue to work. Approving a new institution creates a distinct key.
4. If the upgrade fails, stop the server and use the untouched backup with the matching application version. Restoring an older snapshot loses changes made after the snapshot, including revocations. Review the audit checkpoint and reconcile issuance and revocation before reopening.

The pre-bootstrap token-only CLI and desktop workflows remain available on a loopback development instance. Managed instances use individual accounts. For backup, restore, trust provisioning, and HTTPS configuration, see [operations.md](docs/operations.md). See [academic-report.md](docs/academic-report.md) for the methodology, sources, diagrams, and measured results.

## Trusted keys and document privacy

Retrieve an institution’s public PEMs through an authenticated administrative channel. Independently verify each key fingerprint with the issuer before installing it. Save approved keys as `KEY_ID.pem` inside a local trusted directory. Add the previously trusted legacy key as `public.pem` when needed. The client also accepts a single trusted PEM for a single signing key. A QR URL, response-supplied key material, or matching document hash cannot establish issuer trust.

An unlocked, nonempty PDF is required. The client appends a new page, which may invalidate existing external document signatures. Any byte change, including resaving or printing and scanning, invalidates the original byte-level check. If issuance leaves an output file but reports uncertain registration, verify its registered reference before distributing it.

The API accepts a digest and reference for full verification. It stores registry metadata, signatures, operational account identifiers, password hashes, and audit events. Keep document types generic and leave document-holder names and identifiers out of the registry. Reports contain UTC date, count, and a status or event category. DocVerify does not collect public scan or verification analytics. The QR page leaves the digest and signature out of the public lookup and explicitly describes its verification limit.

## Validation

Run `python -m pytest -q` with the scanner extra to include the QR image tests. The web integration suite scans a synthetic QR image through the loopback workspace and confirms the response remains status-only. Run `python scripts/smoke_gui.py` in a graphical session or use `xvfb-run -a python scripts/smoke_gui.py` on Linux. The live smoke creates a disposable instance and exercises both legacy and managed workflows. Run `python scripts/benchmark.py --iterations 50 --pages 25 --workers 8` to reproduce the concurrent synthetic registry experiment. Use `--workers 1` for serial registry requests. The benchmark creates a temporary managed instance and prepares PDFs locally before measuring registry throughput.

To exercise the browser workspace and capture synthetic small-phone, phone, tablet and desktop previews, install Playwright and Chromium once, then run:

```bash
python -m pip install "playwright>=1.49,<2"
python -m playwright install chromium
python scripts/smoke_web.py
```

The browser smoke starts a disposable local instance and uses a synthetic PDF; it does not use real documents or the configured instance. It checks overflow and touch target sizing across public verification, sign-in, dashboard, institution management, issue, verification, lookup, reports, password and registry screens. It exercises the expanding tablet/phone sidebar, outside-click and page-selection dismissal, and collapsing desktop sidebar. It saves each screen at those sizes as `web-preview-*.png`, plus expanded phone/tablet and collapsed desktop navigation captures and the issuance preview `web-preview.png`, in the repository root.


## Local document processing options

Default issuance appends a verification page without covering the original. For an
unrotated final page with sufficient blank space, use `--placement bottom-right`
(or top-left, top-right, bottom-left). Inline placement rejects intersecting text,
graphics, images, annotations and form fields; a full-page background may therefore
require the default append mode. Inspect the resulting document before distributing it.

```bash
docverify preview sample.pdf preview.png --page 1
docverify issue sample.pdf verified.pdf --placement bottom-right --username college-admin --public-key trusted-keys
docverify issue-batch first.pdf second.pdf --output-dir issued --username college-admin --public-key trusted-keys
```

The output directory must exist. Batches accept up to 100 files, reject duplicate
output names, never overwrite existing files, and return independent per-document
outcomes. Do not distribute a file with a registration_uncertain result; check its
reference before retrying. PDFs are processed locally with a 100 MiB / 1000-page
limit, including the final issued PDF. Preview PNGs are saved only locally, may
contain confidential content, and should be protected or removed when no longer
needed. Password-protected PDFs remain unsupported. The server API and its
privacy boundary are unchanged.


### Desktop document workflow

Sign in once with your institution account or choose Public verifier. The
desktop remembers the service URL and trust-key location only for the current
application session; passwords and tokens are not persisted. Use **Issue
document** to choose a source PDF, save a new authenticated file, select a QR
placement, or preview the original. **Batch issuance** supports multiple file
selection, an output folder and per-file results, including unconfirmed
registration warnings. **Verify PDF** provides a local page preview with
previous/next controls and distinct authentic, revoked, mismatch and error
states. Previews are held in memory only and are not proof of authenticity.
The application shows an activity indicator while an operation runs.
