# NexusTrade production deployment — 2026-12-05

## Bot summaries and visual hierarchy — December 6

Deployed frontend application `decb84ade211079b943833b8fd2d2d6091d60d67`, release `/opt/recover-dashboard/releases/nexus-decb84ade211079b943833b8fd2d2d6091d60d67`. Assets `index-BflZeYb_.js` and `index-k0UdGoIY.css`. The backend was copied unchanged from the previous dashboard release; no trading engine, authentication, maintenance worker or runtime unit source was changed. Unit/environment, previous release and engine baseline were backed up under `/root/nexustrade-hierarchy-backup-20261206` before the dashboard-only restart.

Overview now prioritizes two bot cards showing selected-period net closed results, separately labelled open-P&L snapshots with age, positions/orders, account value, process status and independently reported strategy condition. Data sources and timestamps are validated independently; unknown and stale values are withheld, never zero-filled. Running does not imply ready. Gold's existing market-data-unavailable condition and partial history are prominent. Detailed balance/protection and full closed-result reports are collapsed below the chart. Other pages use compact streaming market tickers. Both account results remain visible in comparison cards, with one detailed report selected at a time instead of stacking Gold below the entire BTC report.

The chart toolbar groups indicators in a menu. Trade rows align direction, closing time, duration, entry, fees and net; mobile rows retain a compact closing timestamp and expandable details. Exit price remains explicitly unavailable where the source lacks it. Amounts expose additional precision via keyboard-focus/hover and an expandable per-trade breakdown, with independent-rounding explanation. For the previously confusing BTC result, production now exposes gross -14.154000, fee impact -1.31268829 and net -15.46668829 USD. No rounding adjustment or synthetic profit was introduced. Price-change flashes occur only on actual changes and respect reduced motion.

Health places diagnostics/resources ahead of collapsed storage maintenance, separates process status from strategy condition and freshness, labels restart counts cumulative, and collapses expired cleanup plans. Opening maintenance during browser acceptance only read its prior receipt; no scan, confirmation or deletion was submitted.

Validation: 22 local JavaScript tests (6 readiness/source-isolation tests, 6 streaming tests, 10 profit tests), TypeScript/build, React CI, Python CI, dashboard date-range/scope CI and browser CI passed. Desktop and 390x844 mobile sample-data previews were inspected in dark/light themes without horizontal overflow. Authenticated production browser acceptance verified genuine bot values, both account navigation, precision expansion, indicator toggles, Health source/readiness and collapsed expired maintenance, with no console errors. The separate exchange integration workflow `47614280452` failed during its **public BTC market snapshot** stage; the preceding commentary incorrectly described this run as a wallet-stage failure. Production sanitized account/history/health endpoints and exchange WebSocket prices were independently verified.

Candidate preflight receipt `6f9c8774b3764f0cba60c325046d44a2` and deployment/API/PID acceptance `85781996320c4ff0ba7d1a42f1276e7f` are completion-verified, exit 0. Engine PIDs/start times remain unchanged: BTC 3678329, Gold 3673779, hybrid 3673783. Dashboard PID 3990304, automatic restarts 0, loopback port18766 only; temporary preflight stopped. Disk remains about20G available,32% used. Artifact SHA-256 `830e94306df97fae54cf015f52a8f59602c444cec73b6624ab836a99f86bbee2`, repository prerelease `dashboard-hierarchy-decb84a`. Rollback uses the backed-up prior release target and restarts only the dashboard.

## Exchange-pushed demo market prices — December 6

Deployed application `8d88576cc265319dbc691f03f796465e6f750b89` replaces five-second price polling with one shared browser WebSocket to the documented **demo public** endpoint `wss://socket-ind-pub.testnet.deltaex.org`. Only BTCUSD/XAUTUSD trades and MARK:BTCUSD/MARK:XAUTUSD mark prices are subscribed. No credentials, account identifiers, private subscriptions, orders or account messages are sent. The React CSP adds only this exact public demo socket; existing Access, exact-host validation, scripts policy and non-root loopback service remain in place.

Both market cards are visible above the main content on all monitoring pages. Mark prices update on exchange messages (the exchange publishes marks about every two seconds); trades update as executed. Marks and last trades remain distinct. Trade messages update the active candle without refitting the chart on each tick; a separately labelled amber line follows the live mark. Historical trade candles backfill every 60 seconds. Indicators use historical candles. No candles are fabricated across missing intervals. Stale, malformed, future-dated, wrong-market and out-of-order messages are rejected or withheld. Connection loss displays reconnecting and hides live values; bounded exponential retry, ping and cleanup are implemented. **Broker open P&L still uses a separately timestamped sanitized snapshot; it is not represented as streaming private-account P&L.**

Production browser observation verified BTC mark updates from 44,014.08 at 10:55:16 IST to 44,028.63 at 10:55:22, incoming last trades, advancing Gold mark timestamps, both top cards and the live mark line, with no console errors. An unchanged price with an advancing timestamp is a genuine unchanged demo mark, not a forced animation. Six streaming tests and ten profit tests pass; React build, Python, dashboard date-range/scope and browser CI passed. The separate authenticated demo integration workflow reported `AUTH_STAGE=wallet STATUS=DELTA_API_REJECTED_OR_UNAVAILABLE`; this is recorded rather than claiming all repository workflows are green. Public streaming and the production VM's sanitized read-only account/history endpoints were verified independently.

Backup: `/root/nexustrade-stream-backup-20261206` (unit, private environment, prior release and engine baseline). Artifact SHA-256 `cc7846a342200aea5d409b6dd8496617d9289c5216558c415a7f9b0dbd6e42e6`, repository prerelease `dashboard-stream-8d88576`. VM HTTP/security tests passed in receipt `beb0c90f17af4be2ae712b651cdc284f`; candidate preflight and dashboard-only switch `4a988cd0c4304c93801c760c60f31817`; final acceptance `6986d5a17dd043848c8f24e9c458eab2`, all completion-verified exit 0. Dashboard PID 3984055, automatic restarts 0, listening only on 127.0.0.1:18766. Temporary preflight stopped. Trading engine PID/start-time comparisons remained identical: BTC 3678329, Gold 3673779, hybrid 3673783. Disk remains 20G available, 31% used. Rollback points the dashboard symlink back to the prior release in the backup and restarts only `nexustrade-dashboard.service`.

## Disk expanded and profit dashboard deployed — December 6

The user authorized additional disk capacity. The existing balanced persistent boot disk `instance-20261118-085544` in `us-central1-f` was expanded from 10 to 30 GB through the authenticated GCP console. The GPT backup and partition layout were saved under `/root/boot-disk-expand-20261206` before partition changes. The root partition retained its starting sector, type, UUID and attributes; ext4 was expanded online. No reboot, engine restart, deletion or authentication change occurred. Final `df -h /`: 30G total, 8.7G used, **20G available, 31% used**. Resize receipt `af41fe14173b40c0bc3ceb4713d4412e` is completion-verified, exit 0. The storage blocker described in the historical section below is resolved.

Application `98ab40861cf375fd2879cee4b592fb7f5872a361` is now deployed at `/opt/recover-dashboard/releases/nexus-98ab40861cf375fd2879cee4b592fb7f5872a361`. Only compiled frontend assets and the sanitized dashboard export adapter were overlaid onto the prior dashboard backend. The previous release, service configuration, private environment file and engine baseline were backed up under `/root/nexustrade-profit-backup-20261206`. The unchanged persistent unit still runs non-root on `127.0.0.1:18766`; only the dashboard service was restarted. The temporary loopback preflight was stopped.

The dashboard-only artifact is published at the repository prerelease `dashboard-98ab408`; SHA-256 `d15151be32eeb42d8e12e2b263ae766a951b7c79c10bc651adf3f73a88424fce`. VM adapter and HTTP tests passed using the existing environment's unittest runner (`fdf5352c8a8b45b9a73b8555e8261a1d`, exit 0); pytest is not installed there. Preflight and production switch receipt `e97f79515fd24c3d8974e782297de16a` passed. Final acceptance `58d97948418b4ebfb991641506dd9afd` passed with real read-only exports, 13 BTC groups and 10 Gold groups, all gross-minus-fees checks matching. Gold remains partial and funding remains unreconciled. Invalid Host returned 403; trading POST probes returned 405. Dashboard PID 3979545, automatic restarts 0.

Authenticated production browser verification rendered the new profit equation, outcome statistics and real chart feed without console errors. Observed since-launch net-before-funding results at inspection were BTC +134.24 USD and Gold +14.74 USD (partial history), with current open P&L kept separate. These are changing source observations, not fixed or fully reconciled strategy returns. Engine PID/start-time comparison was identical before and after: BTC 3678329, Gold 3673779, hybrid 3673783. Rollback only requires restoring the prior dashboard symlink from `previous-release.txt` and restarting `nexustrade-dashboard.service`; the expanded disk remains in place.

## Profit accuracy and clearer outcomes — prepared December 6, NOT DEPLOYED

This candidate is prepared locally; it has **not** replaced the live dashboard. Read-only VM inspection (`67bca37418e14cbc9c4b0e5a627446c0`, verified exit 0) found **492 MB free, 95% used**. The user's deployment brief requires stopping when storage becomes critically low. No VM source, service, authentication, strategy, position or order was changed during this profit-clarity work. The last deployed application remains `34bc1a3d34689e2451a91e1a80f6599056f042c2` from the storage-button update below. The exact remaining deployment blocker is disk headroom; no cleanup or disk expansion was performed.

Source inspection confirmed the existing sanitized exporter supplies per-group gross P&L, fee cost and net-before-funding. Actual examples satisfied gross minus fees equals net. The new adapter passes these allowlisted fields, checks the cost equation with decimal arithmetic and a fixed sub-cent tolerance, withholds inconsistent/conflicting results, and excludes duplicate records. Fresh history and execution are no longer discarded solely because an independent wallet snapshot is unavailable. History is independently timestamp-gated; stale values remain unavailable.

The candidate changes selected-period profit to use **closing time in IST**, while still excluding entries before December 1, 2026, 00:00 IST. It separates gross closed P&L, fee/rebate impact, net closed P&L before funding, and current open-position P&L. Fees are already included in reported net and are never subtracted twice. Missing source amounts are not zero; missing/contradictory position detail does not become zero open P&L. Arithmetic matching is explicitly distinguished from full broker/wallet reconciliation. Gold remains visibly partial.

Visual changes include the gross/fee/net equation, explicit Win/Loss/Break-even/Unverified outcomes, signed gain/loss bars, daily closed results, a step curve of known cumulative closed results, recent outcome cards, outcome-filtered trade details, and a CSV containing gross/fees/net/source checks. Win rate explicitly uses wins divided by wins+losses+break-even; unknown results are excluded. Statistics cover the full date selection and list filters only affect the list/CSV. Trades now opens with profit and outcomes instead of repeated wallet cards. Profit figures update directly rather than animating through intermediate amounts; charts retain reduced-motion-aware transitions. Sub-cent values are not rounded into an apparent zero.

Local validation passed: 10 observed-result JavaScript tests, 7 export-adapter tests, 6 source-scope tests, TypeScript checking and a production React build. A local-only sample-data server was used to inspect desktop/mobile, light/dark, closing-date filters and unverified outcomes. Its persistent banner explicitly says SAMPLE NUMBERS / NOT CONNECTED TO YOUR VM. Those preview values are test fixtures, not claims about actual account profit. No trading-engine files were modified. New calculation tests were added to React CI. Production acceptance and deployment must wait until storage is restored to a safe level.

## Reviewed storage-maintenance button — December 6, 2026

Deployed application: `34bc1a3d34689e2451a91e1a80f6599056f042c2`, release `/opt/recover-dashboard/releases/nexus-34bc1a3d34689e2451a91e1a80f6599056f042c2`. React assets: `index-BCXvgTe6.js`, `index-Cr5GWBQY.css`. This supersedes the earlier release references below.

Health now includes **Optimize storage → Scan safe cleanup → review → explicit confirmation → receipt**. The user requested the button; production deletion was not requested or performed during acceptance. The authenticated browser scan returned receipt `c4a2bfdfccfa43c7951149255fe7a192`, status `ready`, 49 eligible files, **6,742,016 bytes** of allocated cache space, `execution_effect=none`. The confirmation checkbox remained unchecked and the final button disabled. Desktop/mobile review rendering, no horizontal overflow and no final-bundle console errors were verified.

The only production cleanup roots are `/root/.cache/pip` and `/var/cache/apt/archives` (apt candidates must end in `.deb`). Files must be root-owned, regular, single-linked, and unchanged for at least seven days. Symlinked paths, writable/untrusted directory chains, recent files, changed identities, expired plans and duplicate execution are rejected. No installed dependencies, databases, trading histories, orders, logs, releases or backups are cleanup targets. Plans expire after ten minutes and are durably consumed before any unlink. Receipts distinguish estimated allocation, removed allocation and measured free space; other VM activity can change free space independently.

The existing generic Admin cache profile was only about 4 KB and did not provide useful package-cache cleanup. A separate fixed-purpose local worker was provisioned on the existing VM; no connector or SSH key was created. It has no shell execution, networking or arbitrary path/action input. `/etc/systemd/system/nexustrade-storage-worker.path` watches the private request directory and starts its hardened oneshot service. `ProtectSystem=strict`, `ProtectHome=tmpfs`, an explicit bind of the pip cache, fixed writable cache/request paths, inaccessible engine/admin private data paths, MemoryMax 96M, CPUQuota 20%, TasksMax 8 and a 90-second timeout constrain it.

The dashboard remains non-root. Only its request directory is writable; private plans/configuration and root-owned receipts are not writable by it. POST exceptions are limited to `/api/storage-cleanup/scan` and `/api/storage-cleanup/execute`, and require the configured owner identity forwarded by existing Cloudflare Access, exact production Origin and a per-dashboard-process CSRF nonce. Public traffic continues through unchanged Cloudflare Access and the loopback origin. All trading and legacy mutation routes remain disabled. The monitoring badge was updated to reflect the explicitly authorized non-trading maintenance capability. Existing Admin authentication and operation handlers were not modified.

VM tests passed: 6 storage tests (fixture-only deletion, old/fresh eligibility, path/hardlink safety, owner/Origin/nonce checks, drift/expiry and durable replay rejection) and 9 launcher/HTTP tests. [Python CI](https://github.com/mkraja826/Tradebot2.0/actions/runs/47599582927), [React CI](https://github.com/mkraja826/Tradebot2.0/actions/runs/47599582947), and [dashboard/scope CI](https://github.com/mkraja826/Tradebot2.0/actions/runs/47599582901) passed at the deployed application SHA.

Actual successful host receipts: `156706aa57114ff69bc6e53067d37801` (tests, scoped worker provisioning, candidate preflight and deployment); `9d6ebcb714c5473ca9c70ad45012ff93` (worker success and scan-only receipt); `8fd9f2c125fe404884229471be5cca1d` (final host/mutation checks, untouched production plans and unchanged engine PIDs). Engine PIDs remain BTC 3678329, Gold 3673779 and Gold hybrid 3673783. The Health page observed roughly 586 MB available and 94.1% used during browser acceptance; only about 6 MB was eligible under this safe policy. The button cannot resolve growth elsewhere on the disk. Two bounded dashboard error entries were traced to one client `BrokenPipeError` during browser navigation, not a cleanup failure.

Package SHA-256: `4515b2e4a80d377c2472a0129c7d628fcfc3c9d2129701f0af604986599ad9e8`. Dashboard unit/environment, previous release target and engine baseline were backed up under `/root/nexustrade-storage-backup-*` before modifications. The worker is installed at `/opt/recover-dashboard/monitoring/nexustrade_storage_worker.py`; private maintenance state is `/var/lib/nexustrade-maintenance`.

Rollback: stop/disable only `nexustrade-storage-worker.path`, stop its oneshot worker if necessary, restore the backed-up dashboard unit/environment, point `nexustrade-current` back to `/opt/recover-dashboard/releases/nexus-c869780d95d82d5c222bd15a66ed6c856768aaad`, daemon-reload and restart only `nexustrade-dashboard.service`. Keep receipts/plans/configuration for inspection. No engine or Cloudflare change is needed.

## Live chart and dedicated Health page — latest update

Deployed application source: `c869780d95d82d5c222bd15a66ed6c856768aaad`; backend and monitoring exporter source: `079cacd7e6ca6977c79501d92cc19725e4c750fc`. Active release: `/opt/recover-dashboard/releases/nexus-c869780d95d82d5c222bd15a66ed6c856768aaad`. This supersedes the release paths in earlier sections.

The live chart now appears first on Overview, with a prominent price, fresh-quote badge and timestamp. The existing Markets navigation is labelled **Live chart**. BTCUSD and XAUTUSD continue to use the existing read-only chart feed; the client polls every five seconds. Quotes older than 30 seconds are withheld. Candlestick timeframe and quote refresh cadence are labelled separately.

**Health** is a separate page with VM storage/memory usage, uptime, one-minute load (explicitly not CPU percentage), eight fixed service states, cumulative automatic restart counters, data freshness, bounded error/warning counts and fixed error categories. It directly checks both BTC and Gold chart endpoints every 15 seconds, distinguishing live quotes, candles-only data, and feed failures. It has no date/account filters because VM measurements are current and system-wide. Running process status is explicitly distinguished from strategy readiness. Successful scheduled oneshot exporters are labelled scheduled rather than failed.

The new root-owned exporter only runs fixed `systemctl show`, bounded `journalctl`, and OS resource reads. It publishes an atomic sanitized `/var/lib/recover-dashboard-current/health.json` (root:recovertrading, 0640). Raw logs, process arguments, environment values and credentials are never published. The dashboard reads through an allowlisted adapter at GET `/api/system-health`; POST remains 405 and arbitrary hosts remain 403. Missing/stale snapshots (over 130 seconds) become unavailable, not healthy. Logs cover at most 200 entries per service in the last ten minutes; zero observed errors is not proof of no errors elsewhere.

Installed `/opt/recover-dashboard/monitoring/nexustrade_health_export.py`, `/etc/systemd/system/nexustrade-health-export.service`, and its enabled/active timer. Refresh cadence is 60 seconds; the Health client polls every 15 seconds. The exporter is a hardened oneshot with no network address family other than AF_UNIX, a read-write exception only for the export directory, MemoryMax 96M, CPUQuota 20% and TasksMax 16. Observed peak memory was 8,957,952 bytes and one execution consumed approximately 0.46 CPU seconds. Trading units and their configuration were untouched.

Pre-change backup: `/root/nexustrade-health-backup-20261205T175142Z` (previous release, dashboard unit/environment and engine PID/start-time baseline). Main package SHA-256: `67f2255aff635ecb19f4547412852fa1c84d6d2428aa23e5f685975d33625c83`; final frontend SHA-256: `1bb5298e37cc8c2b97995bd4d0bcfcbb10153e8c407b8b2a1dc9f1d2cbc7fa85`.

Actual authenticated browser checks verified chart-first Overview, BTC/Gold live prices and timestamps, the dedicated Health page, all eight monitored services, storage/memory gauges, bot and wallet freshness, both live-feed badges, mobile 390x844, desktop 1440x1000, dark/light modes, no horizontal overflow and no errors from the final bundle `index-cKhfg-qe.js`. A brief market-feed failure was observed and subsequently recovered; unavailable quotes were visibly withheld. Direct feed checks were added to Health so process availability cannot mask that failure. Final Health displayed both live quotes; storage was about 90% used (roughly 983 MB available), and Gold's existing `market_data_unavailable` diagnostic was honestly shown in Needs attention. No engine repairs or disk changes were attempted.

Health sanitization/freshness tests: 3 passed locally and on VM. Launcher/HTTP tests: 8 passed on VM, including the sanitized GET endpoint, POST rejection and absence of health routes from mock mode. Scope tests: 6 passed. CI: [React at final application SHA](https://github.com/mkraja826/Tradebot2.0/actions/runs/47551464130), [Python at final application SHA](https://github.com/mkraja826/Tradebot2.0/actions/runs/47551464217), [dashboard/date-range/scope after backend changes](https://github.com/mkraja826/Tradebot2.0/actions/runs/47550494960) all succeeded.

Verified successful execution receipts: `6627af29a585450fb7ff8434f2c1b07a` (health tests, exporter installation, candidate preflight and production switch); `11a1f42536c64c4abc313e7ae6f784cf` (automatic timer refresh, live chart APIs, host/mutation security and unchanged engine PIDs); `aee661b37fcc4136a740c34ce2a54659` (final feed-badge frontend); `151de4ad12284fd0af8b879887f8bd35` (final acceptance after the last dashboard restart). The engine PIDs still match 3678329, 3673779 and 3673783.

Changed files for this update: `dashboard-next/src/SystemHealth.tsx`, `TradingChart.tsx`, `main.tsx`, `styles.css`; `src/tradebot/dashboard_health_adapter.py`, `dashboard.py`, `dashboard_chart_adapter.py`, `nexus_staging.py`; `ops/nexustrade_health_export.py`, `nexustrade-health-export.service.in`, `nexustrade-health-export.timer.in`; `tests/test_dashboard_health.py`, `test_nexus_staging_launcher.py`; explicit source-scope allowlist and this report.

To revert just this update through the existing Admin root connector, disable/stop **only** `nexustrade-health-export.timer`, set `/opt/recover-dashboard/nexustrade-current` back to `/opt/recover-dashboard/releases/nexus-bf63e171aacb105defa3dc16d3b3a0adb88c560b`, and restart **only** `nexustrade-dashboard.service`. Keep the snapshot, monitoring files and backup for inspection. No engine service or Cloudflare change is needed.

## Visual clarity update — later on December 5

At the user's request, the deployed frontend is now `bf63e171aacb105defa3dc16d3b3a0adb88c560b`, with the backend preserved from `33fc83f0c8648fd25f13c3ef3f99129551ea7b8f`. Active release: `/opt/recover-dashboard/releases/nexus-bf63e171aacb105defa3dc16d3b3a0adb88c560b`. This supersedes the application release path below; earlier acceptance evidence remains historical.

The overview now explains balances, trade results and markets in order. Added account-value share and win/loss donut charts, animated currency/count/percentage statistics, win rate, average known result, best/worst groups, cumulative results and daily bars. Technical account details and trade lists are expandable; Health retains expanded source details. Partial history and unreconciled results remain labelled. No backend formulas, source permissions, authentication, engine services or trading settings changed. Charts and counters respect the browser's reduced-motion preference.

Authenticated production browser verification observed both outcome donuts and account balance donut, correct account/date filtering, the final compiled asset `index-DF-GvgWM.js`, desktop 1440x1000 and mobile 390x844 layouts, dark/light themes, existing market candles, page navigation and no errors from the new bundle. Mobile charts fit after their responsive resize completes. Example live BTC observations were 7 winning and 3 losing groups, 70% win rate; Gold's Today filter correctly reduced to 1 winning and 1 losing group, 50% win rate and a negative observed result. These are changing source observations, not fixed application values. Values animate briefly toward the current target when filters or data change.

React build and Python CI passed at the deployed frontend SHA: [React](https://github.com/mkraja826/Tradebot2.0/actions/runs/47546956960), [Python](https://github.com/mkraja826/Tradebot2.0/actions/runs/47546957005). Source changes are limited to `dashboard-next/src/EngineMonitor.tsx`, `ObservedPerformance.tsx`, `main.tsx`, `styles.css`, and this report. Artifact SHA-256: `55a8810f44024e13fb85e46a6c82f8dedfe66c6f16ca64d31a9666a0894aeba6`.

Before deployment, a backup of the current release target, dashboard configuration and engine PID/start-time baseline was saved at `/root/nexustrade-visual-backup-20261205T171653Z`. The candidate passed loopback preflight on 18868 before the production dashboard restart; the temporary preview service was then stopped. Deployment receipt `3c4d57f171004f149d92975303b5f1f8` and final API/security/engine check receipt `d21bd20d4704414bbaf82caa6df9b77b` are verified successful host executions. The three engine PIDs still match the table below. To revert just this visual update, point `/opt/recover-dashboard/nexustrade-current` back to `/opt/recover-dashboard/releases/nexus-33fc83f0c8648fd25f13c3ef3f99129551ea7b8f` and restart **only** `nexustrade-dashboard.service`.

## Result

The existing React dashboard replaced the old dashboard at https://tradingbot.micirql.com. Authenticated in-app browser verification reached the new React release and real read-only exports. All five primary pages were exercised. No trading engine was modified or restarted.

Application source: `33fc83f0c8648fd25f13c3ef3f99129551ea7b8f` on `feature/nexustrade-dashboard-v1-20261205`. Frontend assets are unchanged from `63edc786af2806b12f1d5753f3f9de8c3131dc60`. This report is committed separately from the deployed application.

## Issues found and fixed

- Production hostname was rejected by the candidate's host validator. Added exact production-host configuration while preserving rejection of arbitrary hosts and loopback-only binding.
- Cloudflare already routed the dashboard hostname to localhost:18766 with origin Host `127.0.0.1:18766`. Preserved that route and all Access policies; switched the dashboard service at the existing origin port. Cloudflared PID 16028 and remotely managed configuration version 10 remained unchanged.
- Candidate was temporary. Installed an enabled persistent non-root systemd unit with read-only export access, restart-on-failure, CPU/memory/task limits, restricted filesystem access and bounded journal logging.
- Export-mode performance returned a placeholder rather than the actual available observations. Both overview and performance now expose the existing sanitized export contract, with account isolation, inception/freshness checks, and explicit observed-history limitations.
- Added allowlisted position, protective-leg, account fee/funding posting and timestamp fields. Missing values remain unavailable. Account-wide cash flow is explicitly distinguished from strategy P&L.
- Chart adapter now rejects symbol mismatches, stale/future candles, duplicates and invalid numeric data. Both account charts use the existing market feed.
- Browser acceptance found an uncaught lightweight-charts `removeSeries` error when leaving Overview: chart disposal preceded series cleanup. Cleanup now skips series removal after its chart has been disposed. Navigation and theme changes were retested successfully.
- Corrected replacement characters in exporter labels and improved small-screen metric wrapping.
- Updated the explicit dashboard source-path allowlist. The systemd source is a `.service.in` template, preserving the guard's refusal to authorize actual runtime service files automatically.
- Final connector checks found that replacing the dashboard had removed the existing `/api/current-execution` route used by the read-only analytics connector. Restored that contract from allowlisted sanitized history, independently checked for freshness and December inception. Both existing trade-history operations now return genuine episodes. No connector changes were required.

## Runtime configuration and rollback assets

- Project: `tb2point0-515108`; zone: `us-central1-f`; VM: `instance-20261118-085544`.
- Unit: `/etc/systemd/system/nexustrade-dashboard.service`, enabled and active.
- Final restart PID: **3739010**; automatic failure restarts: **0**; observed memory immediately after restart: **61,313,024 bytes**.
- Binding: `127.0.0.1:18766`; candidate port 18868 is no longer listening.
- Environment: `/etc/nexustrade-dashboard.env`, root-owned mode 0600, `NEXUS_PORT=18766`.
- Active symlink: `/opt/recover-dashboard/nexustrade-current`.
- Active release: `/opt/recover-dashboard/releases/nexus-33fc83f0c8648fd25f13c3ef3f99129551ea7b8f`.
- React assets: `index-CFJbIjCh.js` and `index-DNuDqvnj.css`.
- Existing installed candidate Python environment reused at `/opt/recover-dashboard/releases/nexus-55b32166032f6dca5d335f4d23e45cb1b127351b/venv`. Frontend builds ran locally, not on the VM.
- Service account: `recovertrading`; MemoryMax 384M, CPUQuota 50%, TasksMax 64, Restart on-failure, journal rate limit 100 messages/30 seconds. No broker credentials supplied to this service.
- Read-only data: `/var/lib/recover-dashboard-current/current.json` and `wallet.json`; existing chart feed port 8765. Engine/admin private paths are inaccessible to the dashboard unit.
- Pre-change backup: `/root/nexustrade-backup-20261205T155002Z` (also referenced by `/root/nexustrade-backup-latest`). Old unit/configuration and engine baseline retained.
- Old dashboard files retained at `/opt/recover-dashboard/releases/current-execution-20261205`; `recover-dashboard.service` is stopped/disabled. No trading databases or history were deleted.
- Original uploaded archives and previous dashboard releases retained. Final frontend transfer SHA-256: `74a9d8d1d9557d2efba887f654e9c387b500aeebec94b6c21dc1882664db2da5`.
- Final backend compatibility transfer SHA-256: `27f066c038e0db4ca9299bf7f502afbc03075be43ae384e0fadac2b28bbd801c`.

## Acceptance evidence

Authenticated browser checks observed the actual public React asset, separate BTC/Gold balances, history, timestamps, protection information, and both market charts. Tested Overview, Markets, Trades, Analytics, Health; BTC/Gold filters; Today, 7-day, 30-day and Custom; Candles/Line and EMA controls; timeframe change; light/dark theme. Custom dates are normalized to an ordered effective range and the effective dates are displayed. All ranges are bounded by the December 1 inception. Tested desktop 1440x900 and mobile 390x844; no horizontal page overflow. Viewport override was reset afterwards.

No new console errors/warnings occurred after the chart-disposal repair. Earlier captured errors explicitly reference the superseded `index-p2RcBMWh.js` bundle, not the final asset. Gold line-chart quote timestamps advanced during observation; BTC candlesticks and live quote timestamps rendered on the final release.

Runtime API checks established:

- Both `/api/isolated/overview` and `/api/isolated/performance`: HTTP 200, `existing_dashboard_exports`, `is_mock=false`, `stale=false`, inception `1796063400`, complete strategy P&L null. At the recorded check current export age was 15 seconds and wallet export age 270 seconds (limits 110/420 seconds).
- BTCUSD and XAUTUSD each returned 150 valid 5-minute candles, current quotes and latest-candle timestamps.
- Exact production Host and configured loopback Host accepted; arbitrary `untrusted.example` returned 403.
- POST to `/api/fire`, `/api/isolated/performance`, and a legacy plugin FIRE path returned 405.
- Unauthenticated public HTTP request returned 403. A browser without a session previously reached Cloudflare Access login; the authorized existing session reached the new dashboard. No policies, tunnel credentials or authentication mechanisms were altered.
- Explicit dashboard-only restart of the final compatibility release changed PID 3738390 to 3739010, then returned the final React asset and fresh history/overview/performance successfully. All trading PIDs remained unchanged. Authenticated public browser reload also succeeded afterwards without errors from the final bundle.
- Existing trade-history connector calls returned `observed_closed_position_results`: BTC 9 episodes (`history_complete=true`), Gold 10 (`history_complete=false`), start `1796063400`, generation `1796488853`, `execution_effect=none`.
- Gold QA report returned `fresh` twice, with advancing latest scan timestamps `1796488498` to `1796488907`; latest age 23.4 seconds, 240 observed scans. Entry journal returned `observed`, latest finished `1796488919`, `matches_engine=true`. Sanitized files are mode 0640, owner `recovertrading`, group `tb2-admin`. The existing QA timer is enabled/active with `OnUnitActiveSec=60s`, `AccuracySec=1s`; the oneshot exporter last exited 0, Result success. Its inactive state between scheduled runs is normal. Admin service diagnostics read 28 journal lines and reported zero error/exception/failed/timeout/disk-full counts over five minutes. These QA components were already configured when this resumed verification inspected them; no additional QA mutation was necessary.

Existing Admin connector revision `51e9894dca9282e8ba81e1cfe1bbaa6e2948fd9b` was used throughout; no new connector or persistent SSH key was created. Durable execution receipts below all report `completion_verified=true` and exit code 0:

| Check | Shell job receipt |
| --- | --- |
| Original production origin switch | `16fcc3dd47094ac9bdba35543319f682` |
| Corrected final release and artifact checksum | `b8aeca66f7384a039121f2c1faf590e6` |
| Fresh APIs, chart feeds, hosts, mutations, unchanged engine PIDs, tunnel and disk | `37a4392ed48f41fc939779602cb72abd` |
| Explicit dashboard restart and engine PID assertions | `4292429a91eb4c9ba0a533b814d14522` |
| Harmless user shell marker and UID 986 | `ac9efa74a20245e2b71aeb3185c666a0` |
| Trade-history compatibility deployment, 7 launcher and 3 export tests | `d1b755e5e7564825b4f402eb29e02c7a` |
| Final compatibility restart, fresh history/APIs, engines, QA timer and permissions | `ee22d1d4261c4613be7954e48aeefc44` |

Root-shell execution is demonstrated by the verified deployment, API and restart receipts. User-shell marker returned `HARMLESS_USER_SHELL_OK`. These are actual host execution receipts, not prepare-only acknowledgements.

## Engine safety and storage

| Engine service | Before and after PID | Unchanged process start (UTC) |
| --- | --- | --- |
| recover-btc-v3-demo.service | 3678329 | 2026-12-05 13:09:54 |
| recover-gold-v2-mark-demo.service | 3673779 | 2026-12-05 12:52:58 |
| recover-gold-v2-mark-hybrid.service | 3673783 | 2026-12-05 12:53:00 |

Final restart check: root filesystem 9.7G total, 8.1G used, **1.1G available (89%)**. Checks fluctuated between 1.1G and 1.2G available. Storage remains constrained; no expansion or database/history deletion was performed. No strategies, positions, orders, leverage, stop-loss/take-profit logic or risk settings were changed.

## Tests and changed files

- [React build at deployed application SHA](https://github.com/mkraja826/Tradebot2.0/actions/runs/47543287840): success.
- [Python CI at deployed application SHA](https://github.com/mkraja826/Tradebot2.0/actions/runs/47543287879): success.
- [Dashboard/date-range/scope CI at deployed application SHA](https://github.com/mkraja826/Tradebot2.0/actions/runs/47543287798): success.
- Local date-range/calculation tests: 12 passed. Export adapter tests: 2 passed. Scope guard tests: 6 passed. VM launcher tests: 7 passed; VM export adapter tests: 2 passed (receipt `b8635377627e4b778c22045de643b88a`). Local TypeScript/React production build passed.
- Initial CI detected the missing explicit allowlist entries and the actual `.service` extension policy; both were corrected before deployment completion. Nonfatal Vite bundle-size and framer-motion directive warnings remain.

Files changed relative to the uploaded application baseline:

`.gitignore`; `dashboard-next/src/EngineMonitor.tsx`; `ObservedPerformance.tsx`; `TradingChart.tsx`; `styles.css`; `ops/nexustrade-dashboard.service.in`; `scripts/check_nexustrade_release_scope.py`; `src/tradebot/dashboard.py`; `dashboard_chart_adapter.py`; `dashboard_export_adapter.py`; `nexus_staging.py`; `tests/test_dashboard_export_adapter.py`; `tests/test_nexus_staging_launcher.py`; this report.

## Honest limitations

- Gold history is partial. The observed subset is not fully reconciled broker strategy performance. Earlier experimental/carry-in episodes are excluded using entry time and the December 1, 00:00 IST inception.
- Opening strategy equity, complete strategy P&L, strategy-attributed funding and complete broker reconciliation remain unavailable. Account-wide fee/funding postings are labelled separately. Unavailable P&L and fees are never replaced with zero.
- The source does not supply a per-account wallet observation timestamp, so the UI reports that timestamp unavailable; export-generation timestamps still govern freshness.
- BTC execution observations can become unavailable independently of the fresh wallet/export envelope. At the final API check BTC was `wallet_observed`; the UI displayed unavailable position/order fields rather than pretending the account was flat. Earlier genuine BTC execution and nine observed episodes were verified. Gold ten observed episodes were verified, with the partial-history label.
- Gold's source journal reported `market_data_unavailable` during checks despite chart-feed availability. That engine diagnostic is surfaced honestly; changing the engine is outside this dashboard deployment.
- Reported protective orders do not guarantee execution. Unsupported mark/unrealized P&L fields, quantities and reduce-only flags remain unavailable/unknown.
- Volume/VWAP remain explicitly unavailable without a verified volume feed.
- The existing Gold QA and journal paths are verified working; their scan cadence metadata (15 seconds) describes engine scans, while the sanitized export timer refreshes every 60 seconds. These are different intervals.

## Rollback

Run through the existing authorized Admin root shell. No Cloudflare route changes are needed because the old dashboard uses the same origin port:

```bash
systemctl disable --now nexustrade-dashboard.service
systemctl enable --now recover-dashboard.service
curl -fsS -H 'Host: 127.0.0.1:18766' http://127.0.0.1:18766/ >/dev/null
systemctl is-active recover-dashboard.service
```

To return to the new dashboard after inspection:

```bash
systemctl disable --now recover-dashboard.service
systemctl enable --now nexustrade-dashboard.service
```

Neither procedure restarts any trading engine. Verify engine PIDs against the table above and use the existing authenticated public browser for the final check.
