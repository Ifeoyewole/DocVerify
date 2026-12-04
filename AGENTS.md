# DocVerify — agent instructions

Academic title: Development of a Privacy-Preserving Digital Document Verification System Using QR-Based Authentication and Cryptographic Hashing.

## Constraints
- Python throughout for application logic and interfaces (Tkinter/ttk, FastAPI; Python-generated minimal web pages are acceptable). Do not replace the project with a JavaScript frontend, AI, or blockchain. No paid service is required.
- Never send PDF bytes, extracted text, personal identifiers or document contents to the verification server. Hash the exact final PDF locally after QR embedding. The public QR page checks registration/status only, not the integrity of a printed or digital document.
- Preserve trusted-key verification, Ed25519 signatures and SHA-256, random document IDs, revocation, and existing CLI/desktop workflows. Never trust a public key merely because a QR URL supplies it.
- Do not commit runtime instance directories, private keys, tokens, credentials, real documents, databases or personal data. Use synthetic fixtures. Avoid destructive migrations and preserve existing instance data and keys.
- Read README.md and CODEX_HANDOFF.md before modifying code. Inspect existing implementation and run baseline tests. Add regression/security tests for every change. Report real results, known limitations and blockers, and distinguish tests not run from tests passed.
- Keep commits focused and update documentation; use a feature branch and PR for further development when a remote is configured. Do not invent deployment credentials or claim a remote push/deployment without verifying it.
