# Admin and Gold QA repair — 2026-12-04

## Scope and backup
Target: tb2point0-515108 / us-central1-f / instance-20261118-085544.
Original signed connector revision: 51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b.
No signed connector archive, trading engine, strategy, order, position or risk configuration was changed.
Root-only backup: /root/tb2-admin-repair-20261204T104712Z.
It contains the prior Admin policy, host units, tunnel configuration and modified bootstrap files.
The prior Gold exporter/service and snapshot-parent ACL were also saved there.
No credential or persistent SSH key was created. Browser SSH used Google's expiring session key.

## Findings
1. Each socket-activated host worker has its own PrivateTmp directory.
   Shell plans seal cwd device/inode, so /tmp prepared in one worker differs
   from the next worker and from the host runner. The outer controller reduced
   the resulting denial to "release request failed".
   Fix: retain PrivateTmp and expose host /tmp and /var/tmp through fixed
   read-only bind mounts used only when they are actual mount points.
   Inode, identity, target, one-shot claims and authorization checks remain.
2. The host resource policy had no services provisioned. Register only
   recover-admin-v2-approval.service, tb2-root-admin.service,
   tb2-admin-tunnel.service and tb2-gold-qa-export.service for this repair.
3. A completed oneshot has MainPID=0 and inactive/dead even after success.
   Start receipts now require Result=success, ExecMainStatus=0, a new monotonic
   start timestamp and a matching completed invocation for oneshot units.
4. The old Gold exporter writes a summary to /var/lib/tb2-qa-report/report.json.
   The existing connector expects schema_version=1 and scans at
   /var/lib/tb2-admin/gold-v2-qa.json. A separate bounded sanitizer now exports
   only condition booleans and numeric/allowlisted entry-journal fields.
   The original summary exporter remains.
5. The source QA journal is stale: 5780 scans, latest finished=1796354529,
   2026-12-04 03:22:09 UTC (08:52:09 IST). Export creation timestamps are current;
   source observation timestamps are preserved. No synthetic scans were made.
6. Both trade_history calls fail independently in the dashboard:
   /opt/recover-dashboard/releases/gold-v2-rc1-merged/recover_trading/dashboard.py:296
   raises UnboundLocalError for root. The /api/gold-v2 branch assigns root
   locally, shadowing the enclosing overview root. This is a dashboard fault,
   not the Admin IPC fault. Dashboard deployment is outside the authorized
   Admin/QA-only deployment scope and was left untouched.

## Deployment mapping
- shell_runtime.py and host_operations.py -> /opt/recover-admin-v2/bootstrap/.
- systemd/recover-admin-host-cwd.conf ->
  /etc/systemd/system/recover-admin-host@.service.d/60-host-cwd.conf.
- gold_qa_sanitized_export.py -> /opt/tb2-admin/gold_qa_sanitized_export.py.
- publish_gold_qa.py -> /usr/local/sbin/tb2-publish-gold-qa (root-owned executable).
- systemd/tb2-gold-qa-sanitized.conf ->
  /etc/systemd/system/tb2-gold-qa-export.service.d/60-sanitized.conf.
- systemd/tb2-gold-qa-export.timer -> /etc/systemd/system/.
- /var/lib/tb2-admin/qa and snapshot gold-v2 directory:
  recovertrading:tb2-admin 2750; generated files 0640.
- Snapshot parent ACL grants tb2-admin traversal only, not parent listing.
- Published report is root:tb2-admin 0640, atomically replaced.
- systemctl daemon-reload; start QA exporter; enable --now QA timer.
  No trading service restart is needed or permitted.

## Acceptance evidence
- User shell, /tmp: job 5477b1eacefd40ee9ead02194e2ec33b, exit 0,
  completion_verified=true.
- Root shell, /tmp: job 3c1bc04646eb45308033c3da5a6a242b, exit 0,
  completion_verified=true.
- QA service start: request
  6e9eba4c40a8901be3d2d126ecc020f70a3b88033418fadc07f54cc398700197,
  status=succeeded, host_receipt_recorded=true, postcondition_verified=true.
- service_diagnostics returns bounded valid state through existing connector.
- QA report returns 240 real records and status=stale.
- Entry journal returns status=observed and original source ages.
- Export snapshot integrity_check=ok; only the sanitized scans table is present.
- Host cwd regression and exporter/oneshot acceptance tests exercise identity
  mapping, exclusion of arbitrary fields, unchanged source, original timestamps,
  and rejection of stale/failed oneshot receipts.
- Engine PIDs before and after: BTC demo 3154961, Gold demo 3093193,
  Gold hybrid 1340983; start timestamps unchanged.

## Remaining blockers
Fresh QA observations require diagnosis/repair of the upstream QA producer,
without changing the trading engines under this task's restrictions.
Trade-history recovery requires a separately scoped dashboard correction.
The repaired export timer alone cannot make stale source evidence fresh.
