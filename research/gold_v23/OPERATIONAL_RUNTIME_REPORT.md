# V2.3 operational runtime integration — development evidence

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
Preserve V2.2 and its Dec 13–20 observation records. No V2.3 seven-day period starts
until actual deployment and separately authorized activation have been verified.
