# Step 33H — isolated dry-run preparation

No installation, merge or deployment authorized by this document.

## Permission matrix
- Separate non-login approval, audit and checkpoint identities; no sudo or trading groups.
- Root-owned code, virtual environments and policy; verify all parent directories and ACLs.
- Approval identity cannot read audit HMAC key or write archive or checkpoint.
- Audit identity can read isolated SQLite database and required sidecars, write archive, read checkpoint and public key; cannot read signer private key or write checkpoint.
- Signer can read archive and HMAC key, write checkpoint, read private key; cannot write archive or approval database.
- Explicitly provision and test ACLs as each identity; current unit templates do not provision them.

## Installation gates
Verify exact candidate commit, clean artifact manifest, dependency vulnerability report, all CI jobs, distinct identities, effective ACLs, isolated database copy, backups, dedicated loopback and Access audience. No live trading paths. Bootstrap only with explicit authorization and independently recorded initial checkpoint. Verify actual passkey and failure cases before enabling any timer.

## Recovery gates
Stop isolated collector/signer on corruption; preserve archive and checkpoint, compare against independent retained checkpoint. Never truncate or rebootstrap automatically. Restore only verified backups with operator approval. Rollback isolated code without rolling back approval consumption or audit evidence. No real executor exists.

## Remaining implementation
Independent synchronous execution evidence, authenticated off-host monotonic retention, effective permission tests, crash/disk-full fault injection, executable installation and rollback tooling, and vulnerability audit remain required. Local retention is not off-host protection.
