# Installation security review — HOLD

Scope: GitHub-only isolated candidate. No live installation or real execution authorization.

Implemented controls: signed commit/schema/file manifest, independently configured release pin, separate signed rollback authorization with five-minute maximum lifetime and durable single-use nonce, owner-only trust files, advisory activation lock, atomic symlink replacement and directory fsync. Retention database is preserved. CI includes concurrent activation, killed lock owner, before/after replacement process exit, and independent TLS process restart tests.

Verified CI baseline: 6645ae967d7a06602bacf2668dd7825b95819320, all five workflows passed, 156 isolated security tests. Linux CI exercises actual provisioning entrypoints with root-owned policy, software WebAuthn registration and replay rejection, unauthorized provisioning denial under approval and evidence UIDs, and protected runtime signing. Unsafe policy ownership/mode tests added subsequently require exact-head verification.

Remaining gates:
- New regression results must be checked on exact candidate. Signer ancestor ownership, directory type and non-writability checks and SQLite sidecar validation are candidate controls, not verified production provisioning. Actual ACLs, mount boundaries, service code ownership and SQLite internal path resolution and residual substitution races remain to be reviewed; descriptor-based key and policy reads are implemented.
- Process exit is not a power-loss test. Release file and parent-directory durability before activation must be established; fsync failure after replacement is an ambiguous outcome requiring reconciliation.
- Fixture owner can modify trust, release, nonce and database files. Production needs independently provisioned root-owned immutable release/trust paths, separate service identities and effective permission tests; parent paths and hardlinks must be reviewed. Advisory locking only coordinates cooperating processes.
- Signed schema version and column checks do not establish migration compatibility or full constraint equivalence. No automatic migration or database restore is authorized.
- Rollback authorization now uses independent WebAuthn verification in a protected signer ledger; distinct-UID software authenticator, invalid assertion, replay and malformed-request survival CI passed at b9d6092d005b53155d34038d64888fe6cf9c76de. Trusted enrollment entrypoints are verified in Linux CI as described above; physical passkey and actual VM provisioning remain unverified. Interrupted rollback consumes authorization; no automatic retry.
- Independent TLS process test uses local loopback and a shared temporary database, not a provisioned off-host service. Remote retention, certificate lifecycle and bootstrap provisioning remain external gates.
- Actual systemd installation, service health, isolated VM browser passkey ceremony and recovery drill require separate authorization.

Decision: HOLD for isolated VM installation and real execution until these gates are resolved. No merge or deployment.
