# Options execution restrictions and evidence

This branch does not enable autonomous execution. Passing an offline test or
displaying a healthy monitor never authorizes an exchange order. BTC and Gold
services, credentials, strategy configuration and databases are outside its
deployment scope.

## Implemented validation

- `margin_evidence` obtains the exact main-account mode using the documented
  authenticated `GET /v2/sub_accounts` when that response actually includes the main
  account. The observed demo response omitted it; this remains unverified.
  It exports only selected settings; the
  raw registry contains personal information and must never be persisted.
  Preferences and empty portfolio settings alone do not establish margin mode.
- `margin_scenarios` exercises all eight strategies on BTC and ETH under
  complete/partial fills, volatility stress, fees and collateral reductions.
  Margin inputs are synthetic assumptions, not an exchange margin estimator.
- `recovery_audit` checks interrupted opening/active/closing states against
  independent fixture positions. Unknown acknowledgements, stale account
  observations, incomplete history, expiry and external changes require review.
  Closing evidence requires independently verified fills and a flat account.
- `execution_sim` now hash-links receipts and anchors the sequence head.
  Altered payloads, missing tails and broken transaction state fail closed.
  Older non-empty simulation journals without integrity metadata are preserved
  and refused; they require independent review. No automatic migration or
  adoption occurs. Real commission and lifecycle database schemas are unchanged.
- `market_integrity` validates product binding, USD quotation and settlement,
  multiplier, tick size, settlement timestamp, REST book depth/age, and the
  current public WebSocket sequence/CRC32 protocol. A disconnect or failed
  integrity check invalidates the book until a new snapshot. It constructs no
  executable order. Five seconds is a conservative engineering validation
  threshold, not an exchange guarantee or a proven optimal trading threshold.
- `capture_public_ws.mjs` records bounded public samples without authentication.
  Checked-in REST/WS fixtures retain explicit demo/production provenance. A
  production observation never supplies demo liquidity or execution evidence.
- `qa_snapshot` reads sanitized report snapshots only. Its dynamic Unix user
  has no network and cannot access trading credentials. The optional dashboard
  is read-only; every output fixes execution and autonomous readiness to false.
  Missing reports and stale monitor observations stay unknown.

## Historical closing incident

Authenticated GET observations for opening `2181081188` and close `2181081212`
confirmed a one-contract IOC opening fill and a zero-fill reduce-only IOC close.
The close's cancellation reason was `order_size_not_available_in_orderbook`.
The final flat state was reconciled through an external close. This establishes
the incident mechanism, not autonomous closing reliability. Historical orders
must never be retried. An absent acknowledgement is not proof of non-submission.

## Separately reviewable demo commissioning plan

The following is a plan for later explicit authorization, not permission to
transmit. Before any phase, record full account identity privately, demo URL,
exact source SHA, credential ownership, fresh product/book metadata, real
account margin mode, available collateral, and unchanged BTC/Gold PIDs/counters.
Require zero unowned positions/orders, working read-only health, and an owner
approved emergency close procedure. Resolve the identified data and margin
dependencies first.

1. Authorize a single long option only, exactly one contract. A review packet
   must specify the exact symbol/product, buy limit, maximum total premium and
   fees, quote/book age ceiling, depth, approval digest and expiry (at most five
   minutes). Do not select or transmit from this document. The existing wire
   supports this narrow phase; it is not a multi-leg execution supervisor.
2. Persist the intent before network transmission. For a timeout or unknown
   acknowledgement, stop and perform read-only numeric-ID/client-ID/history
   reconciliation. Never resend because an ID lookup returns no result.
3. Obtain separate exact reduce-only closing approval, including its limit and
   acceptable slippage. Independently verify fill IDs, quantities, commission
   and account position. A cancelled/partial IOC remains open exposure. No
   automatic price chasing or replacement order is authorized.
4. Demonstrate process restart with a deliberately managed demo position only
   after separate approval. BTC/Gold and the VM must not be interrupted.
   Reconcile before further actions. Unowned changes or expiry require review.
5. Multi-leg commissioning requires a reviewed real portfolio supervisor plus
   independent margin requirements for each intended and intermediate state.
   Approve symbols, all legs, opening/closing sequence, total premium/fees,
   collateral limits, abort rules and emergency handling separately. Offline
   long-first/short-first sequencing alone is insufficient under portfolio
   margin: closing a hedge can alter remaining collateral requirements.

No phase authorizes production credentials or execution. Actual profitability,
calibration, out-of-sample outcomes and resource soak remain separate evidence.

## Reproduce offline checks

On Linux, run each `recover_options_v1/*.py --self-test` whose source advertises
that flag, as in `.github/workflows/tests.yml`. The unified simulation exercises
all eight strategy recipes, probability models, journal restarts and bundle
closing on synthetic BTC/ETH fixtures. It does not contact the exchange.

The public capture utility requires Node 22 or newer. Pass environment, exact
option symbol and output path; it closes after 20 seconds or 10 book messages.
It has no private-channel or authentication support.

The QA timer runs every 60 seconds. Install only Options units and sources after
backing up their existing counterparts. Add optional `LoadCredential` aliases
for existing sanitized `performance`, `forward`, `regime`, `calibration` and
`isolation` reports. Do not load or copy API credential files into QA. Serve its
generated directory only behind the existing dashboard authentication boundary.

## Official references reviewed on 2026-12-06

- [India REST and WebSocket documentation](https://docs.delta.exchange/):
  account registry, product specs, fills, IOC, public books, sequence/checksum.
- [Portfolio margin](https://guides.delta.exchange/delta-exchange-india-user-guide/trading-guide/margin-explainer/portfolio-margin):
  portfolio offsets, intermediate-state risk, floors and liquidation.
- [India fees](https://www.delta.exchange/fees): fee and tax context. Actual
  account commissions, fee caps, promotions and settlement costs must be
  reconciled independently. Product rates do not prove total charged fees.

The documentation's REST ticker examples and IV/Greek descriptions are not
uniform enough to certify every unit conversion. Preserve raw values and
require exchange confirmation for vega/theta/rho scaling, IV annualization and
account-specific fee/tax treatment before using them in execution decisions.

NexusTrade can expose `/options-readiness/` and `/api/options/readiness` through
its existing host/authentication boundary. Bind the sanitized QA directory
read-only to `/run/recover-options-qa` in the dashboard service; the route refuses
stale snapshots and never reads the Options credential or commission directory.

Probability calibration can run as a read-only post-step of the existing
Options performance service, against the same public forward-validation
journal. Its output retains insufficient-evidence status until chronological
holdout coverage exists. The dashboard forward-count view may reuse the
performance report from that journal; it must not invent settled trades.
