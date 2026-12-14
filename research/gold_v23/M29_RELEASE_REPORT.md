# Gold V2.3 — M29 consolidated release acceptance

Date: 2026-12-14 IST.
Baseline: e6d2b391a0df1c977e6a94d19addf8af28350cce (M28).
Candidate: gold-v23-rc.1.
Scope: offline, isolated Delta India Demo XAUTUSD shadow/research.
**Not an exchange-capable release. Unsigned. No deployment or exchange orders.**

## Package and integrity

Deterministic stored ZIP created twice in tests with identical bytes; explicit
allowlist of 81 payload files plus embedded manifest (82 archive members).
32 Python modules, 23 test files, 15 dashboard static assets, 11 documentation
and configuration files. No raw archive, SQLite database, credentials,
deployment scripts or operational service configuration in the bundle.
The manifest contains per-file SHA-256, byte sizes, strategy/version inventory,
scope and dependency contract. Full bundle verification checks the separately
supplied digest, exact member names, regular file type, size limits, manifest
and content hashes. Tampering, unexpected members and overwrite attempts tested.
The manifest, sources, runbook and acceptance report are committed to the
development branch; ZIP is reproducible from them, not published as a release
asset. This digest is not an independent digital signature.

Bundle bytes: 704485 (687.97 KiB).
Bundle SHA-256:
1f20fa5459c627ea1f5cba3d1b885e2a7d9b9d914f06816e43f2a8994b1e3ed5
Manifest SHA-256:
ff732cf38e352039e9e66c7edb8d8e79175056e613a3c4a8dfe088f779da2466

The embedded manifest excludes itself, README and M29 reports/summary from
its hashed payload. This avoids a self-referential digest. Package build
checks example config and dependencies; it has no install or activate action.
See RELEASE_RUNBOOK.md for reproducible build and verify commands.

## Dependency and acceptance results

VM Python 3.13.5, SQLite 3.46.1, four required IANA timezones available.
No non-standard-library Python package dependencies. Linux /proc monitoring
and existing PIN-aware dashboard host are required for their respective
optional features. Preflight accepts Python 3.11–3.13; only 3.13 tested.
No frontend package/build step. Node unavailable; JS syntax checks not run.
All 598 Python tests passed from the extracted verified bundle (585 prior,
13 new); zero emitted ResourceWarnings. Prior tests cover all six long/short
lifecycle, shared arbitration, native risk/retention/recovery, persisted
learning and five authenticated HTTP modules. Auth tests use fixtures,
not actual production PIN or browser acceptance.

The new suite verifies strict release config, explicit six modes, invalid
scope/duplicate/nonfinite JSON rejection, bounded completed observation
envelopes, caller-supplied complete prints, macro evidence validation,
forward adapter lifecycle/gaps, archive read-only batches, default shadow
mode, open owner/policy/learning backup restore, quiescence/scope checks,
storage warning semantics, deterministic bundle, tamper detection and
dependency preflight.

## Runtime adapter and migration rehearsal

release_runtime.py provides caller-supplied observation-only JSON envelopes
and bounded read-only archive batches. No live feed subscription, scheduler,
credential handling or broker API. Validate source, demo symbol, timestamps,
bar geometry and optional print/event limits; malformed macro inputs warn
and remain neutral. Existing integration preserves independent and shared
shadow lanes, no exchange execution. Observation gaps/conflicts report
warnings, not operational trading shutdowns. Inputs and provenance remain
caller supplied. Restore copies only a quiescent, identity/schema-validated
V2.3 namespace into a new directory via SQLite backup and quick_check.
Five files are not one distributed snapshot; caller must ensure quiescence.
No operational V2.2 state import, migration or rollback tested. Preserve
source namespace; never overwrite or activate a restored copy. Migration
of real account/position ownership and service rollback is still a blocker.

Actual archive rehearsal from extracted ZIP: 864 completed 5m observations
(2026-11-29 14:40 IST to 2026-12-02 14:40 IST), subset of previously examined
M27 archive. Source read-only extraction created a separate rehearsal
SQLite copy because ordinary test user cannot read original archive.
No original permissions changed. Copied archive SHA-256:
bc34c7bc74f7db727d05850afefd6c923401605b7f04278b49601223b06f4971
Canonical input bar SHA-256:
6d9fa0c1078fb049dfc66ef10ee705b6b942d93783d6450ee09e306e8833a5c1

| Check | Result |
|---|---|
| Independent observations | 864/864 |
| Shared observations | 864/864 |
| Closed simulated trades / lane | 2 Trend Pullback |
| Net modeled P&L / lane | +1.953275 USD |
| M17 ledger records / lane | 2, exact coverage |
| Final open positions or pending entries | 0 |
| Restored lane state / settings | Identical |
| Source rehearsal DB hashes | Unchanged |
| Combined source namespace | 630784 bytes (616 KiB) |

All six modes enabled explicitly for this isolated pilot only; example
config defaults all six to shadow. Same M28 assumed USD 1,000 capital,
1% risk, 20% margin, nominal 20x leverage and modeled costs. No actual
fee settlements or complete tape/macro source. Other three candle-based
families generated no trades; VWAP and ORB unmeasured. 2628 advisory
warnings over both lanes, including warm-up and missing evidence; no
fabricated data. Two simulated trades are not profitability evidence.

## Storage planning

Read-only root filesystem snapshot: 31,460,429,824 total bytes;
22,055,657,472 used; 7,998,963,712 available. Advisory model assumes 100
trades per lane/day for 90 days, 16 KiB per trade, two lanes, 8 MiB initial
DB and 2 MiB package reserve, two backup copies and 2 GiB free reserve.
Active estimate 305,397,760 bytes (291.25 MiB). Required free capacity
3,063,676,928 bytes (2.85 GiB), available 7.45 GiB. No storage warnings
at snapshot. This is a model, not long-run verified record growth or a
disk capacity guarantee. No deletion, restart, resize or shutdown.
Monitor actual target volume, backup/journal sizes and growth.

## Release blockers and next acceptance

RC.1 packaging/isolated acceptance passed. Exchange-capable deployment is
NOT approved or ready. Remaining blockers:
- Independent release signature, review and explicit deployment approval.
- Real read-only forward market data, complete venue trade prints, reliable
  macro/fee/funding/account/contract provenance and adequate new observations.
- Actual operational demo adapter, verified broker state and position/order
  ownership, integration safety tests and migration/rollback for V2.2.
- Actual dashboard PIN and browser acceptance, JS syntax check and longer
  running resource/load measurements.
- No genuinely untouched robustness evidence; earlier small samples do not
  validate profitability. Warning-only analytics/monitoring retained.

Do not activate RC.1 as an exchange execution engine. Existing V2.2 stays
frozen. M30 should first resolve operational acceptance prerequisites; no
deployment may be inferred from this package.
