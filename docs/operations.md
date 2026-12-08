# DocVerify operations

## Trust and keys

- `DOCVERIFY_HOME` defaults to `./instance`. Restrict the operating-system account and instance directory. On POSIX, DocVerify creates secret files with mode 0600 and its own instance and key directories with mode 0700. On Windows, configure equivalent directory ACLs.
- The legacy key and the historical per-institution Ed25519 private keys stay in the instance directory. Place that directory on encrypted storage under a dedicated service account. The current implementation keeps historical private keys because it re-signs revocations with the original record key. A hardware-backed key store and a recovery protocol for signing-key compromise remain open.
- Rotate a nonlegacy tenant key with `docverify manage POST /api/institutions/INSTITUTION_ID/keys --username platform-admin`. Distribute its independently verified PEM before issuing with it. Keep earlier trusted PEMs to verify historical records. If a key is suspected compromised, remove that PEM from verifier trust and review affected records before resuming issuance.
- Accounts use Argon2id password hashes and random eight-hour bearer sessions. SQLite stores session SHA-256 digests. Admins should provision credentials out of band and have users change initial passwords. Store the superadmin recovery credential in a controlled password vault. A trusted operator can recover an existing superadmin from the local server terminal. MFA remains future work.

## Superadmin recovery

If the platform administrator is locked out, stop the server and use the operating-system account that owns the instance. Verify `DOCVERIFY_HOME`, run `docverify maintain` to compare your audit checkpoint, and take a restricted backup before recovery. Run `docverify recover-superadmin USERNAME` from a terminal that supports hidden password input. Enter the replacement password twice.

Recovery requires the current database and its intact audit key and chain. It updates an existing enabled superadmin, revokes that account’s sessions, and appends a HMAC-authenticated recovery event with the account’s opaque ID. The event has no application actor because the operation runs under the local OS identity. Record the operator identity separately in the deployment’s administrative log. Keep the replacement password in the approved vault, verify that you can sign in after restart, and record the new checkpoint. The command leaves institution accounts, signing keys, documents, and the legacy-token setting intact.

## HTTPS and access limits

Use a dedicated HTTPS endpoint and a valid certificate. Two supported process configurations are:

- Loopback Uvicorn behind a locally managed reverse proxy. Set `--trusted-proxy 127.0.0.1` only when the proxy runs there, and have the proxy replace incoming forwarded headers, cap the request size, and limit request rates. Complete account bootstrap before configuring external access. Restrict access to `/docs` and `/openapi.json` at the proxy as appropriate.
- Direct TLS for a controlled installation using `docverify serve --host 0.0.0.0 --port 8443 --tls-cert FULL_CHAIN --tls-key KEY_FILE`. Bind any public interface only after configuring the firewall and service identity.

Application login throttling permits ten attempts per minute per trusted peer address, across workers sharing the same SQLite database. The address bucket uses a keyed, per-minute digest. The application rejects non-JSON and compressed API write bodies and limits declared and streamed bodies to 8 KiB before parsing. Empty requests such as revocation are still allowed. Use edge rate limits, connection timeouts and body-size limits for public endpoints, load control, and sustained abuse. Default CLI server access logs are disabled. If enabling proxy access logs, avoid retaining QR references, client addresses, or request bodies beyond the operational need.

## Backup, restore, and retention

1. Stop the service. Run `docverify maintain` and save the event count and HMAC head in independent restricted storage. Record the checkpoint date.
2. Run `docverify backup /path/to/new-backup-directory`. This copies a checked SQLite snapshot together with instance keys and removes login sessions and stale counters from the backup. An absent `records.sqlite3` in the destination indicates an incomplete copy. Secure the destination before restarting the service.
3. Test a restore in a separate private directory. Run `docverify maintain` and compare the checkpoint, then verify a synthetic PDF and its known revocation status. For a production restore, keep the original directory for review, reconcile changes after the backup, and restart with `DOCVERIFY_HOME` pointing at the validated restore.
4. Startup and audit-report generation now verify the HMAC chain; backup also verifies it before copying and after writing the snapshot. If validation fails, investigate the instance before restarting or distributing reports. Run `docverify maintain` periodically to verify the audit chain and remove expired login state. Administrative events use opaque IDs. Choose and record the retention and disposal period for protected backups and active institutional records before deployment. The audit chain has no automatic event deletion. Archive checkpoints independently. A database-only attacker can truncate the chain or restore a previously valid snapshot, which requires an external checkpoint to detect.

The report endpoints return at most 1,000 aggregate rows ordered by UTC date. Registry counts describe present document status grouped by issuance date. Audit counts summarize administrative events, including document events, grouped by event date. Institutions see their own scope and platform admins can see aggregate counts across institutions. Reports omit account and document identifiers.

## Verification boundaries

| Risk | Control | Remaining exposure |
| --- | --- | --- |
| Copied QR | Status-only lookup and local verification of the original PDF | A printout needs an independently trusted comparison process |
| Forged registry response | Pinned Ed25519 key, signed tenant/key fields, local digest comparison | Signing key compromise and stale signed responses |
| Account or token theft | Argon2id, bounded login attempts, bearer expiration and server-side revocation | A live stolen token works until revoked or expired |
| Cross-tenant mutation | Server-side current role, account status and institution scope checked inside the write transaction | A platform account can administer tenant and identity state |
| Registry file tampering | Signature checks at use, keyed audit chain, independent checkpoints | Full host compromise and undetected rollback without external checkpoints |
| Sensitive document disclosure | Local-only PDF and QR processing, small fixed API schemas | Generic metadata and digests may still be sensitive |

Live HTTPS deployment requires a target host, certificate, service identity, and deployment authorization. Hardware camera and Windows validation require the respective equipment and environment.
