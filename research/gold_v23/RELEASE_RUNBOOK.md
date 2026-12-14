# Gold V2.3 RC.1 — offline release runbook

This is a shadow/research release candidate, NOT an autonomous exchange
execution release. No deploy command, service file, credentials, network
subscription or order submission is included. Existing V2.2 remains frozen.

## Dependencies and integrity

Python 3.11–3.13 supported by the preflight; only 3.13 is verified on the
development VM. Standard library, SQLite >=3.24, OS IANA timezone data
(Tokyo, London, New York, Kolkata), Linux resource monitor, existing
PIN-aware dashboard host for an optional mount. Five static HTML/CSS/JS
asset sets require no package installation or frontend build. Node is an
optional offline JavaScript syntax check, not a runtime dependency.

From the repository root, outside operational directories:

    python3 -m research.gold_v23.release_candidate dependencies
    python3 -m research.gold_v23.release_candidate build --root . --output /tmp/gold-v23-rc1.zip
    python3 -m research.gold_v23.release_candidate verify --bundle /tmp/gold-v23-rc1.zip --sha256 EXPECTED_SHA256

Compare the result to the separately reviewed digest in the acceptance
report. Verify before extracting to an empty test directory. Build does
not overwrite. The explicit inventory includes runtime code, test code,
UI assets, example configuration, this runbook and M24–M28 evidence;
it excludes raw market data, operational DBs, credentials, README and the
M29 acceptance report (to avoid self-referential hashes). Embedded manifest
hashes every payload file. The outer bundle digest and manifest digest are
not a digital signature. Independent signing and approval remain pending.
Run the entire suite from the extracted directory:

    PYTHONDONTWRITEBYTECODE=1 python3 -W always::ResourceWarning -m unittest discover -s research/gold_v23/tests

## Configuration and adapters

The example config is an explicit hypothetical model, all six strategies
shadow-only; shared lane admits no enabled entries until policy is changed
through the authorized research registry. Model costs, contract size,
leverage and margin are assumptions, not verified broker settings. Change
source/account to the intended isolated identity before initializing; reject
unknown fields, nonfinite numbers, live scope, wrong symbol and any order
submission flag other than false. No credentials in config.

    from research.gold_v23.release_runtime import load_config, make_runtime, archive_batch
    data = load_config("research/gold_v23/release_config.example.json")
    runtime = make_runtime("/tmp/v23-integration-rehearsal", data)
    # Explicit read-only archive path and completed 5m boundaries required:
    # archive_batch(runtime, ARCHIVE, start=START, end=END, as_of=AS_OF)

For forward_observation mode, create a separate namespace with an explicit
source. ForwardInput(runtime).ingest(raw_json) accepts only an explicitly
scoped completed bar plus observation timestamp and optional macro snapshot;
prints are absent unless the caller supplies complete trade tape. No data
fetching, independent provenance verification, or polling scheduler. Model
fills are retrospective reference next-open fills, not broker or tick fills.
Gaps or conflicts return warnings; retry failed observation before advancing.
An archive batch is bounded to 2,880 bars. Do not substitute revised candles,
proxy trade prints or future data. No automatic liquidation on missing data.

## Migration rehearsal and rollback

Do not copy, update, replace or read-write open V2.2 databases. No schema
migration of V2.2 is implemented; no operational position/order ownership
is imported or inferred. For M29, start with an explicit new V2.3 namespace,
five dedicated DBs and explicit strategy modes. For an existing *quiescent*
isolated V2.3 namespace, restore_rehearsal(source, target, data,
quiescent=True) validates scope and schema, performs SQLite backup into a
new non-overlapping directory, checks quick_check, reopens and validates
policy. Caller must ensure no writers; five files are not a distributed
snapshot. No overwrite, service changes or automatic cleanup. Verify source
and restored shadow/learning counts, open owner, pending entry, policy audit
and matching P&L before using the restored test namespace. Failed rehearsal
leaves only isolated files. Keep the original namespace intact. Do not activate
the copy on the running service. Production migration/rollback must be
separately designed, approved and tested against actual operational state.

## Optional dashboard acceptance

Mount through Integrated.mount(base, existing_api, lane=...) only in an
isolated host with the existing PIN-aware owner authorization and CSRF
implementation. Both lanes have separate analytics/position/review evidence;
no new login path. Settings affect only research policy. Check authorized and
unauthorized access, existing routes, no write access to read-only modules,
projection warnings, storage/market age warnings. Production PIN and browser
acceptance remain separate tasks. Never bind a test server to public interfaces.

## Advisory storage plan

Use storage_plan(path) for a conservative model: two lanes, 100 trades per
lane/day, 90 days, 16 KiB per trade, 8 MiB initial DB reserve, 2 MiB bundle,
two backups, 2 GiB free reserve. Actual record sizes and growth may vary.
No auto-delete, restart, shutdown or trading gate. Verify target volume rather
than tmpfs; monitor journal and backup sizes, disk utilization and actual
long-run growth.

## Release blockers

Before an exchange-capable demo release: explicitly approve and validate
real read-only market feed provenance, complete trade prints, macro availability,
venue fee/contract/account settings, real ownership and isolated demo broker
adapter, authentication on the actual dashboard, live forward observation,
long-duration resource behavior and operational safety. No genuine unseen
robustness evidence yet. Require separately approved signed candidate,
deployment/rollback procedure and acceptance on actual infrastructure.
This package intentionally has no exchange execution interface; M30 cannot
be treated as an automatic activation step.
