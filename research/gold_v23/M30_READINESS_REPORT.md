# Gold V2.3 — M30 operational readiness preparation

Date: 2026-12-14 IST. RC.1 baseline:
e064f038205542eed521ff49ce79fd0ec46a2aa2.
This is a readiness supplement, NOT deployment or an exchange-capable
release. Frozen V2.2 and the Dec 13–20 observation period remain unchanged.

## Implementation and acceptance

operational_readiness.py implements scoped read-only SQLite completed-bar
reader, local journal ownership evidence, normalized supplied-position
comparison, existing auth mount compatibility, unsigned signing statement,
and isolated restore comparison. No network subscription, scheduler,
credential handling, order API, service lifecycle or activation authority.
All diagnostics advisory. A supplied source label is not proof of demo
venue provenance. The source's archive timestamps cannot establish actual
original availability, historical execution costs, complete tape or market
sequence. Gaps/duplicates return contiguous prefix with exact retry cursor;
no fake candles and no production permission changes.

11 new tests plus 598 previous = 609/609, zero emitted ResourceWarnings.
Tests cover completed-only, read-only source, gap and duplicate handling,
malformed data, freshness, demo scope, local ownership mismatch, supplied
position comparison (not authentication), missing PIN callback, quiescent
restore with a simulated open position and deterministic signing statement.
RC.1 remains byte-for-byte unchanged; the new files are a separate
supplement, not part of its original manifest. Rebuild from branch and
verify RC.1 digest before any separate independent review.

## Actual read-only operational observations

Initial Admin observations: Gold service running, zero restarts, runtime
and QA fresh, controller no_candidate, execution readiness unconfirmed.
Active-release inventory identifies configured release directories only;
runtime commit verification false. Independent broker-evidence inventory
reported packet_unavailable, missing entry/position/close receipts, complete
fill history, terminal account snapshot, submission journal and operator
statement. No authenticated broker call or raw account export performed.

M30 adapter checked current archive market-v3.sqlite at UTC epoch
1797245662. Requested 12 completed 5m XAUTUSD intervals
[1797241800,1797245400); received 11 contiguous intervals. Latest start
1797244800, age since end 562 seconds. Retry cursor 1797245100.
One completed interval unavailable warning. No original availability or
complete trade-print provenance verified. No actual forward shadow feed
started, and no live data inserted into V2.2 or V2.3.

Read-only local episodes.sqlite and orders.sqlite owner rows agree.
53 local episode records; latest stored status counts: closed 49,
flat_attribution_unverified 4. Separate journal snapshots are not an
atomic broker snapshot; no claim of current flatness or order ownership.
No account ID, order ID or raw position data reported. Four unresolved
attributions and missing independent broker evidence are warnings only.
The supplied-position comparison utility does not authenticate sources and
never authorizes execution; matching evidence alone cannot prove ownership.

## Authentication compatibility

Installed dashboard backend source SHA-256:
e138ccf299ebebcb2456b608d33d4bbe238cabc8c7d560e6008ec9f29551d627
Installed StorageMaintenance source SHA-256:
165f32dad3ad0a39b4197cedfdd642867347c256d5b03a7ac3e5bea1bb2a675f
Ordinary test user lacked permission to load the installed backend file.
A scoped read-only root audit extracted only the original constructor and
authorize methods from StrategyAPI and StorageMaintenance into a disposable
fixture; no production permissions, credentials or login state copied.
Executed those exact methods as ordinary user with synthetic Access subject
and PIN-session callbacks on loopback HTTP and disposable policy files.
Five module pages/assets passed authenticated access and rejected missing
owner and PIN. Invalid Host, invalid CSRF and cross-origin write rejected,
authorized disposable policy write passed, existing base route preserved.
Actual Access assertion validation, real PIN verification, production browser
rendering and real authenticated deployment acceptance remain unverified.
This is method compatibility, not complete production authentication.
No real login, credential access or production dashboard modification.

## Signing and migration preparation

Rebuilt immutable RC.1 with unchanged SHA-256:
1f20fa5459c627ea1f5cba3d1b885e2a7d9b9d914f06816e43f2a8994b1e3ed5
Manifest:
ff732cf38e352039e9e66c7edb8d8e79175056e613a3c4a8dfe088f779da2466
Unsigned review statement binds exact RC.1 commit/digests plus three
supplement file hashes. Statement SHA-256:
30a5e09fdbddd2e71d54260b0564db9816b35bd14b210d80af992b010a4d651e
See M30_SIGNING_STATEMENT.json. Not the operational Gold deployment
manifest. No key access, signing, registration or approval requested.

Quiescent isolated SQLite backup and restore comparison tested with an
open simulated owner; source hashes and copied state match. M29's restore
and closed learning tests remain passing. No actual V2.2 migration, code
switch, broker position adoption or operational rollback was executed.
A future rollback must be code-only with verified prior revision and
current operational state preserved, never stale trading-record restore.
See M30_READINESS_RUNBOOK.md.

## Remaining blockers

1. Genuine authenticated read-only demo broker/account/position/order/fill
   evidence and actual runtime identity; local journals alone insufficient.
2. Verified forward feed, complete trade prints and reliable macro/fee/
   funding/contract provenance; no independent unseen performance evidence.
3. Actual operational execution adapter and position ownership/lifecycle
   safety tests; absent from this intentionally observation-only supplement.
4. Real owner PIN/Access/browser acceptance and resource/load testing.
5. Exact exchange-capable release package, independent signature/review,
   production-safe migration and code-only rollback rehearsal.
6. Explicit deployment approval after the frozen observation period.

No production readiness claim. Continue V2.2 observation and existing
monitoring without changing strategy or stopping services due to these
diagnostics. No deployment, activation or exchange orders.
