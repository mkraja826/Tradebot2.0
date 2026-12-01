# BTC read-only deployment checkpoint

Perform preflight before stopping the BTC scanner. A successful test suite is
not evidence of the VM's installed revision, account identity or current orders.
Verify the current root-owned release and installed unit against the approved
Git objects first, then obtain a fresh authenticated BTC-only `capture()` result.
Keep its account-isolation and UI-evidence freshness checks intact. Never create
new identity evidence by changing an old observation timestamp.

Open the existing production journal with `mode=ro`, enable
`PRAGMA query_only=ON`, and call
`btc_v2_research.deploy.journal_preflight.inspect` with the verified BTC account
and the capture's exact normalized positions and orders. Close the connection
explicitly; a SQLite connection context manager alone does not close it.
This preflight does not initialize or migrate the database.

`RecoveryJournal.state('position')` returns `None` for an absent row or a
committed JSON `null` marker after a position is cleared. The preflight preserves
those representations in its report. It does not invent a checkpoint, entry,
original risk or order ownership. A populated checkpoint must match the supplied
broker positions exactly. Unknown intent states, malformed/ambiguous checkpoints,
wrong account bindings and corrupt databases fail closed.

`flat_readonly_restart_consistent` covers only the flat recovery case: matching
empty positions, no surviving orders and no reserved/uncertain intents. A false
result requires review; do not delete exchange protection or journal records to
make it pass. A true result is not permission to send orders, proof of API
authentication, execution acceptance or evidence of a valid passkey grant.

After consistent private backup, stage and verify the complete approved target
before changing the selected release. Keep activation absent during read-only
deployment. Save a durable stage/failure report even if execution exits nonzero.
On interruption, inspect the current revision, service and backup checkpoint;
do not replay deployment because its client output was lost. If failure leaves
the previously selected verified release inactive, restoring that same scanner
in read-only mode is distinct from selecting an older revision. Selecting an
older revision remains subject to the separately authorized rollback process.

Verify fresh service health, disabled transmission, unchanged protected-service
PIDs and installed hashes after the action. Preserve audit/journal/credential
evidence and remove temporary SSH authorization, private keys and sessions. Run
the independent revocation check. The preflight has no shell, service, order,
network, credential or activation-grant writer.
