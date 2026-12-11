# Gold reporting helper migration amendment

The installed 270e0d2 provisioner rejects the legitimate predecessor reporting helper. Its allowlist admits only an absent helper or the new signed payload. The amendment adds one exact predecessor SHA-256; it does not alter the trust guard, provisioning authorization, backup/claim protocol, Gold package or reporting projection.

## Provenance and host evidence

Read-only Admin job `5c4ab5236d4840deb982643796cfa88e` exited 0. It verified the installed 270e0d2 envelope signature, sequence 1797003542, manifest `6afa30fc164ad663b3bef3d81f82459d0dc596e2fbe1646ada692e7fec08fd8c`, and exact installed bootstrap. It independently verified the retained a0c57a8 recovery: inventory `52068bf468f6624f1cf6d4a414679adf0ab91a1a8905f6f94ecc256843fdcd9d`, signed connector and bootstrap verified, zero drift.

Read-only job `7d975a47ed81434293862f7a2b809e29` exited 0. Installed and retained helper SHA-256 both equal `ba18b3baee8d8614a42aaeb9ba37f1d9d8d559358a32e56d31a4054bde6abe79`. Gold PID 2040610/restarts 1 and dashboard PID 2022448/restarts 0 were unchanged. Gold-control service and socket were inactive. Original reporting epoch SHA-256 remains `156bd7641bcd5b4ca2327f1e689179cc91c7076cd8cb0be1d55a369c6ff10dc5`.

## Validation

`PYTHONPATH=.. /var/tmp/recover-gold157-tests/bin/python -m unittest test_gold_operational_provision -q`: 16 tests passed. Covers absent/prior/current/unexpected helper, modified predecessor, trust failure, hardlinks, actual trust checks rejecting unsafe ownership, writable modes, symlinks and unsafe ancestors, exact backups, interrupted publication, replay rejection, console requirement and unchanged Gold PID postconditions.

## Release boundary and rollback

This is signed executable code, so the installed bootstrap must not be edited directly and the old helper must not be removed to circumvent its guard. A new Admin envelope and exact-commit independent review are required; retain the unchanged Gold bfb51cca package and manifest `65cd0f23660513fd7361bc583ffeb637a62618bf1067c8be438e1e9e689af4da`. Operational review binds the new Admin envelope and must be updated through the existing signer. Do not reuse an approval for another commit or extend request TTL.

Use existing consolidated signed installation and independent rollback authorization, retaining a verified code-only recovery of current 270e0d2. After installation, obtain a fresh provisioning plan on the actual stopped-control baseline; console apply must back up the exact predecessor helper and affected configuration before publication. Restore only Gold-control service/socket via the reviewed procedure. Gold PID and original reporting epoch must remain unchanged throughout provisioning. Any ambiguous claim is inspected via its durable receipt, never replayed. Code/configuration rollback never restores journals or resets the epoch. Subsequent Gold release transition remains gated by genuine account identity, fresh positions/orders, reconciliation, checkpoint and owner authorization.

No installed code, trading engine, journals or runtime service states were changed during this investigation. No autonomous readiness claim is made.
