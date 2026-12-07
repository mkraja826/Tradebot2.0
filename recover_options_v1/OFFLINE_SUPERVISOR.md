# Offline lifecycle review — Options V1

This change is for review, not VM deployment or execution commissioning. It
adds no strategy, indicator, dashboard feature, credential or trading service.
Every supervisor result is marked synthetic, execution disabled and autonomous
readiness false. There is no transport argument, submission method, account
reader or CLI option for opening a live state database.

## Existing modules reused

`OfflineSupervisor` coordinates `execution_sim.Journal`, `bundle_preview`,
`exit_orchestration`, `order_transport.ack`, `commission_close.fill_proof` and
the residual expiry-bound diagnostic from `portfolio_stress`. Existing
strategy fixtures and product/quote fixture builders supply all sixteen BTC/ETH
bundles. The research engine is unchanged.

The new SQLite tables belong only to disposable simulation journals. Their
identity binds full fixture account ID, plan digest, product IDs and expiry.
Foreign database schemas and unowned pre-existing simulation fills are refused.
There is no migration or unknown-position adoption path.

## Lifecycle and evidence rules

1. Validate complete, fresh account-like observations and exact identity.
2. Reconcile all signed product positions and open-order count. Unexpected
   changes latch review across restart; a later empty observation cannot clear
   it automatically.
3. Reserve a preview durably before returning it. A restart or timeout leaves
   the request fenced; it cannot create another preview or resend an order.
4. Validate an explicitly supplied fixture acknowledgement against the reserved
   body. Only terminal receipts with matching independent fill IDs, quantities,
   prices and commissions can advance the simulation.
5. Commit owned fills, simulation progress and settled-request metadata in one
   SQLite transaction. A failure rolls back all three. Missing/delayed history
   waits without inventing a fill. Duplicate receipts are idempotent;
   conflicting receipts, lost request fences and changed proof economics fail.
6. Reuse the existing whole-bundle exit diagnostics and persist their peak and
   close intent in that same caller-owned transaction. No thresholds change.
   Partial closing fills leave remaining shorts protected before long wings.
7. A terminal zero-fill IOC requires review and never triggers price chasing.
   `fixture_closed` requires a closed journal, independently matching flat
   positions, no open orders, complete history and no unresolved request.
   An expired or unavailable snapshot cannot certify closure.

Two existing checks were tightened: `close_evidence` now rejects missing or
malformed position/count fields rather than treating them as empty, and
`reconcile` requires literal boolean history completeness. Journal recovery now
uses a single SQLite read transaction for a consistent receipt/head view.

The receipt hash chain detects accidental simulation-record corruption. It is
not a security boundary against an actor able to rewrite the entire database.
The independent observations in tests are artificial fixtures, not actual
exchange evidence. Reusing a read-only real fill validator does not change that.

## Reproduction

```sh
python -m unittest discover -s tests -p test_options_offline_supervisor.py -v
python recover_options_v1/offline_supervisor.py --run
```

The first command includes all sixteen existing strategy/asset fixtures, each
with partial fills and journal reopenings. It also injects zero fills, timeouts,
rejections, delayed and duplicate receipts, position mismatches, transaction
interruptions, stale quotes, expiry, identity changes and journal/proof damage.
The CLI command always creates and cleans up its own temporary databases.
Network access is explicitly forbidden in the integration tests.

Run the existing Linux workflow as well: repository unittest discovery, the
optimized commissioning regression checks, and every existing Options
`--self-test` suite. The Linux-only abrupt-process-exit audit remains unchanged
and complements the supervisor's atomic rollback tests.

## Evidence and remaining commissioning requirements

| Blocker | Assessment | Separate exchange requirement |
| --- | --- | --- |
| B2 | PARTIAL: authenticated portfolio-margin observations exist for both main-account indexes; synthetic stress is kept separate | Broker incremental margin and collateral requirements for every proposed bundle and partially opened/closed state; missing per-index risk fields |
| B3 | PARTIAL: offline close/reconciliation integration and false-closure regression covered | Authorized demonstration of reliable demo closing under actual liquidity and ambiguous responses |
| B5 | PARTIAL: disposable-journal recovery, ownership, corruption and interruption tests covered | Authorized recovery with a real active multi-leg portfolio and independent account reconciliation |
| B7 | PARTIAL: consolidated offline coordinator implemented | Reviewed real exchange supervisor integration, verified quote/depth/unit provenance, operational authorization and bounded demo commissioning |

On 7 December 2026 an authenticated read-only demo probe for account …4574
received BTC and ETH portfolio-margin frames. Selected frames passed the
documented arithmetic checks while the account was flat. Current IM/MM, risk
margin, floors and commission values were zero; optional `blocked_margin` and
`liquidation_risk` were absent and remain unknown. One rejected frame was
reported by the existing validator. The private receipt is retained on the VM,
not checked into source control. These observations verify neither a proposed
multi-leg margin requirement nor its intermediate-state collateral sufficiency.

The historical reduce-only IOC close was cancelled for
`order_size_not_available_in_orderbook`. A later manual close reconciled the
position; it did not demonstrate reliable automated closing. No historical
order is retried by this work.

Before any order-based commissioning, review and authorize exact demo account,
symbols/legs, quantities, premium/fee/slippage/collateral ceilings, approval
expiry, partial-fill abort rules, unknown-response reconciliation and an
emergency close procedure. A loss bound at expiry is not an exchange margin
estimate. No production credentials, BTC/Gold changes or VM interruption are
part of that authorization.

References checked: [Delta API](https://docs.delta.exchange/#portfoliomargins)
and [portfolio margin guide](https://guides.delta.exchange/delta-exchange-india-user-guide/trading-guide/margin-explainer/portfolio-margin).
