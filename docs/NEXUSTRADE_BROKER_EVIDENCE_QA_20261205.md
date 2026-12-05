# NexusTrade AI — read-only December evidence QA (5 Dec 2026)

## Scope and provenance

Read-only observations from connected Recover Trading tools
`performance_summary(BTCUSD/XAUTUSD)` and `trade_history(BTCUSD/XAUTUSD)`.
Snapshot generated **2026-12-05T09:56:29Z (15:26:29 IST)**. This is a
historical observation, **not** a live dashboard feed, a new API contract,
a durable database import, or independent exchange-ledger reconciliation.

No trading orders, strategy parameters, service restarts, deployment or
account mutations were requested.

## Observed financial evidence (USD, demo only)

| Evidence | BTC V3.1 | Gold V2 |
|---|---:|---:|
| Closed episodes by **close** timestamp, since 1 Dec | 8 | 10 observed |
| Reported closed wins/losses | 5/3 | 7/3 observed |
| Closed net **before funding**, not wallet-verified | 114.05629259 | 14.73649588 observed |
| Signed account wallet posted cash flow since 1 Dec | 115.43011437 | 14.35963379 |
| Trade-history coverage flag | complete=true | **complete=false** |
| Per-trade funding independently reconciled | no | no |
| Wallet opening equity independently reconciled | no | no |
| Broker wallet margin mode independently attested | no | no |

The BTC closed history includes a position **opened 2026-11-30T09:48:34Z**
and closed **2026-12-01T02:15:41Z**, with observed
`net_before_funding=-20.71756580`. This is a **carry-in experiment**:
the dashboard's Dec 1 `fire_request_recorded_at_ist` cohort policy MUST
exclude it despite the post-inception close.

Removing that single carry-in from the *observed* close-time series gives
**7 observed BTC newly opened closed episodes, 5 wins / 2 losses,
134.77385839 net before funding**. This derived diagnostic is **NOT**
verified strategy/account P&L and MUST NOT be hardcoded into dashboard
runtime views. Its count may also differ from local FIRE request receipts.

The Gold history is explicitly incomplete; its ten recorded closes
cannot be described as complete official December profitability.

Signed wallet cash-flow sums reflect **posting dates**, so they may
include carry-in settlements, funding, or fees from open positions.
They cannot be compared with, added to, or substituted for closed-trade
profits. An opening equity balance alone does not establish the P&L
reconciliation. Never combine BTC and Gold accounts into an invented
single-account total.

## Required dashboard behavior

1. Official trade **cohorts** begin at 2026-12-01 00:00 IST by original
   FIRE request time. Earlier requests are excluded even if closed later.
2. Account wallet cash flow is grouped by signed broker **posting time**
   and labelled account-wide, not strategy-attributed.
3. Broker close-time episode results are an independent diagnostic stream.
   Never silently interchange close-time series with request-time cohorts.
4. When trade history is truncated, receipts unavailable, broker funding
   unresolved or order/fill/wallet attribution is ambiguous, withhold
   complete strategy P&L and show evidence-status explanations.
5. Do not infer zero trades, zero funding, zero profit, unchanged cash,
   or no carry-in positions from missing information.
6. Verify the actual `/api/isolated/performance` response from the
   provisioned **BTC and Gold isolated child accounts** before any
   production dashboard release. The connected Recover Trading tools and
   this endpoint have **not yet been proven to be identical sources**.

## Release gate

This snapshot is sufficient to validate the **provenance rules** and
discover that BTC close-time counts include a prior experiment and Gold's
journal is bounded. It does **not** pass the live account-by-account
reconciliation acceptance gate or authorize release. The dashboard branch
remains read-only and isolated from the frozen BTC V3.1 and Gold V2 engines.


## VM dashboard endpoint verification (5 Dec 2026, read-only)

Authorized read-only shell checks against the running
`recover-dashboard.service` confirmed the service had a valid running
process, with its command line configured for local port **18766**.

- `GET http://127.0.0.1:18766/` returned **HTTP 200, text/html**.
- `GET http://127.0.0.1:18766/api/isolated/performance` returned **HTTP 404**.
- `GET http://127.0.0.1:18766/api/isolated/overview` returned **HTTP 404**.
- `GET http://127.0.0.1:18766/performance.js` returned **HTTP 404**.
- `GET http://127.0.0.1:18766/nexus-date-ranges.js` returned **HTTP 404**.
- `GET http://127.0.0.1:18766/workspace.css` returned **HTTP 404**.
- The public `https://tradingbot.micirql.com/api/isolated/performance`
  returned **HTTP 200 with text/html**, not the required JSON. This may
  be a frontend fallback or authentication/routing page; it does not
  establish API accessibility.
- `GET http://127.0.0.1:18766/api/overview` timed out in this check.

**Result: BLOCKED**. The dashboard service observed on that port is not
serving the NexusTrade reporting assets or API route. No conclusion can
yet be drawn about actual `/api/isolated/performance` field values,
freshness, or account-level reconciliation. No change or deployment
was performed on the VM.

The independent deterministic release gate is
`scripts/verify_nexustrade_dashboard_endpoint.py`. Its checks demand
both JavaScript assets, a JSON read-only performance API response,
explicit December 1 inception provenance, and separate signed BTC/Gold
account evidence. Run this on an **approved dashboard-only candidate**
and keep financial amounts redacted from QA output. Passing the schema
probe alone will not establish actual complete strategy profitability.
