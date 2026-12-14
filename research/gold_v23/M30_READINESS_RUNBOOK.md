# M30 — operational readiness supplement (no activation)

RC.1 remains byte-for-byte immutable. This supplement is separate from its
81-file manifest. It has no exchange client, credential, service or order
interface. Do not install or activate it during the frozen observation period.
The V2.2 observation period remains Dec 13–20, 2026 as previously agreed.

## Read-only observation adapter

Use operational_readiness.read_completed(path, start=cursor, now=observed_epoch,
environment="delta_india_demo", symbol="XAUTUSD", source=explicit_label).
The path must be an explicitly authorized regular SQLite archive file, not a
symlink. Reads query_only mode and a bounded snapshot; current incomplete bars
are excluded. Max 2880 5m intervals per batch. Missing, duplicate or malformed
rows return only a valid contiguous prefix and exact next cursor; never invent
bars. No complete venue tape or original availability timestamps in this
archive. Poll time is observation time, not original publication time.
Freshness warnings are advisory; this does not create a scheduler, subscribe
to a feed, feed the live engine or independently verify market provenance.
For an isolated forward_observation namespace, an authorized caller may
supply the envelopes to RC.1 ForwardInput. Do not ingest stale backlog as
genuine forward validation. Explicitly warm up before judging performance.

## Ownership and scope

journal_ownership reads only local owner equality and episode-status counts.
No actual account identifiers or raw order/fill records leave the audit.
Separate DB reads are not an atomic broker snapshot. Never infer current
flatness from closed or unverified historical episodes.
compare_ownership compares caller-provided normalized account/symbol,
timestamps, direction, quantity, entry ID and local strategy owner. Matching
supplied evidence is NOT independent broker authentication or authorization.
Obtain authenticated read-only demo account/position/order/fill evidence and
check ownership against the actual runtime, including protective orders and
recovery of open episodes. Do not import an existing position based on these
diagnostics. Unknown, stale or mismatched evidence remains warning-only.

## Dashboard acceptance

mount_rehearsal requires the existing owner authorization, non-null PIN
session callback and existing same-origin CSRF guard. No fallback login.
Use an isolated loopback-only test host, synthetic sessions, disposable
policy, and all five existing route adapters. Test unauthorized requests,
missing PIN, cross-origin writes, invalid CSRF, valid owner and existing
routes. No production credential access or actual PIN attempt. Production
acceptance must be performed by the owner via the existing login UI on an
explicitly approved candidate. No change to the deployed dashboard.

## Signing preparation

Build RC.1 from exact committed sources per RELEASE_RUNBOOK.md and verify
the known bundle digest. signing_statement(root,bundle) binds the RC.1 commit,
bundle and manifest digests, and the exact three readiness-supplement files.
Review the canonical statement SHA-256 separately. This is an unsigned
review statement, NOT a registered or deployable Gold release manifest.
No private key access, signature, registration or approval consumption.
Use the existing independently authorized signing and review process only
after the actual operational candidate exists and has been reviewed.

## Migration and rollback

restore_check rehearses quiescent *isolated V2.3* DB backup and restore into
a new namespace and compares records, policy audit and source hashes.
No V2.2 state adoption, production schema migration, stale order restoration,
service change or code switch. Keep the original namespace unchanged.
An eventual code-only rollback requires an exact independently verified prior
release and preservation of current broker ownership and current operational
journals. Never restore stale trading records over current records. Plan
separate approval and test of real broker/state compatibility; no automatic
rollback or service restart. This supplement cannot execute a rollback.

## Acceptance boundaries

Readiness checks are evidence reports, not runtime gates. No deploy, activation,
order submission or automated shutdown. Missing real broker evidence, signed
operational candidate, actual live forward feed, full tape, real cost/contract
provenance, production authentication and operational rollback remain blockers
to an exchange-capable candidate, not reasons to stop V2.2. Preserve existing
observation and daily/hourly monitoring. Report what was actually verified.
