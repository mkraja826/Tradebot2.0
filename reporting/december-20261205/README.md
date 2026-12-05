# December 2026 reporting source checkpoint

Source-only checkpoint of the dashboard and read-only reporting changes deployed on
December 5, 2026. This directory is an archive/review bundle, not a deployment
package or a new engine release. The existing application, Python environments,
public chart library, private local read-only provisioning, and current engine
journals are prerequisites. Do not apply the service drop-in verbatim to another
host without reviewing paths and permissions.

## Scope

- Current BTC V3.1 and Gold V2 reporting, anchored at December 1 00:00 IST.
- Read-only execution journal exports, matched closed-position results,
  authenticated wallet postings, and deterministic strategy diagnostics.
- Current chart markers, fresh Gold protection levels, and dashboard workspace
  separation from legacy research. BTC active protection prices remain pending
  independently verified current-order evidence.
- Tb2.0 connector source and separate reporting service/timer definitions.

## Provenance and limits

The source files are copied from the deployed reporting release and connector.
The checksum manifest covers every source/config file in this archive, excluding
the manifest itself. No credentials, account snapshots, broker records, secrets,
or trading-engine code are included. Host paths are deployment-specific.
Legacy research modules remain separate. The wallet reporter relies on existing
read-only demo account clients and journal identity binding. Opening equity and
equity drawdown are not independently reconciled. Wallet postings may lag fills.
Browser rendering and live BTC protection overlays remain to be verified.
No new AI inference is part of current execution.

## Deployment review

Integrate these sources into the canonical reporting package only after reviewing
the original release dependencies, tests, configuration, and rollback procedure.
Do not replace or restart either frozen trading engine. This checkpoint is not
approval to deploy or merge. No production workflow is requested.
