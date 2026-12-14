# V2.3 operational runtime integration - development evidence

Baseline: 722564cd35b45e442839554f86d0b7f3e534baba. December 14, 2026.
This increment is not installed, signed, activated or independently approved.
The original RC.1 inventory remains unchanged; these are operational supplements.

## Implemented

- Read-only existing DeltaDemo adapter for completed 5m candles and authenticated
  order-leverage reads. Exact demo/product scope, contiguous closed intervals,
  structural/numeric validation, no volatility threshold, sanitized retry results.
  Candle volume never becomes fabricated trade-print coverage.
- Shared native strategy input construction for archive preview and live adapter.
- Original native strategy setup persisted with the existing execution reservation.
  Previously only the compact learning SetupKey was retained, which cannot supply
  Trend Pullback/Swing invalidation levels after restart. Old missing setup is
  reported explicitly; no historical setup is invented or old journal rewritten.
- Native management input binding for all six families and both directions using
  current quotes, completed bars and persisted strategy ownership. Monotonic bar
  and quote samples survive restart. Current quote and candle close stay distinct.
- Optional retention sampling requires explicit costs/settlement evidence. Unknown
  costs warn and do not suppress native management. Partial quantity resets the
  retention sample with an explicit warning rather than inventing full-size P&L.
- Opt-in operational composition reuses the existing account owner lock, protected
  entry gate, Collector, Journal, LegacyDemoTransport, managers and risk modules.
  Disabled by default, no client creation, service installation or automatic enable.
  Entry policy failure uses the last valid journaled settings. Position management
  does not depend on strategy enablement, dashboard health or analytics results.
- Durable unattempted reservations can resume once or expire locally. Attempting,
  unknown and acknowledged commands are never blindly resent. Reporting callback
  failure cannot terminate the scheduler. Transport failures retry without changing
  execution mode. Repository CI now includes the complete V2.3 test suite.

## Actual validation

- Exact baseline: 638/638 passed on VM Python 3.13, zero ResourceWarnings.
  Job f7224aa74daf46b3905c8bc9d53c773a; log
  /var/tmp/gold-v23-operational-review-x6c3_op0/baseline-tests.log.
- Expanded focused integration: 54/54 passed on local Linux. Includes actual child
  os._exit during an uncommitted SQLite transaction and after the attempting fence;
  integrity checks pass and restart cannot duplicate the uncertain submission.
  All transport callbacks and order receipts in those tests are simulated.
- A local Python 3.14 baseline ran 638 tests with four unsupported_python packaging
  errors. Supported Python 3.13 baseline above supersedes that environment mismatch.
- At epoch 1797253129 the existing authenticated VM demo client returned HTTP 502
  for both wallet and product reads, with no recognized exchange error code. Earlier
  public product read returned HTTP 503. No order request was sent. Receipt:
  a593ec787f764e698b4c569f4427451f, request
  d87b0a675c5fdcdefe24784bbdae0ac4ec0a4b8e2ed662936b2d5afc4b43a74c.
- V2.2 remains PID 2981918, active, NRestarts=0; fresh runtime timestamp 1797252694,
  execution_enabled=true, errors={}, entry_boundary_already_observed.
  That is runtime evidence, not verified current broker exposure or a fill claim.
- Dashboard PID 3045615, active, NRestarts=0; PIN status endpoint HTTP 200.
  No V2.3 production UI acceptance or V2.3 installation is claimed.
- VM RAM 3919 MiB total /1534 MiB available, root disk 30 GiB /7.4 GiB free (74%).

## Remaining software work and external acceptance

Software: complete continuous verified trade-tape integration for native VWAP/ORB;
wire actual fees/funding and macro providers, full position/learning/reporting
projection, production dashboard mount and PIN browser acceptance, exact approved
operating-policy mapping, migration/checkpoint/exclusive-owner and code-only
rollback rehearsal, reproducible consolidated operational package and complete CI.
The current recent-trade sampler explicitly does not prove complete interval tape.
No incomplete sample is promoted to full coverage. The operational runtime has not
yet been tested end to end against authenticated exchange responses.

External evidence: successful authenticated account/product/position/order/fill,
leverage and funding reads from the demo endpoint, actual contract/protective-order
semantics and existing-position handover. Current 502/503 results prevent this.

Then: final executable candidate review, existing Ed25519 signature, transaction
specific installation authorization, verified deployment and separately authorized
activation. Do not request signing for this incomplete operational increment.
Preserve V2.2 and its Dec 13-20 observation records. No V2.3 seven-day period starts
until actual deployment and separately authorized activation have been verified.


## Forward feed, context and operational dashboard increment

The prior f9b6c12 increment passed the full 663-test suite on VM Python 3.13
(job19c9ff06fdd54a8c93a3aa198177a67f, 9.123 seconds), and complete GitHub CI
49292075989 (unit151661827012, browser151661826415).

New development now includes a public demo trades observer using the existing
websockets15.0.1 dependency and current documented trades protocol. Persistent
session intervals must cover each closed candle; observed contract volume and
OHLC must also match exactly before prints reach native VWAP/ORB. No synthetic
trade IDs, sampled-volume substitutions or reconnect gap bridging. Actual market
acceptance of candle volume units still requires successful REST evidence.
The current runtime owns the optional observer thread; no new service installer.

Context reads authenticated funding pages with account, asset, timestamp, cursor
and duplicate checks. Cash credits remain negative funding costs. An empty full
read is an observed zero; unavailable settlement stays unknown. Fee estimates
are labelled separately from actual fill commissions and unverified taxes.
MacroSnapshot sources remain explicit; daily observations are not relabelled
hourly DXY/yields. Actual suitable macro-source deployment binding remains pending.

The existing journal/strategy-memory modules now project fixed-quantity attributable
closes idempotently. Partial-reduction trajectories without supported evidence do
not acquire invented excursions. Evidence-delivery hashes permit later corrected
records to be reconsidered without starving subsequent valid records. Projection
failure is warning-only. Strategy mode changes and dashboard failure do not stop
owned management.

The optional /gold-v23 operational page composes the existing owner/PIN/CSRF
control API and operational projection, with gold styling and six independent
mode controls. Current risk percentages are preserved by mode-only UI updates.
It displays fresh observation status, saved-versus-observed policy revisions,
account/quote snapshots, scoped strategy performance, trade outcomes, proposed
versus exchange-observed SL/TP movements, retention estimates and macro warnings.
V2.2 history and shadow results remain separately scoped. No missing financial
value is converted to zero. Host, owner/PIN, origin, CSRF, stale revision and risk
preservation acceptance use actual handlers with disposable databases.

Actual public product HTTP503 at epoch1797254573, server awselb/2.0; existing
Gold PID2981918 remained active with zero restarts. Separately, a public demo
WebSocket observation at epoch1797254656 confirmed XAUTUSD subscription and
received one trade in a bounded12-second window (job2b1900b9f3514ff19307efd3884605db).
This proves public stream connectivity, not account authentication or full tape.
No order requests occurred. Existing system websockets version is15.0.1.

The first combined new offline run passed78 focused tests, zero ResourceWarnings.
Two subsequent isolation/delivery regressions are included in the current run.
Windows browser acceptance initially lacked the optional Chromium binary, and
installed Edge exited at launch. Those are environment failures, not passing UI
checks; actual mobile browser acceptance remains to be established on Linux CI.
The production dashboard launcher is still the existing policy bridge (SHA256
c423e6cba92b0512ea1819424df0ee996c556b9b4b94a17ae092c790dc4bd89c).
Its existing PIN-aware base and privileged policy routing must be preserved when
mounting the final V2.3 package. No running dashboard or engine has been modified.


## Release integration and predecessor preservation increment

The exact 1ccae55 candidate passed689/689 tests on VM Python3.13 and full CI
49297119148. Mobile owner/PIN denial, confirmed six-policy mode persistence,
unchanged risk percentages and375/768/1440 layouts passed on Linux Chromium.

The operational entry point now binds public operating configuration to the
runtime manifest, verifies protected source files and actual imported module
locations, checks existing dependency versions, uses the existing credential
provider without displaying credentials, preserves account/allocation/leverage
checks, and reuses the existing account lock, entry gate and entry calendar.
Its preflight reads exchange state without reconciling or mutating journals.
The running status adapter publishes only the existing monitoring file, with
actual V2.3 version and loaded-source evidence. Historical journals stay intact.

The existing package builder has a V2.3 path: committed Git bytes only, exact
174-file deployed Gold baseline comparison, separate V2.3 source tree, public
configuration digest and explicit dependency inventory. It is an unsigned build
capability, not yet an approved release profile or deployment authorization.

The existing checkpoint has an extension that copies the policy, reporting
session, configuration and selector privately on-host while retaining the same
held maintenance boundary as the original three journals. Source identities,
independent backup hashes, SQLite checks and durable completion metadata are
verified. A failed ancillary copy retains the verified core checkpoint and does
not publish a completed migration manifest. No restoration is implemented.
The original logical-cross-database-consistency limit remains explicitly false;
writer quiescence is a distinct verified property, not fabricated reconciliation.

The exact existing policy bridge source was recovered (SHA256
0099d5d23ac031bbaa5b67349d3bae67a593e411fb9a299498a5e549ffd4eac3)
and extended in the existing Admin bootstrap with optional V2.3 operations.
The same Unix socket, peer UID check, bounded request/response and legacy
protocol remain. V2.2/V2.3 policies stay isolated. Dashboard execution reads
use a query-only SQLite adapter; policy writes use the existing socket rather
than additional dashboard filesystem permissions. The optional launcher wraps
the existing dashboard/PIN handler and preserves unrelated existing routes.

Development source was reconciled with the exact six Admin files deployed at
e12aced0, and the exact reviewed aa6fa41 PIN-aware backend (source SHA256
e138ccf299ebebcb2456b608d33d4bbe238cabc8c7d560e6008ec9f29551d627).
These preserve deployed improvements; no running service has been modified.
Focused release/bridge/namespace/calendar/kernel-lock/checkpoint checks passed.

Remaining: complete signed-registry profile and selector/backend/provisioner
binding for the new executable package, current real demo REST acceptance,
public operating-policy mapping and namespace provisioning, actual staged
migration/rollback acceptance, final independent review/signing/transaction
approval, supported deployment and separately authorized activation. No V2.3
installation, signature, current broker verification or observation start is
claimed by these component checks.
