# Codex development handoff

## Current baseline
DocVerify 0.2.0, phases 1 and 2 implemented. Source is included in this directory. The intended GitHub owner/repository is `Ifeoyewole/DocVerify` (private recommended; repository creation and push were not confirmed at export). The previous Git bundle contains baseline commit `a08acfec1fd85a0aade6415109e2dc5d62e06c2d`; this ZIP adds handoff instructions, not additional application features.

Existing features: local PDF QR-page append, SHA-256, random IDs, Ed25519 signed registry records, SQLite storage, FastAPI API, Tkinter desktop dashboard, token login, issuance, full local PDF verification, public lookup, listing and revocation. Previous baseline reported 18 passing automated tests and a Linux GUI smoke test. Windows and remote deployment have not been validated. Review README for exact security boundaries.

## Setup and verification
Python 3.10+; from this directory: `python -m venv .venv`, activate, then `python -m pip install -e ".[test]"`, `python -m pytest -q`. For Linux GUI smoke tests install Tk and Xvfb if needed; run `xvfb-run -a python scripts/smoke_gui.py`. For manual use run `python -m docverify.cli init` once for a fresh instance, `python -m docverify.cli serve` and in another terminal `python -m docverify.gui`. Do not reinitialize existing instances.

## Next task: Phase 3 — identity and institution management
1. Inspect the current schema, API, CLI and GUI; design backward-compatible SQLite migrations and a documented upgrade/recovery path. Preserve old signed records and verification keys.
2. Introduce individual user accounts, Argon2id password hashing, institution registration and approval, suspension, and role-based permissions (superadmin, institution admin, public verifier; issuer role if needed). Avoid default passwords; provide secure bootstrap. Enforce ownership/tenant scoping server-side on every protected operation.
3. Introduce expiring and revocable sessions with logout; use secure random credentials and store only appropriate digests. Keep secrets out of logs. Define migration/deprecation of the current global admin token; do not leave it as a production bypass.
4. Add per-institution Ed25519 signing keys with key identifiers and trusted key distribution. Preserve compatibility with existing records and explicitly document trust, key storage and rotation boundaries. Public verification must not trust unverified issuer keys.
5. Update desktop login, role-specific dashboards, account and institution management, and CLI workflows without breaking local privacy. Ensure cross-tenant access and revoked/suspended user operations are denied.
6. Add audit events for relevant admin actions with privacy-safe fields. Test unauthorized access, tenant isolation, session expiration/revocation, suspended users, signature tampering, migration, and existing PDF/QR flows. Run tests and GUI smoke checks where possible. Report actual results and untested environments.

## Remaining roadmap
Phase 4: camera/image QR scanning (optional OpenCV), advanced verification, public lookup UX and reports. Phase 5: security and privacy hardening (threat model, rate limiting, protected key storage/rotation, audit integrity, retention, backup and TLS). Phase 6: privacy-safe analytics, audit dashboard, CSV/PDF export. Phase 7: integration, Windows validation, performance and HTTPS deployment (only after authorization/configuration). Phase 8: academic documentation (Chapters 1–5, literature review with verified sources, UML/database diagrams, methodology, actual evaluation results, defense). Do not invent experimental results or literature citations.

## First Codex task prompt
Read AGENTS.md, CODEX_HANDOFF.md and README.md. Continue the existing DocVerify implementation from Phase 3, not from scratch. Run the baseline tests first, implement the Phase 3 identity and institution management milestone end-to-end, add tests, and update the README. Make focused commits and open a PR if a remote is configured. Report exact tests and unresolved blockers. Do not deploy or expose credentials. Keep all application logic Python-based and preserve local-only PDF processing.

## Implementation progress

The sections above describe the Phase 2 source export and its initial roadmap. The current implementation is documented in [README.md](README.md).

| Phase | Delivered | Remaining validation or operation |
| --- | --- | --- |
| 3 | Transactional migration, scoped accounts and institutions, Argon2id, revocable sessions, per-institution Ed25519 keys, desktop and CLI administration | Offline, audited superadmin recovery implemented. MFA remains open. |
| 4 | Local QR image and camera capture support, origin-bound scanner, responsive registration status page, verification and reporting workflows | Physical camera and scan-quality testing |
| 5 | Login throttling, secret-file restrictions, managed key rotation, HMAC audit chain, offline backup and restore, TLS server and proxy options | Hardware-backed signing, external checkpoint hosting, deployment-specific retention configuration |
| 6 | Tenant-scoped aggregate registry and administrative audit views, CSV/PDF exports | Empirical usability evaluation |
| 7 | Python-version/OS CI matrix with a Windows Tkinter smoke step, Linux desktop smoke, loopback HTTPS, synthetic concurrent registry benchmarks | Public hosting, interactive Windows usability, realistic network and file workloads |
| 8 | Draft Chapters 1–5, primary standards sources, UML sequence and entity relationships, methodology, measured results, defense outline | Academic formatting, supervisor review, defense presentation |

### Verification

- Python 3.12.14 on Linux. The Phase 2 baseline passed **18 tests** before edits.
- The current suite passed **34 tests** on Linux with Python 3.10.22 and 3.12.14 with the QR scanner extra installed. The FastAPI test client emits an upstream deprecation warning about its HTTP client.
- The live Xvfb smoke passed legacy issuance, local PDF verification, revocation, public verification, managed administration, account creation, reports, and logout revocation.
- A disposable loopback Uvicorn HTTPS server returned HTTP 200 with certificate verification enabled. No external deployment was performed.
- Fifty serial synthetic iterations are documented in the [academic report](docs/academic-report.md). Hardware camera and Windows UI behavior were not exercised.
- This checkout was imported from the supplied ZIP, which lacked the earlier Git history and bundle. Its local baseline commit preserves the export as received.

### Follow-up

The new ZIP is the Phase 2 export. Development continued from the newer GitHub main branch. Added an offline superadmin recovery command with hidden password input, audit-chain verification, session revocation, and regression tests. GitHub Actions previously passed on Ubuntu and Windows with Python 3.10 and 3.12. Physical camera testing, hardware-backed key storage, external audit checkpoints, user studies, and authorized public HTTPS deployment remain open.

### Phase 7 validation

The benchmark covers 1- and 25-page synthetic PDFs, a managed issuer account, and 1 or 8 concurrent registry workers. It separates local PDF creation and hashing from registry throughput. Reproduction commands and measured latencies are in the [academic report](docs/academic-report.md). The local Linux suite passed 39 tests and the live Xvfb smoke passed. The CI workflow also runs the live Tkinter smoke on Windows with Python 3.12. Public deployment requires the owner’s target and authorization.
