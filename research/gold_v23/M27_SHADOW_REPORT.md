# Gold V2.3 — M27 Shadow Trading Validation

Date: 2026-12-14 IST. Baseline: ec05dc1b8fcf16dd33028e95c9ce496c416f8bb6.
Scope: isolated demo XAUTUSD research only. No exchange orders, live feed
subscription, deployment, service restart, production database modification
or change to frozen V2.2. This is not a live forward shadow validation result.

## Implementation

Dedicated shadow-*.sqlite file, application/schema identity and exact account,
source, mode, model configuration and version binding. Foreign DB, mismatched
scope and symlinks are rejected. Transactional snapshot and append-only closed
trade/review records; one independent hypothetical portfolio per strategy.
Open positions, pending plans, bounded rolling candle history, counters and
closed learning evidence survive reopening. JSON serialization uses explicit
dataclass whitelist, including strategy-specific plan/setup types and ORB dates.
No dynamic imports, pickle, exchange client or order API. Reports read-only.

Completed 5-minute bar observations enter in chronological contiguous order.
An identical latest bar is idempotent; conflicts, gaps, incomplete and
out-of-order bars are warning-only input rejections, not live trading stops.
Late forward observations warn but can be processed. Valid prior history is
not overwritten by bad observations. Atomic rollback on persistence failure.
No fabricated gap prices. No forced end-of-input liquidation. An input
adapter is trusted code; caller supplies complete bars, observation times
and (where available) complete trade prints. No independent provenance check.
Archive and forward_observation modes are distinct identity fields, not proof
of actual forward receipt. For forward use, reference next-open fills are only
simulated retrospectively when the next completed bar is observed.

Native entry planners and strategy-owned managers reuse M25 conservative
next-open, gap and both-bracket handling. Adaptive changes become effective
only after the decision bar. ORB next-open entry cannot exceed entry cutoff.
Explicit fee/spread/slippage/funding assumptions, independent risk/margin
caps, fee-adjusted P&L and bar-sampled drawdown. No exchange fill claims.
M15 close-sampled episodes use modeled executable-side quote and costs;
native exit/amendment has priority. Retention proposal converts executable
exit price to a reference trigger and rounds toward protection, then normal
bracket feasibility checks apply. M25 OHLC excursions are reported separately
from M15 close-sampled metrics; actual tick path unknown. M16 closed review
classification, failed setup identity assessment and strategy-specific loss
streak risk factors feed native planner budget and next-open risk cap.
No martingale, cross-strategy learning or automatic parameter changes.
Adapter-generated setup IDs are research approximations, not verified stable
live setup provenance. No M13 cross-strategy arbitration or M14 allocator in
this independent shadow harness. Diagnostic discrepancy handling has no live
execution effect. Closed trade/review history grows with trades; bounded
rolling history is overwritten only inside the dedicated shadow DB.
The shadow report is not mounted into the existing authenticated dashboard.

## Archived-observation pilot

Read-only M25 archive subset, 1,584 contiguous XAUTUSD five-minute candles:
2026-11-29 14:40 IST to 2026-12-05 02:40 IST, inclusive start/exclusive end.
Input SHA-256 (canonical Bar JSON):
45ba07f58baa4bfdcdd53d4831d37390feb54f9f2d64b9a22ccd91963119c6cb.
Previously examined data, not new forward observations. Reopened the same
shadow database after 792 observations and again after all 1,584; final
report identical after reopening. 945 evidence bars for four candle-based
families, zero for both complete-tape-dependent families. DB file 294,912
bytes at end; 720 retained bars; raw archive and temporary pilot DB not
committed. This pilot starts trading once the native adapter has enough
features, not on the M26 evaluation boundary.

Each hypothetical portfolio starts with USD 1,000. Risk 1% equity, margin
20%, nominal leverage 20x, tick 0.01, 0.001 units/contract, cap 10,000.
Commission 1.1 bps per side, half-spread 0.25 bps per side, adverse
slippage 0.5 bps per side, conservative prorated 1 bp/8h funding. These
are the M25 explicit assumptions, NOT verified exchange fees or settlements.

| Strategy | Closed trades | Wins | Net USD | Profit factor | Max sampled DD USD |
|---|---:|---:|---:|---:|---:|
| Trend Pullback | 4 | 3 | +3.923836 | 2.375919 | 9.147734 |
| Swing Continuation | 0 | 0 | N/A | N/A | 0 |
| Structure Breakout | 2 | 1 | -2.254224 | 0.234034 | 5.830289 |
| Volatility Expansion | 0 | 0 | N/A | N/A | 0 |
| VWAP Mean Reversion | N/A | N/A | N/A | N/A | N/A |
| Opening Range Breakout | N/A | N/A | N/A | N/A | N/A |

Trend Pullback: fees 3.280921, modeled funding 0.154832, mean MFE 6.126508,
mean MAE 2.133139 USD; positive-peak giveback classified once, three wins.
Structure Breakout: fees 1.752095, modeled funding 0.016579, mean MFE 4.589269,
mean MAE 2.513735 USD; one protective-stop loss and one win.
One recovery-reduced pending plan per traded family, zero repeat rejections
and zero retention-overlay amendments in this sample. Native management
and retention/repeat behavior are tested separately with controlled inputs.
No open positions or pending signals at the end. Both tape-dependent families
lack complete trade prints; no proxy tape supplied. Other two families had
available features but no eligible trades. Six closed trades are insufficient
for performance or robustness conclusions. See machine-readable summary
for coverage, regime and other statistics. No actual forward feed activated.

## Regression tests

13 new test methods + 556 prior = 569/569 passed, zero emitted ResourceWarnings.
All six native long/short entries, persisted setup/plan subclasses and restart,
native adaptive SL and TP (12 directional subcases each), next-bar activation,
modeled costs/funding, ambiguous stop-first, no forced close, M15 retention
overlay, M16 repeated setup and reduced fresh risk, scope/foreign file checks,
read-only report, bounded history, late and conflicting data, and atomic rollback.
TP tests use controlled protective-stop fixtures followed by native TP decisions.
M15/M16 integrated tests use controlled Trend Pullback fixtures; M24 tests
exercise shared M15/M16 rules for all six families.
Reproduce:
    PYTHONDONTWRITEBYTECODE=1 python3 -W always::ResourceWarning -m unittest discover -s research/gold_v23/tests
    PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s research/gold_v23/tests -p test_shadow_trading.py

## Remaining limitations

No genuine forward observation feed, authenticated shadow-dashboard mount,
independently verified broker fills, complete venue trade tape or historical
fee settlements. OHLC cannot prove intrabar execution order or actual locked
profit; liquidation, partial fills and actual latency not modeled. Full
arbitration/allocator/strategy modes and dashboard/runtime adapters remain
integration work. A dedicated persistent forward shadow DB is not provisioned
or running. M27 code and archive pilot only; M28 full system integration next.
