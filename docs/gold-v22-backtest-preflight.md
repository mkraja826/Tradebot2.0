# Gold V2.2 — M6 historical backtest preflight
Status: data coverage audited; profitability validation incomplete. Read-only diagnostics and development documentation only.

## Evidence retrieved
- Research status confirms XAUTUSD decisions.sqlite, orders.sqlite, market.sqlite, signal_research.sqlite and learning journal availability. Saved validation not available; saved validation endpoint returns audit_unavailable.
- historical_candles, XAUTUSD 5m, UTC window [2026-11-18, 2026-12-01): available 1773, invalid 0. Retrieved all pages (500/page), one consistent snapshot mtime as represented by the connector. First returned candle timestamp 2026-11-22T03:15:00Z, last 2026-11-28T06:55:00Z. All adjacent timestamps differ by 300 seconds. 32 rows have zero reported volume. The time field's open/close convention and volume units/provenance still require verification; no signal replay based on an assumed timestamp conversion.
- Same November window, 1m: available 4615, invalid 0, count from endpoint; completeness not audited.
- UTC [2026-12-01T00:00:00Z, 2026-12-11T00:00:00Z), exact epoch bounds 1796083200 and 1796947200: 1m, 5m, 15m and 1h all return observed, available 0, invalid 0. This does not prove the exchange lacks historical data; only the queried archive is empty. Queries ending Dec 12 UTC were rejected because the end was not historical.
- trading_cost_report for the same December interval: source_unavailable. No realized fee/funding cohort or verified executable quote history established.
- Gold V2 QA snapshot fresh, 240 observed scans, 15-second expected cadence, latest age 16.7s at observation. These are existing-engine condition records, not trades or evidence of new-strategy profitability.

## Validation plan
1. Freeze source and threshold versions; record archive provenance, instrument/environment, time convention, raw hashes, gaps, anomalies, traded volume definition, executable bid/ask coverage, fee/funding history, calendar version and evidence cutoff. Preserve Dec 1 live-reporting epoch; November is research only.
2. Assemble matched chronological historical inputs: corroborated mark bars for existing signal model, separate trade-price/volume candles for VWAP, explicit session windows for ORB, executable quotes for simulated fills. Do not use mark OHLC as executable fill prices. No interpolation of missing data; zero volume is not evidence of positive volume.
3. Replay retained family definitions using actual baseline code; compare candidate parity on identical allowed candidate sets. Evaluate new families using frozen research prototypes, closed information only. De-duplicate repeated evaluations of the same closed bar and separate simultaneous correlated candidates.
4. Compare hypothetical execution using original bracket and existing adaptive management logic via offline replay, including partial exits, adverse gaps, ambiguity when stop and target cross in one bar, and fees/funding/slippage. Any simplified proxy must be labeled as such, never exchange-verified P&L. Report unknown outcomes, coverage and rejected inputs; no forced trades.
5. Use chronological development and untouched out-of-sample windows, purged overlap, multiple regimes and realistic costs plus stress scenarios. Report sample counts, net expectancy, win rate, profit factor, drawdown, exposure and uncertainty. Research targets from issue #159 are provisional; insufficient evidence means remain research-only, not a claim of profitability.
6. Compare the six families individually and as a portfolio, preserving one-controller constraints. Shadow validation and explicit review/promotion are separate from deployment. Reporting discrepancies are warning-only; genuine current execution safety conditions remain enforced.

## Outstanding
Need longer and more recent archive coverage, verified volume and timestamp semantics, session calendar, executable quote and costs data, exact baseline management replay and independent validation. Six-day legacy archive alone is insufficient. No performance figures or promotion claims. No live configuration, code, service or order changes.
