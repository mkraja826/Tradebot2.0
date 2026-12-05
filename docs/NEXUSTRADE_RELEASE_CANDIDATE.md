# NexusTrade AI dashboard — isolated release candidate checklist

**Status:** An isolated **mock-only** staging service is running on the VM;
the candidate is **NOT deployed to production**, and real broker reconciliation
has not been authorized or commissioned in the staging process. Existing
dashboard and BTC/Gold engines have not been restarted or changed.

## Source boundary and acceptance

- Dashboard base: `recover/dashboard-react-redesign`.
- Working source: `feature/nexustrade-dashboard-v1-20261205`.
- A release operator must resolve and pin the **exact branch commit SHA**
  before installation. Do not substitute a moving branch name at deploy time.
- CI runs `scripts/check_nexustrade_release_scope.py` against that base,
  allowing only the explicit reviewed dashboard, read-only financial data,
  documentation, unit/browser test and CI files. **No BTC/Gold engine,
  execution, risk, broker client, credentials, service unit, deployment
  scripts or restart changes are within this release scope.**
- The release scope check is a *source-file guard*, not proof of read-only
  broker identity or runtime isolation. Both need independent verification.
- This development branch includes a small fix to a flaky **test-only**
  equity monitor privacy assertion; no monitor implementation was changed.

## Actual VM routing findings (read-only, 5 December 2026)

- `recover-dashboard.service` was observed running with candidate local
  port `18766` (as named in its command line).
- `GET http://127.0.0.1:18766/` returned HTTP 200.
- Local `/api/isolated/performance`, `/api/isolated/overview`,
  `/performance.js`, `/nexus-date-ranges.js` and `/workspace.css`
  each returned HTTP 404.
- The public `/api/isolated/performance` returned HTML instead of JSON.
- Therefore the running service is **not proven** to be the proposed
  dashboard version; the production reporting release gate remains **BLOCKED**.

## CI-only isolated staging smoke test (implemented)

The dashboard branch includes a `create_handler(..., read_only=True)`
option that always rejects POST before any legacy FIRE action handler.
This is opt-in; the existing dashboard invocation remains unchanged.

`tests/test_nexus_staging_preview.py` starts an ephemeral server on
`127.0.0.1` with **synthetic, deliberately unavailable** BTC and Gold
account reports. It checks:

- Static frontend assets and `/api/isolated/overview` can be served.
- `/api/isolated/performance` passes the read-only *schema* release
  probe while clearly reporting that historical financial evidence is
  unavailable, not silently inventing balances or profits.
- All existing legacy FIRE POST endpoints, including plugin equivalents,
  return HTTP 405 before controller dispatch.

This tests HTTP routing and safe read-only behavior in CI. It is **not**
a live staging deployment, does not create/validate child broker
credentials, and does not prove the VM is running this branch.
A future actual staging runner must explicitly invoke
`create_handler(..., read_only=True)` with isolated data and maintain
the separate deployment/reconciliation gates below.

## Dedicated staging launcher (prepared, NOT deployed)

The dashboard branch now provides the standalone
`python -m tradebot.nexus_staging --port 18867` launcher.

- Binds only to **127.0.0.1** on a separate staging port; the known
  production ports 8765 and 18766–18769 are explicitly rejected.
- Uses **mock-only mode by default**, even when broker environment
  variables happen to exist; no credential readers or FIRE controllers
  are constructed. The mock API clearly withholds all financial totals.
- Serves static assets and only the two isolated read-only account
  endpoints. All legacy GET trading/replay/parent routes return 404,
  while every POST returns HTTP 405 before execution dispatch.
- Real child-account read-only observation is **not enabled by default**:
  it requires both `--broker-readonly --ack-demo-readonly` and explicitly
  supplied isolated data/credential directories, plus separate staging
  authorization. Both BTC and Gold child readers use
  `allow_orders=False` under existing isolated account verification.
- `--check-only` validates settings without constructing account
  readers, opening a socket, or touching the VM.
- `tests/test_nexus_staging_launcher.py` and the staging HTTP
  fixture are executed in GitHub Actions with synthetic data and no
  broker credentials.

**Known limitation:** restricting legacy GET routes can make
market-chart and parent-dashboard widgets unavailable in this isolated
smoke-test mode. This is intentional until read-only chart data is
independently commissioned; mock staging is not a completed UI demo or
a production-ready financial dashboard.

## Authorized VM mock staging observation — 5 December 2026

- Explicit owner approval was provided to launch isolated staging.
- VM staging source is pinned to commit
  `a5aacc10331259b4f8289589e48f1e35fc3d4d6a`; later code fixes
  on the development branch do **not** automatically update this process.
- The live staging transient unit is `nexustrade-staging-20261205.service`,
  running as **recover-shell** with restricted, group-readable staging files.
  Staging binds only to **127.0.0.1:18867**, with no public proxy route.
- Port 18767 belongs to `recover-enrollment.service`, 18768 to
  `recover-admin-v2-approval.service`, and 18769 to
  `recover-btc-v3-approval.service`. These were preserved. The source
  launcher default and protected-port list have been corrected for
  future releases.
- In actual local VM HTTP checks, `/`, `/performance.js`,
  `/nexus-date-ranges.js`, `/workspace.css`,
  `/api/isolated/overview`, and `/api/isolated/performance`
  returned **HTTP 200**.
- Legacy `GET /api/fire` and `GET /api/chart-desk` returned **404**.
  `POST /api/fire`, `POST /api/fire-preview`, and even
  `POST /api/isolated/performance` returned **405**.
- Both account records were explicitly **unavailable**, and the report
  was marked `is_mock=true` and `stale=true`. **No live broker data
  was collected or signed financial total verified**.
- The production dashboard PID **3424058**, BTC demo PID **3329243**,
  and Gold demo PID **3351979** were unchanged before and after launch.
- Existing dashboard process environment did not contain parent Delta
  demo API key/secret variables in the inspected snapshot. Provisioning
  new isolated read-only broker identities without copying or exposing
  trading-service credentials remains a separate acceptance gate.

**Outcome: VM mock staging and HTTP isolation smoke checks passed; live
signed BTC/Gold accounting and production release remain blocked.**

## Dashboard-only staged acceptance process (not yet authorized)

1. Confirm exact reviewed SHA and all CI checks. Capture the deployed
   dashboard service/source revision, the port binding, and the reverse
   proxy route **without revealing secrets**.
2. Require a separate, isolated **dashboard-only** candidate process on a
   different loopback port; it must not replace the existing dashboard or
   start any trading workers. It must reject non-GET API methods.
3. Confirm that any broker client used by the candidate has
   `allow_orders=False`, `DEMO_API`, verified independent BTC and Gold
   child identities, and no main-account performance aggregation. Do not
   expose child API keys, order IDs or raw sensitive records through
   dashboard routes. Never reuse shell root permission as a dashboard
   requirement.
4. Verify static assets load without 404. Probe
   `GET /api/isolated/performance` using the exact candidate origin;
   require JSON, fresh signed data, both isolated accounts and accurate
   2026-12-01 00:00 IST provenance.
5. Run `python scripts/verify_nexustrade_dashboard_endpoint.py
   --base-url http://127.0.0.1:<candidate-port>` from a controlled
   environment. It prints metadata/status only, never balances or
   credentials. It does **not** by itself verify full strategy P&L.
6. Independently reconcile BTC and Gold raw signed broker windows,
   funding and historical receipt completeness. Handle carry-in positions
   and missing Gold history explicitly; **do not** promote cash flow to
   fully verified strategy P&L.
7. Check mobile layouts, authentication, service-health behavior,
   rollback revision and isolated account-routing. Ensure both existing
   trading engines retain their prior process IDs/configurations/positions.
8. **Only after explicit separate deployment approval**, promote a
   tested dashboard build and run the same probes again against public
   authenticated routing. Record the exact revision and rollback route.

## Release blockers

- Existing deployed dashboard API and assets are 404 or HTML, not the
  candidate's signed JSON contract.
- No candidate dashboard server with authenticated BTC/Gold child data is
  currently commissioned or verified.
- Real signed dashboard API figures have not been independently
  reconciled against both isolated demo accounts; the connected
  performance tool is a separate, not proven equivalent, evidence source.
- Gold closed-history coverage is incomplete, and BTC close-time results
  include a pre-December carry-in experiment.
- Historical reporting is currently bounded at 30 days and by receipt
  collection limits; not a basis for indefinite complete P&L claims.

## No-change guarantees for this stage

Do not alter/merge/deploy BTC V3.1 or Gold V2, systemd units, VM files,
firewall/proxy rules, secrets, exchange account settings, order handlers,
risk gates or broker configurations. This checklist and its CI checks
only **prepare** a future dashboard release review.


## Actual VM staging verification — 5 December 2026

An existing isolated staging service was observed and verified during the
approved VM checks; do **not** start a second copy on the same port.

- Unit: `nexustrade-staging-20261205.service`
- Bound only to `127.0.0.1:18867`, running as unprivileged
  `recover-shell` under commit
  `a5aacc10331259b4f8289589e48f1e35fc3d4d6a`.
- `GET /`, `/performance.js`, `/nexus-date-ranges.js`,
  `/api/isolated/overview`, and `/api/isolated/performance` return
  **HTTP 200**; the financial endpoint returns JSON.
- The financial report correctly declares `is_mock=true`, `stale=true`;
  BTC and Gold statuses are `unavailable`, and neither signed history
  nor wallet profitability is claimed. No real account figures were
  collected through this endpoint.
- `GET /api/fire` and `GET /api/chart-desk` return HTTP 404.
  Legacy BTC/Gold FIRE POST requests return HTTP 405.
- The redacted release probe reports **release_gate_blocked:
  /api/isolated/performance evidence is stale**. This is the correct
  outcome for mock staging, not a test failure or permission to release.
- Existing production dashboard and frozen trading engines remained
  active with unchanged checked PIDs: dashboard 3424058,
  BTC V3.1 3329243, Gold V2 demo 3351979.
- Live BTC/Gold private data directories exist but are owned by a
  separate restricted account. The staging user has not been granted
  access; usable signed parent and child demo identity provisioning
  has **not** been established. No secrets, credentials, file
  permissions, execution configurations, or engine services were
  changed to bypass these boundaries.
- The staging port is loopback-only and has no separately verified
  authenticated public preview URL.

**Updated gate:** Synthetic staging HTTP routing and read-only security
checks are complete; **signed account-by-account broker verification
remains blocked** until secure, separately reviewed read-only access
can be provisioned. Never substitute connected analytics, local mock
data, or generic main-account history for signed isolated BTC/Gold
evidence. No production promotion is authorized.
