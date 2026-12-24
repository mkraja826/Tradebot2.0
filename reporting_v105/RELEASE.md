# Gold V1.0.6 reporting review candidate

This package is unsigned. It has no order client and no approval authority. The approved running release remains the source of truth. Do not copy this folder into any Gold release directory.

## Review scope

Use the analytics plugin's existing host and stdio transport. The new read-only publisher opens the deployed operational projection, settings and memory in read-only mode and reads the existing scope-verified wallet export. It neither synchronizes writes back to source journals nor populates unknown amounts. The archive tools keep the existing research snapshot readers and require XAUTUSD. The separate shadow checkpoint is historical. Its cash and simulated closures never enter the executed ledger.

The reporting snapshot ID hashes the canonical JSON excluding its own ID. This detects mismatched observations and does not confer trust or replace a release signature. The producer, UID, paths and ACLs are security boundaries. Journal, market, wallet and execution observations have independent timestamps. The account scope is pseudonymized. Keep reports private. The time window starts on 1 December 2026 at 00:00 IST. This is a filter on the operational journal, with no guarantee of earlier history.

## Evidence and installation prerequisites

The evidence status describes the latest scan at publication. Each section reports its own age and failure count. A source age up to 30 seconds is current, through 60 seconds is delayed, and older evidence is stale. Missing and failed observations are unavailable. Readers reject expired snapshots. Historical observations are retained for context. Coverage totals are lower bounds and may omit a final unwritten tail.

Before approval compare SHA-256 for the 19 analytics imports in the existing gold-only-01 component and the two research jobs with review-dependencies.json. Verify the authorized service Python, FastMCP transport, timezone data, SQLite and the existing Admin dependency locks separately. The isolated import fixture is review material only. Never replace a hosted component with that fixture. Preserve the private writer identity for the snapshot producer and raw evidence. Never give either plugin database access.

## Review and reproduction

The candidate targets Gold `6ea6a867a0a7862a5a4ce92007cd5859e5f61b77` and snapshot schema `recover.gold.reporting.2`. Deploy the publisher and readers as one versioned set only after signed review. A stale or incompatible runtime leaves evidence unverified. The evidence view samples up to 120 persisted scans. It shows repeated and unique declines, last reasons by side, source samples, anomaly flags, quotes, up to four closure costs, five management observations and six recent command states. Times and windows differ from the full verified closed-trade ledger. Data gaps do not imply a trading stop.

1. Run the Linux Gold suite from a clean extraction and the reporting tests with both trees on the import path. Run `python3 -B -m unittest reporting_v105.test_reporting reporting_v105.test_evidence_view`. Use the Node and npm versions in `review-dependencies.json` and a clean directory. Run `npm ci --ignore-scripts --no-audit --no-fund`, `npm ls --all`, `npm run build` and `node check.mjs fixture.json` with a sanitized snapshot in the snapshot field. Confirm PIN, CSRF, policy readback and inactive controls under the existing authentication boundary.
2. Review the actual diff against PR 180 at `890f873cd2f14d96c40cbf1e6d5b6c662001407c`. The unchanged generator uses the original pre-PR 180 source at 91a546b as its input. Compare the rendered file to the committed Admin connector. Never apply the full historical patch on top of PR 180. The existing PIN-aware launcher remains in place.
3. Verify the predecessor Gold envelope against the installed Gold binding policy. The active Admin source and the envelope that originally provisioned Gold have separate identities. Confirm registry evidence, sequence, release and configuration hashes in protected staging before approval. Stop on any mismatch.
4. Review the dashboard, analytics and publisher files and their hashes separately from the Admin bootstrap. The Admin envelope does not authorize their installation. Keep the existing users, PIN, permissions, security controls, demo scope and two independent approvals. The engine writes its private observer database under the existing Gold status location. Readers must fail closed on unverified inputs. Do not grant access to raw evidence to the plugins.
5. On an authorized host compare one snapshot ID through the PIN dashboard, the read-only analytics reports and the Admin health projection. Check strategy counts, history, cost definitions, unknowns, lag indicators, protective order state and all six modes. Keep control changes in fixtures. Verify desktop and mobile views. Require the eight exact Admin checks for operational readiness. None of the offline tests grants deployment authority.

## Rollback

Keep the last signed Gold, Admin and reporting packages, configuration and credentials intact. Follow the existing independent rollback process and reverse the publisher and reader selection together. Keep the four operational databases and settings in place. Preserve evidence separately. Never restore a stale trading database to undo a reporting change. A reporting discrepancy is advisory.
