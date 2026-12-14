# Gold V2.3 — M25 Historical Backtesting Report

**Scope:** Offline Delta India Demo XAUTUSD research. No live orders, broker calls,
deployment, production database writes or service changes.
**Baseline source revision:** 80915649fdd2438ecc5d3d7e8f2f9f0f8b74f89f
**Data inspected:** December 14, 2026.

## Data inventory and selected input

The existing research archive market-v3.sqlite contains a samples table with
symbol, series, stamp and payload. Selected XAUTUSD candle:5m rows cover
2026-11-23 09:10 UTC inclusive through 2026-12-14 08:55 UTC exclusive
(2026-11-23 14:40 IST through 2026-12-14 14:25 IST). 6,045 bars, zero missing
5m intervals, zero invalid OHLC geometry. The prior archive's normalize()
implementation was inspected: timestamps are candle starts and only completed
candles are retained. Original availability/revision timestamps are not stored.
The source was opened SQLite mode=ro with query_only. Fixed selected data was
copied into an isolated temporary workspace, not committed.

Canonical input SHA-256 (JSON list of Bar dictionaries with sorted keys,
compact separators, no NaN):
b658b1e332ec68612612cc9fae6b4aec980270291c16fa2c554da347b295f212

The 1m inventory inspection found 28,623 candles and 603 missing intervals
in a single gap. Additional archived 15m, 30m, 1h, 4h and 1d candles, ticker
and book snapshots, sampled flow and indicative XAU spot reference exist.
No complete timestamped venue trade-print tape or verified full historical
funding settlements/mark-trigger sequence was found in these inspected sources.
Recent trade-flow records explicitly declare incomplete intervals. Do not
synthesize a true VWAP from candle volume, indicative reference or those
samples. The other two market archives contain overlapping older 5m history;
they were inventoried but not merged, to avoid unverifiable overlap/revisions.

## Replay methodology and assumptions

- One independent hypothetical $1,000 portfolio per strategy, at most one
  active/pending position per family, no cross-strategy capital pooling.
- 1% equity risk budget, 20% margin allocation, 20x nominal leverage,
  0.001 gold units per contract, $0.01 price tick and 10,000 contract cap are
  explicit research assumptions, not verified exchange account settings.
- Native entry planners and adaptive managers are called on causally constructed
  completed 5m bar features. Higher timeframes (15m/1h) are fully completed UTC
  groups. A bounded rolling 720-bar history, minimum 640 bars and 50 completed
  hourly groups, Wilder ATR/ADX/RSI, EMA9/21/20/50, MACD histogram, Bollinger
  width percentiles, confirmed two-sided pivots, direct prior-12-bar structure,
  squeeze history, and fixed research targets are adapter hypotheses.
  Reference windows use the existing DST-aware ORB policy. VWAP uses only
  explicitly complete trade-print intervals and a UTC-day anchor for mean
  reversion or reference-session anchor for ORB.
- Decisions at completed-bar boundary; new entries and strategy-close signals
  fill at the next bar's open, with modeled adverse execution. There is no
  simulated latency beyond that boundary. At fill, recheck bracket geometry,
  cost-aware reward/risk, size, modeled margin and risk caps. No future bar is
  passed to the adapter. A trusted adapter is not a sandbox; the tests check
  prefix invariance and incomplete higher-timeframe exclusion.
- SL/TP changes are applied only after the decision bar, never retrospectively.
  Existing brackets take precedence over next-open close proposals. A gap
  through SL fills at the next open plus adverse execution. Target gaps are
  conservatively filled at target less adverse execution, not favorable gap
  price. If both brackets are touched inside a bar, assume stop first. No
  credit for unknown excursions after intrabar exit. All exit fills incur
  modeled costs even for target orders. Remaining positions are liquidated at
  the final close in the simulation.
- Baseline commission 1.1 bps per side, half-spread 0.25 bps per side,
  adverse slippage 0.5 bps per side, and conservative funding charge 1 bp per
  8 hours prorated by modeled holding time (both directions). These are
  explicit scenario assumptions, NOT retrieved historical fees/funding rates.
  Commission and funding are deducted from modeled fill-adjusted gross P&L;
  adverse execution is already embedded in the fill prices, not deducted twice.
  Planning/management use estimated round-trip costs and an eight-hour funding
  reserve. Modeled stop costs can differ from actual prices and gap losses.
- Stress scenario doubles all four cost inputs without modifying strategy
  parameters. This changes both eligibility and fills, not simply deducting
  additional fees from an unchanged trade list.
- MFE/MAE are modeled exit-fill excursions for observed surviving bars and
  conservative exit-bar observations; drawdown is sampled at bar closes,
  not exact tick-level peak-to-trough drawdown. Funding timing of intrabar
  fills is approximated using bar end. Not a liquidation or partial-fill
  model, and continuous book depth, actual mark triggers, queue position,
  latency, exchange fees and funding settlement events remain unverified.
- This version simulates independent native lifecycle policies, not the full
  M13 arbitration/M14 allocator/M15 retention overlay/M16 recovery and memory
  pipeline. The adapter's direct breakout variant does not exercise retest
  entries. Actual V2.2 strategy performance is not inferred.

## Baseline historical replay

| Strategy | Status | Trades | Wins | Net USD | PF | Max close-sampled DD USD |
|---|---|---:|---:|---:|---:|---:|
| Trend Pullback | simulated | 11 | 5 | +0.416654 | 1.017925 | 20.595434 |
| Swing Continuation | no eligible trades | 0 | 0 | N/A | N/A | 0 |
| Structure Breakout | simulated | 6 | 1 | -19.345791 | 0.034379 | 22.921856 |
| Volatility Expansion | no eligible trades | 0 | 0 | N/A | N/A | 0 |
| VWAP Mean Reversion | insufficient evidence | N/A | N/A | N/A | N/A | N/A |
| Opening Range Breakout | insufficient evidence | N/A | N/A | N/A | N/A | N/A |

Trend Pullback: 5 long, 6 short; 45.45% win rate; fees $7.777908; modeled
funding $0.424410; modeled adverse execution $5.303119 already reflected in
fills; mean MFE $8.466476; mean MAE $3.337673; 51 observed simulation stop
updates, zero target updates. Max close-sampled drawdown 2.0319%.
Structure Breakout: 3 long, 3 short; 16.67% win rate; fees $5.234834;
modeled funding $0.066112; adverse execution $3.569205 already reflected
in fills; mean MFE $3.623204; mean MAE $3.205772; two stop updates, zero
target updates. Max close-sampled drawdown 2.2840%.

| Strategy | Entry regime | Trades | Net USD |
|---|---|---:|---:|
| Trend Pullback | trend | 6 | -2.514580 |
| Trend Pullback | expansion | 1 | -5.915353 |
| Trend Pullback | compression | 2 | +6.909449 |
| Trend Pullback | mixed | 2 | +1.937138 |
| Structure Breakout | trend | 2 | -9.758197 |
| Structure Breakout | mixed | 4 | -9.587594 |

Only 17 simulated closed trades. Neither no-trade nor insufficient-evidence
status is a performance estimate; no fabricated P&L, win rate or profit factor.
Low-ADX range classification lacks true VWAP in this archive and may be mixed.
The adapter examined 5,405 eligible post-warmup decision bars for each of the
four non-VWAP-dependent families. Swing and Volatility Expansion declined all
proposed setups under these feature/rule/cost assumptions. Structure Breakout
had one planned entry rejected at the next-open geometry/economics check.

## Doubled-cost stress scenario

| Strategy | Trades | Wins | Net USD | PF |
|---|---:|---:|---:|---:|
| Trend Pullback | 6 | 1 | -17.717053 | 0.223843 |
| Swing Continuation | 0 | 0 | N/A | N/A |
| Structure Breakout | 0 | 0 | N/A | N/A |
| Volatility Expansion | 0 | 0 | N/A | N/A |
| VWAP Mean Reversion | N/A | N/A | N/A | N/A |
| Opening Range Breakout | N/A | N/A | N/A | N/A |

The small positive baseline pullback result does not survive cost stress.
No empirical probability or future profitability claim follows. No strategy
thresholds were relaxed to force trades. Actual adaptive TP extensions were
not observed in the baseline; synthetic tests exercise native target proposals
in both directions for all six strategies.

## Regression and reproduction

Python 3.13.5, isolated checkout. 18 new test methods (including all six
strategy long/short native planner, SL and TP subcases), 526 prior tests,
544/544 passed, zero emitted ResourceWarnings. Test coverage includes
causal prefixes, next-open fill, gaps, both-bracket ambiguity, fee/funding
accounting, read-only data access, missing tapes, verified synthetic tape
eligibility, drawdown, adaptive target effective next bar, and demo scope.

From repository root, using a read-only accessible copy/path of the archive:

    PYTHONDONTWRITEBYTECODE=1 python3 -W always::ResourceWarning -m unittest discover -s research/gold_v23/tests

    from research.gold_v23.historical_backtest import Config, load_archive, run
    from research.gold_v23.backtest_features import NativeAdapter
    from dataclasses import replace
    bars = load_archive(ARCHIVE_PATH, start=1795425000, end=1797238500, as_of=1797238500)
    c = Config("delta_india_demo", "XAUTUSD", 1000, .01, .2, 20, .01, .001,
               10000, 1.1, .25, .5, 1.)
    baseline = run(bars, NativeAdapter(), c)
    stress = run(bars, NativeAdapter(), replace(c, commission_bps=2.2,
                 half_spread_bps=.5, slippage_bps=1., funding_bps_per_8h=2.))

M25_BACKTEST_SUMMARY.json contains machine-readable results and assumptions,
without individual archived prices or raw trade history. No deployment.
Future M26: causal walk-forward windows, sample sufficiency, held-out
evaluation and costs sensitivity with explicit missing-evidence reporting.
