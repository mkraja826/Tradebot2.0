# Installation security review — HOLD

Scope: GitHub-only isolated candidate. No live installation or real execution authorization.

Implemented controls: signed commit/schema/file manifest, independently configured release pin, separate signed rollback authorization with five-minute maximum lifetime and durable single-use nonce, owner-only trust files, advisory activation lock, atomic symlink replacement and directory fsync. Retention database is preserved. CI includes concurrent activation, killed lock owner, before/after replacement process exit, and independent TLS process restart tests.

Remaining gates:
- New regression results must be checked on exact candidate.
- Process exit is not a power-loss test. Release file and parent-directory durability before activation must be established; fsync failure after replacement is an ambiguous outcome requiring reconciliation.
- Fixture owner can modify trust, release, nonce and database files. Production needs independently provisioned root-owned immutable release/trust paths, separate service identities and effective permission tests; parent paths and hardlinks must be reviewed. Advisory locking only coordinates cooperating processes.
- Signed schema version and column checks do not establish migration compatibility or full constraint equivalence. No automatic migration or database restore is authorized.
- Rollback authorization is a separate signing-key primitive, not yet bound to the actual passkey approval service. Interrupted rollback consumes authorization; no automatic retry.
- Independent TLS process test uses local loopback and a shared temporary database, not a provisioned off-host service. Remote retention, certificate lifecycle and bootstrap provisioning remain external gates.
- Actual systemd installation, service health, isolated VM browser passkey ceremony and recovery drill require separate authorization.

Decision: HOLD for isolated VM installation and real execution until these gates are resolved. No merge or deployment.
