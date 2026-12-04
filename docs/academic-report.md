# Privacy-preserving digital document verification

**Project report and defense material**

## Chapter 1 · Introduction

Institutions issuing PDF certificates need a way to check whether a presented file matches the file they registered and whether they subsequently revoked it. Sending a complete PDF to a verification service discloses its contents and creates an additional place to store or accidentally expose them. DocVerify uses local PDF processing and a registry of signed digests to reduce that disclosure.

The research objectives are to design a registry that accepts minimal document metadata, implement an issuer and verification workflow in Python, preserve institution ownership of administrative operations, and evaluate verification correctness and basic performance with synthetic records. The scope covers exact digital PDF bytes and live registry status. Physical document authentication, automated user identity proofing, and real-world adoption were outside the evaluation.

## Chapter 2 · Literature and technical foundations

- **SHA-256.** NIST FIPS 180-4 specifies the Secure Hash Standard. In DocVerify, the digest represents the exact finalized PDF bytes and is compared after local recomputation. The digest is not an encryption mechanism or evidence of the origin of the document. [NIST FIPS 180-4](https://csrc.nist.gov/pubs/fips/180-4/upd1/final)
- **Ed25519.** Josefsson and Liusvaara specify the EdDSA signature construction and Ed25519 encoding in RFC 8032. DocVerify signs canonical registry records. Distributing trusted public keys independently lets the verifier validate a signature with a known issuer key. [RFC 8032](https://www.rfc-editor.org/rfc/rfc8032.html)
- **Argon2id.** Biryukov et al. discuss memory-hard password hashing and specify Argon2id in RFC 9106. DocVerify uses the Argon2 library’s password hashing and verification functions. The evaluation did not tune memory or time costs for production hardware. [RFC 9106](https://www.rfc-editor.org/rfc/rfc9106.html)
- **QR codes.** DENSO WAVE describes QR Code’s two-dimensional carrier and error correction capabilities. This project uses the carrier to encode a registry URL and random reference. Copying the carrier is possible, so the public browser communicates registration status. [DENSO WAVE QR Code overview](https://www.qrcode.com/en/about/)
- **TLS.** RFC 8446 specifies TLS 1.3. TLS authenticates the network endpoint and protects API traffic when deployed with a valid certificate. The application still verifies the Ed25519 signature with its pinned key. [RFC 8446](https://www.rfc-editor.org/rfc/rfc8446.html)

Together, these technologies support distinct checks for byte equality, issuer authorization, and live revocation. A QR scan can establish only the live registry claim returned by the configured service. A complete local check requires the presented PDF and the trusted key.

## Chapter 3 · Methodology and design

The implementation extended the existing Phase 2 prototype in increments. First, the unchanged test suite established a baseline. Next, a transactional SQLite migration added accounts, institutions, sessions, per-institution key metadata, and administrative audit events. Local scanner and reporting features were then added without creating an upload path.

The evaluation used synthetic certificates and isolated temporary instances. The test cases checked legitimate issue, lookup, verification and revocation, old signatures after migration, tenant-bound administrative access, account suspension, credential expiry, key rotation, audit integrity, and recovery from backup. The benchmark was serial, repeated 50 times using a one-page synthetic certificate and the in-process FastAPI test client. Wall-clock timings included SQLite and request processing where applicable.

### Issuance and verification sequence

```mermaid
sequenceDiagram
    participant C as Local Python client
    participant R as FastAPI registry
    participant D as SQLite
    Note over C: Append QR and hash the final PDF
    C->>R: Register reference, digest, and document type
    R->>D: Check tenant credentials and store signed record
    R-->>C: Signed record
    Note over C: Check signature using an independently trusted key
    C->>R: Verify reference and locally computed digest
    R->>D: Read registration and revocation state
    R-->>C: Match result and signed record when applicable
```

### Database relationships

```mermaid
erDiagram
    INSTITUTION ||--o{ ACCOUNT : assigns
    ACCOUNT ||--o{ SESSION : owns
    INSTITUTION ||--o{ SIGNING_KEY : provisions
    SIGNING_KEY ||--o{ DOCUMENT : signs
    INSTITUTION ||--o{ DOCUMENT : issues
    DOCUMENT ||--o{ AUDIT : records
    ACCOUNT o|--o{ ADMIN_AUDIT : acts
    INSTITUTION o|--o{ ADMIN_AUDIT : scopes
```

Superadmins have a nullable institution reference. Legacy records have null tenant and key columns and map to the reserved legacy scope. Admin audit actor and tenant IDs can be null for legacy or platform-level events.

## Chapter 4 · Implementation and evaluation

The baseline suite passed 18 automated tests. The expanded suite passed 34 tests, including synthetic QR image decoding, aggregate report export, backup restore, and tenant-isolation checks. The live Tkinter smoke test used an isolated Linux display and a disposable local backend. See the project progress log for the latest runs and environment details.

Observed timing on Linux x86-64 with Python 3.12.14. Each step is reported in milliseconds over 50 synthetic iterations.

| Step | Median | Maximum |
| --- | ---: | ---: |
| Assemble QR page and hash final PDF | 10.50 | 20.05 |
| Sign and register document | 5.41 | 9.14 |
| Public registration lookup | 2.88 | 3.57 |
| Server-side digest comparison | 3.09 | 3.76 |

Reproduce with `python scripts/benchmark.py --iterations 50` after installing the test extra. These measurements do not characterize remote round-trip time, concurrent throughput, user acceptance, physical QR scan performance, or performance on large PDFs. They represent a development environment and should not be interpreted as a service-level guarantee.

## Chapter 5 · Conclusion and future work

The prototype demonstrates local file processing, institution-scoped registry management, and detection of PDF byte changes with authenticated registry records. It also exposes registration and revocation status through a QR page with minimal public fields. The system still depends on secure issuer key provisioning, a live trusted registry, and protected backups. Hardware-backed signing, external audit checkpoints, hardware camera trials, Windows UI evaluation, load testing, and real institutional deployment are future evaluations.

### Defense demonstration

1. Use a synthetic certificate and issue it through the desktop application.
2. Scan the QR image and explain the returned status and the local integrity check.
3. Verify the issued PDF with an independently provisioned key, then resave a copy and compare its result.
4. Revoke the original reference through the correct institution and demonstrate the revised verification result.
5. Show the privacy boundary in the API schema and the aggregate report. Use the threat model to explain the consequences of a compromised signing key or a rolled-back registry snapshot.
