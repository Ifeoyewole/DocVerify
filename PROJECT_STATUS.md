# DocVerify — Project Status, Checkpoints & Remaining Work

**Last updated:** 13 December 2026<br>
**Repository:** [Ifeoyewole/DocVerify](https://github.com/Ifeoyewole/DocVerify)<br>
**Project title:** Development of a Privacy-Preserving Digital Document Verification System Using QR-Based Authentication and Cryptographic Hashing<br>
**Primary language:** Python<br>
**Current product direction:** Responsive web application with a single Python startup entry point

> This document is the project handover and source of truth for the agreed scope, completed checkpoints, current architecture direction, known limitations, and remaining work. It distinguishes code already present on the default branch from work proposed or awaiting merge. Do not treat an open pull request as merged functionality.

---

## 1. Project overview

DocVerify is an academic document authenticity system. An authorised institution issues a PDF containing a QR verification reference. The final PDF is hashed locally using SHA-256. The registry stores the document reference, digest, issuer/institution information and status, and signs the registration record using Ed25519.

A verifier can scan the QR code to look up the registration and revocation status. To verify the integrity of the actual digital PDF, the verifier must also select the PDF in the application so its bytes can be hashed and compared with the registered digest. A QR code by itself does **not** prove that the surrounding PDF has not been altered.

### Problem being addressed

Paper and digital documents can be copied, modified, or presented after revocation. Manual verification can be slow and difficult to scale. DocVerify provides a way for an authorised issuer to register a document's cryptographic fingerprint and for a recipient or verifier to check its registration status and digital-file integrity.

### Aim

To design and implement a privacy-preserving digital document verification system that uses QR-based references, cryptographic hashing and digital signatures to support document authenticity and integrity checks.

### Objectives

1. Generate unique references for issued documents.
2. embed a QR verification reference into an issued PDF.
3. Calculate a SHA-256 digest of the final saved PDF.
4. Register and digitally sign document metadata without sending the PDF itself to the registry.
5. Verify the signed registry record and compare a selected PDF's digest with the registered digest.
6. Support institutional accounts, roles, document revocation and audit records.
7. Provide a responsive web interface while retaining local document processing.
8. Evaluate correctness, privacy, security and performance with reproducible tests.

### Scope boundaries

- PDF is the first supported document format.
- The system is not an OCR, AI document classifier, blockchain or identity-recognition product.
- A hash is not encryption and does not conceal information if the original file is disclosed.
- A QR lookup confirms registry information/status only. Full digital-file integrity verification requires the PDF bytes.
- Scanning a printed or photographed document cannot reproduce the original PDF byte-for-byte and is not equivalent to digital-file hash verification.
- The registry should store only the minimum metadata required. Avoid student names, grades, addresses or PDF contents unless a justified requirement is approved.
- No original document should be uploaded to the registry during issuance or full-file verification; the client computes the hash locally and sends the digest and reference.

---

## 2. How the system works

### A. Document issuance

1. An authorised issuer signs in and selects a PDF from their computer.
2. The local Python document engine validates that the PDF can be processed.
3. The engine generates a cryptographically random document reference.
4. A QR code is generated containing the configured public verification URL and reference.
5. The QR code is embedded into the PDF (the original implementation appends a verification page; later work adds configurable placement).
6. The engine saves the final PDF to a new output path and computes SHA-256 over the exact final bytes.
7. The client sends only the document reference, digest and generic document type to the FastAPI registry over the configured connection.
8. The registry creates a record, signs its canonical payload with the institution's Ed25519 private key and stores the record.
9. The client checks the registry response and signature. If registration cannot be confirmed, the output must be clearly marked as unconfirmed and must not be represented as successfully registered.
10. The issuer distributes the authenticated PDF.

### B. QR status lookup

1. A recipient scans the QR code or enters the document reference.
2. The browser opens the public verification route.
3. The registry returns limited public metadata and the document status.
4. The page communicates whether the reference is registered, active, revoked or unknown.
5. The page must clearly explain that QR lookup alone does not validate the PDF's complete contents.

### C. Full digital PDF verification

1. The verifier selects the PDF locally in the web application.
2. The browser/local processing component computes SHA-256 over the exact file bytes.
3. The client sends the reference and digest, not the PDF itself.
4. The registry returns the signed registration record.
5. The client verifies the Ed25519 signature against a previously trusted institution public key.
6. The client compares the locally computed digest with the signed registered digest.
7. The result is reported as authentic only if the record signature is trusted, the digest matches, and the record is active. A mismatch, revoked record, unknown reference, untrusted key or network error must never be shown as authentic.

### D. Revocation

An authorised institution administrator can revoke a document. Revocation changes the registry status and is audited. Revocation does not erase the historical signed registration or make an altered PDF authentic.

---

## 3. Technology stack

| Area | Technology | Purpose |
|---|---|---|
| Main language | Python 3.10+ | Backend, document engine, cryptographic and business logic |
| Web backend | FastAPI | HTTP API and application server |
| ASGI server | Uvicorn | Runs the FastAPI application |
| Web interface | HTML, CSS, JavaScript | Responsive browser UI served by the Python app |
| PDF handling | PyMuPDF | Read, inspect and modify PDF files; previews |
| Hashing | Python hashlib / SHA-256 | File integrity fingerprint |
| Digital signatures | cryptography / Ed25519 | Sign and verify registry records |
| QR generation | qrcode | Generate QR verification references |
| QR scanning | OpenCV (optional) | Image/webcam QR scanning where supported |
| Database | SQLite | Local registry, accounts, institutions and audit data |
| Database access | Python sqlite3 / existing repository layer | Database operations and migrations |
| Password security | Argon2id | Password hashing |
| HTTP client | httpx / requests as used in code | Client-to-registry requests |
| PDF reports | ReportLab | Generate downloadable reports |
| Testing | pytest and FastAPI TestClient | Unit, API, integration and regression tests |
| Packaging/startup | Python entry point `run.py` | One command starts the web application |

Do not add a JavaScript build tool or a separate frontend server unless a concrete need is established. The agreed approach is to serve the frontend from the Python application.

---

## 4. Architecture direction and single-file startup

### Agreed direction

The product is moving from a Tkinter desktop-first interface to a responsive browser-based application. The web app should be the primary user experience. The old desktop interface may be retained temporarily for compatibility, but it is no longer the primary UI target.

The desired developer/user startup experience is:

```bash
python run.py
```

The single entry-point script should initialise or migrate the application safely, start the FastAPI/Uvicorn server, serve the frontend, and open the local browser when appropriate.

**Important:** "One file to execute" means one startup command/entry point, not a literal single-file source-code architecture. Keep modules separated for maintainability. Python dependencies still need to be installed once. The application must never silently overwrite an existing database, signing key or user data during startup.

### Approved local-Python processing model

The project owner approved a same-computer Python processing model for the browser workspace. The browser may send PDF bytes over loopback to the Python process bound to `127.0.0.1` for preview, QR embedding, final-file hashing and verification. The local process stages inputs and outputs temporarily and removes them after processing. The original PDF is never sent to the registry or a remote host; the registry receives only the reference, digest and required generic metadata.

This approval does not permit exposing the workspace file routes through a proxy or using them as a hosted file-processing service. A future remote workflow must keep PDF bytes in the browser, compute the final digest locally, and send only the reference and digest to the registry, or receive separate explicit approval.

### Local versus hosted use

- Local mode: Python server and browser run on the same computer; the browser sends document bytes only to that loopback Python process, which removes temporary files after processing.
- Hosted mode: registry and web app run on a remote host; a future hosted workflow must hash the PDF in the browser and send only the digest and required metadata.
- Hosted deployment requires HTTPS, secure secret/key management, backups, rate limiting, origin/CSRF protections as applicable, and operational monitoring.
- Do not expose a local development server to the public internet as a production deployment.

---

## 5. Checkpoints completed on the project

The following items have been implemented in the project's development history and documented in the repository. Confirm the current default-branch state and CI before claiming any branch-specific feature is released.

### Checkpoint 1 — Core document engine

- FastAPI registry endpoints.
- SHA-256 hashing of final PDF bytes.
- Random document references.
- Ed25519 signing and signature verification.
- SQLite document registry.
- QR generation and embedding in PDF.
- Public QR/reference lookup.
- Full-file verification by digest comparison.
- Document revocation.
- CLI for setup, service, issuance, verification and revocation.
- Security-conscious handling of signing keys and instance files.

### Checkpoint 2 — Accounts and institution management

- Individual account authentication.
- Argon2id password hashing.
- Superadmin, institution administrator and issuer roles.
- Institution registration, approval and suspension workflows.
- Institution-scoped access checks.
- Per-institution signing keys and key identifiers.
- Session expiry/revocation and sign-out.
- Password change/session invalidation.
- Audit events for administrative activity.
- Legacy record migration path documented in the README.

### Checkpoint 3 — Advanced document workflows

- PDF preview and page navigation.
- Configurable QR placement and safe placement checks.
- Batch issuance with per-document outcomes.
- Limits for PDF size and page count.
- Handling for malformed, encrypted/password-protected and unsupported PDFs.
- Output overwrite protection and cleanup on failures.
- QR image/camera scanning support in the Python client where the optional scanner dependency and camera are available.
- CSV/PDF report exports.

### Checkpoint 4 — Security and operations

- Request size and content-type validation.
- Rejection of unexpected request fields.
- Safer malformed credential handling.
- Audit-chain integrity checks in relevant reporting/startup/backup flows.
- QR verification response cache controls.
- Backup/restore and trusted-key operational guidance.
- Security and privacy regression tests.

### Checkpoint 5 — Web application transition

The web-first direction and a single Python launcher were agreed. PR #6 adds the browser workspace and `run.py`. As checked on 13 December 2026, PR #6 is open and unmerged. Feature head `3240dec4` passed Actions run #30. The QR scan regression-test fix at PR head `a08b7dda` passed Actions run #38 on Ubuntu and Windows with Python 3.10 and 3.12; the Chromium browser smoke ran on Ubuntu/Python 3.12 and the Tkinter smoke ran on Windows/Python 3.12. Do not treat the feature as released on `main` until the PR is merged.

The local implementation checkpoint is `d3cdfe4`, including the QR scan raster test fix; its equivalent remote PR head passed Actions run #38. Its three web checkpoints, including the QR-image integration regression and smoke startup adjustment, have been published to PR #6. A documentation-only status checkpoint has also been published. The local Windows/Python 3.12.10 suite passed 57 tests and the live Chromium smoke passed. The smoke checks page fit, navigation targets, and scrollable tables across public verification, login, dashboard, institution management, issue, verify, lookup, reports, password, and registry screens at 320, 375, 768, and 1360 pixels. It also exercises phone/tablet expansion, outside-click and page-selection dismissal, and desktop collapse. Captures were visually reviewed locally. The integration suite scans a synthetic QR image through the workspace and confirms that lookup reports `integrity: not_checked`. A user-led, interactive browser review remains open.

---

## 6. Current repository and branch status

- Repository: `Ifeoyewole/DocVerify`
- Default branch: `main`
- Visibility: public
- Python is the primary implementation language.
- Local `main` and `origin/main` point to `80d9c8c`; the active checkout is `feat/unified-web-workspace` at `510adec`. The feature commits are published to PR #6; its documentation-only follow-up is also published. GitHub-generated commit IDs differ from the equivalent local commit IDs, and the local remote-tracking ref is stale.
- PR #6 targets `main`, is open and unmerged, and carries the feature branch. Feature CI run #30 passed; the latest implementation CI run #38 passed on Ubuntu and Windows with Python 3.10 and 3.12.
- The local and PR-head implementation changes match; CI run #38 passed for all four supported OS/Python combinations.
- Browser document bytes go only to the same-computer loopback Python workspace for processing; the registry receives hashes and required metadata. Do not describe this as remote-hosted or browser-local hashing.
- Local test command: `C:\Users\DELL\AppData\Local\Programs\Python\Python312\python.exe -m pytest -q -p no:cacheprovider --basetemp=tests\\.tmp-pytest` (57 passed on 11 December 2026). The default pytest temp/cache locations are blocked in this managed environment, so the temp directory was kept inside the checkout. One upstream Starlette/httpx deprecation warning remains.
- Local browser command: `C:\Users\DELL\AppData\Local\Programs\Python\Python312\python.exe scripts\\smoke_web.py` (passed on 11 December 2026). It exercised the launcher, sign-in, public verification and lookup, dashboard, institution/account management, reports, password, preview, issuance, verification, tamper rejection, revocation, responsive fit, scrollable tables, and collapsible navigation. It generated local `web-preview-*.png` captures; these are ignored by Git.
- The full feature is not released on `main`. A user-led interactive browser review of the screens on phone, tablet, and desktop remains outstanding; automated responsive checks and screenshot review passed.

Useful repository links:
- [Repository](https://github.com/Ifeoyewole/DocVerify)
- [Pull requests](https://github.com/Ifeoyewole/DocVerify/pulls)
- [Actions](https://github.com/Ifeoyewole/DocVerify/actions)
- [Issues](https://github.com/Ifeoyewole/DocVerify/issues)

---

## 7. Remaining work — execution roadmap

### Priority 0 — Reconcile web conversion with main

1. Inspect current `main`, all open PRs and the web-app branch.
2. Check whether PR #6 exists, its actual merge state, changed files, review comments and CI.
3. Reconcile web changes with the latest security and document-engine work; do not overwrite or lose existing functionality.
4. Confirm `run.py` is present, safe and documented.
5. Update the main README so it describes the web app as primary and gives accurate install/start instructions.
6. Ensure the old desktop UI is clearly labelled legacy/optional if it remains.

### Priority 1 — Complete browser workflows

1. Responsive login and role-aware navigation.
2. Superadmin dashboard and institution management.
3. Institution administrator and issuer dashboards.
4. PDF issue screen with preview, type selection, QR placement and output download.
5. Batch PDF issuance with progress and per-file status.
6. Full PDF verification using the approved same-computer Python hashing workflow.
7. QR scan/image upload and public reference lookup.
8. Document registry, filters, status and revocation.
9. Audit/report screens and CSV/PDF export.
10. Accessible forms, validation, loading, empty, success and error states.

### Priority 2 — Verify the cryptographic trust flow

1. Ensure the local Python workspace hashes the exact final PDF bytes.
2. Ensure the QR is embedded before the final digest is calculated.
3. Ensure the registry and any remote server never receive the original PDF; the approved local workspace may process it over loopback.
4. Verify Ed25519 signatures against independently trusted issuer keys.
5. Ensure issuer keys are not trusted merely because the server returned them.
6. Test key rotation and old-record verification.
7. Ensure unknown, revoked, mismatched and untrusted-key outcomes cannot be reported as authentic.
8. Make the difference between QR status lookup and full-file integrity verification explicit in the UI.

### Priority 3 — Security, privacy and reliability

1. Review authentication, session cookies, CSRF protections and origin/CORS rules.
2. Rate-limit login and public verification endpoints.
3. Validate all inputs and enforce request/file limits.
4. Ensure all protected operations enforce role and institution ownership server-side.
5. Review signing-key storage, permissions, backup and rotation.
6. Review audit tamper detection and backup/restore behavior.
7. Avoid logging document contents, passwords, tokens or unnecessary personal data.
8. Test concurrent issuance, database locking, interrupted batch jobs and recovery.
9. Test malformed, oversized, encrypted and image-heavy PDFs.
10. Conduct dependency/security review and document known limitations.

### Priority 4 — End-to-end testing

- New installation and first superadmin bootstrap.
- Sign-in, sign-out, expiry and account suspension.
- Institution approval and tenant isolation.
- Single PDF issuance and download.
- Batch issuance with mixed valid/invalid inputs.
- Authentic PDF verification.
- Altered PDF rejection.
- Copied QR on a modified PDF: QR lookup may succeed, but full-file verification must fail.
- Revoked document result.
- Unknown reference result.
- Untrusted signing key result.
- Network failure and retry behavior.
- No PDF bytes sent to registry during issue/verify.
- Browser testing on current Chrome/Edge and Firefox where available.
- Responsive layout on mobile and desktop.

### Priority 5 — Deployment and handover

1. Provide a reliable local installation guide.
2. Make `python run.py` the documented single startup command.
3. Add a safe first-run bootstrap and clear configuration.
4. Add production HTTPS deployment documentation.
5. Deploy only after a hosting target and budget are approved.
6. Add backup/restore instructions and an operational checklist.
7. Capture actual screenshots of the working web UI.
8. Prepare a demo dataset that contains no real personal information.
9. Update academic documentation using actual implemented features and measured results.
10. Prepare a defence demonstration script and slides if requested.

---

## 8. Acceptance criteria

DocVerify is ready for final demonstration when all of the following are true:

- [x] A fresh clone can install the documented Python dependencies in CI.
- [x] One command, `python run.py`, starts the local web application (live browser smoke).
- [x] The UI is responsive at tested phone, tablet and desktop widths; role-specific authorization is covered by the automated suite.
- [x] An authorised issuer can issue one PDF and a batch of PDFs.
- [x] The QR reference resolves to the correct public verification page.
- [x] The PDF digest is calculated by local Python processing and the original PDF is not sent to the registry.
- [x] The registry record is signed and the client verifies it against a trusted public key.
- [x] The original digital PDF verifies as authentic.
- [x] A modified PDF fails full-file integrity verification.
- [x] A revoked document is clearly reported as revoked.
- [x] Cross-institution access is denied.
- [x] Audit and backup workflows work and their limitations are documented.
- [x] Automated tests passed locally on Windows/Python 3.12.10; PR-head CI passed Ubuntu/Windows with Python 3.10/3.12.
- [ ] A manual browser test is completed on Windows.
- [ ] Documentation, screenshots and demo instructions match the actual main branch.

---

## 9. Development rules for future contributors and Codex

1. Read this file, `README.md`, `AGENTS.md` and relevant architecture/operations documentation before editing.
2. Continue the existing project; do not rebuild it from scratch.
3. Python remains the primary language. HTML/CSS/JavaScript are permitted for the browser UI.
4. The primary product is a web app, not a Tkinter desktop application or an EXE installer.
5. Preserve local PDF hashing and the no-original-PDF-upload privacy requirement.
6. Do not add AI, blockchain, paid APIs, or unrelated features.
7. Do not weaken cryptographic trust, authentication, tenant isolation or audit checks to make tests pass.
8. Never trust a public key supplied by the same untrusted response being verified.
9. Never claim a feature, test, benchmark, CI run, deployment or PR merge without checking the actual result.
10. Do not invent benchmark results, academic references or security guarantees.
11. Add regression tests for every security-sensitive change.
12. Update this document and the README whenever architecture, status, commands or acceptance criteria change.
13. Keep commits focused and provide a concise summary of changed files, tests run, actual results and remaining limitations.

---

## 10. Recommended next Codex instruction

```text
Read PROJECT_STATUS.md, README.md, AGENTS.md and the relevant architecture/operations documentation.

First inspect the current main branch, all open pull requests, and the web-app transition branch/PR #6. Reconcile the actual code and CI state; do not assume the previous conversation's claims are correct.

Continue the existing DocVerify project. The agreed product direction is a responsive web application with a single Python startup command: python run.py. Python remains the backend and document-processing language; HTML/CSS/JavaScript are used for the browser UI.

Preserve all working account, institution, cryptographic, PDF issuance, verification, revocation, reporting and audit features. Use the owner-approved same-computer Python processing model for local preview, issuance and verification. Never send the original PDF to the registry or a remote host. For any future hosted browser workflow, compute the final digest in the browser and send only the reference and digest.

Complete the web conversion, update README.md and PROJECT_STATUS.md, add end-to-end and privacy regression tests, run the actual test suite and report exact results. Do not mark unmerged PR work as complete. Do not introduce an EXE installer, AI, blockchain or paid services.
```

---

## 11. Security and research limitations to disclose

- SHA-256 proves byte-level equality against a registered digest; it does not prove that the issuer's original content was truthful.
- Ed25519 proves that a record was signed by the holder of a trusted private key; key custody and independent public-key trust remain essential.
- A copied QR can still resolve to an authentic registry entry. Only hashing the submitted PDF detects that its bytes differ from the registered PDF.
- If an attacker can alter the registry database and signing keys or restore an old database snapshot, additional external checkpoints or independently protected backups may be required.
- Local loopback processing keeps document contents off the registry and remote network, but it does not protect against malware, a compromised user's device, or other software running under the same operating-system account.
- A public deployment needs HTTPS and production-grade key/secret management.
- Performance numbers must be labelled with their test environment and workload; local synthetic results are not production guarantees.

---

**Project direction:** Finish the web conversion, validate the full privacy-preserving verification flow, then deploy and prepare the academic demonstration. Prioritise a reliable, explainable system over adding more features.
