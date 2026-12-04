# Remaining reporting repairs — 2026-12-04

This completes the follow-up to ADMIN_QA_REPAIR_20261204.md.
Existing authentication and trading engine configurations were retained.

## Dashboard
The Gold route assigned root within Handler.do_GET, making root local to the
entire method. /api/overview therefore raised UnboundLocalError before that
assignment. The route now uses gold_root.
The supplied repair script reproduces the deployed scope fix.
A copied reporting release was tested and selected with
/etc/systemd/system/recover-dashboard.service.d/zzzzzzzzz-reporting-repair.conf,
because earlier drop-ins were overridden by existing z-prefixed files.
Only recover-dashboard.service was restarted.
Deployment: /opt/recover-dashboard/releases/admin-reporting-20261204.
Backup: /root/tb2-reporting-repair-20261204T111729Z (discover the authoritative
path from /root/tb2-reporting-repair-latest if its timestamp differs).
Tests verify both route orders retain the correct root and DNS-rebinding
protection still rejects untrusted Host headers.
Actual existing connector trade_history calls returned reconciled_subset and
50 records for each BTCUSD and XAUTUSD. These retain their existing historical
coverage and attribution/funding limitations; no additional broker fills are
invented.

## Continuous QA
The engine's entry_qa.sqlite is an entry-attempt journal. gold_v2_mark_runtime
sets entry_scan only in the entry branch and records QA only when entry_scan is
true. The outstanding-episode management branch deliberately bypasses it.
The live status showed entry_receipt_missing_recovery_checked with no errors.
Changing trading behavior to force entry scans would violate this task.

A separate credential-free QA observer now calls only the existing public-data
research functions observe_mark and explain. It never imports a controller,
creates an order, loads broker credentials, or opens trading data.
The observer's filesystem sandbox explicitly blocks /var/lib/recover-trading
and the Admin credential directories. Its capability set is empty.
The active engine's --adaptive-entry flag was read as a boolean only; the
observer uses adaptive_entry=True to match the deployed rule evaluator.

Its separate database is /var/lib/tb2-gold-qa-observer/entry_qa.sqlite.
These are independent public-market QA observations, NOT new engine entry
attempts, fills, orders, or proof the trading engine took a signal.
The raw engine entry journal remains unchanged. Source-kind metadata is stored
in the QA database, status.json, sanitized snapshot detail and report JSON.
The existing connector's fixed response schema does not expose that metadata;
consumers must retain this provenance distinction.

The observer samples every 15 seconds and sanitizes each result. A 15-second
publisher keeps the live report inside the connector's 45-second freshness
window. The requested 60-second QA export timer remains enabled.
Failed observations do not receive synthetic replacement timestamps.
The observer stores the actual observation and source as-of times, prunes only
its own records older than one day, and outputs no credentials.

## Acceptance
- Dashboard regression: 2 tests passed.
- Existing exporter sanitization/oneshot acceptance: 2 tests passed.
- Public-data probe returned observed and matched the evaluator.
- gold_v2_qa_report returned fresh (approximately 16 seconds old).
- gold_v2_entry_journal returned observed (approximately 13 seconds old).
- Existing trade_history returned 50 records for both requested markets.
- Dashboard deployment receipt: job a020534f507243a182484cf40a2bfb5b
  passed regression, followed by final override deployment
  job 2c2edc9832c4461390c36f254ffdcf44. The immediate HTTP probe raced startup;
  subsequent real connector calls verified both routes.
- QA observer provisioning receipt: 2da5797d85c540e5b6d6fce0f0016ed5.
- Acceptance tests receipt: 7e81bdd2c60f4fd69712afb3d2bc79aa.
- Engine PIDs and start timestamps remain unchanged:
  BTC demo 3154961, Gold demo 3093193, Gold hybrid 1340983.
