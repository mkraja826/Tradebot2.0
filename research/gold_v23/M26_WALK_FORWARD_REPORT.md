# Gold V2.3 — M26 Walk-Forward Validation

Date: 2026-12-14 IST. Baseline: fb477d3028eff740bb68ee674c7c30d02aef4af0.
Scope: offline Delta India Demo XAUTUSD research. No deployment, orders, service
changes or live database writes.

## Data and chronology

Read-only fixed selection from market-v3.sqlite, same 6,045 completed five-minute
bars and canonical SHA-256 as M25:
b658b1e332ec68612612cc9fae6b4aec980270291c16fa2c554da347b295f212.
Source archive interval 2026-11-23 14:40 IST to 2026-12-14 14:25 IST.
No complete trade-print tape: VWAP and ORB remain insufficient evidence.
The archive was already examined during M25; this is NOT an untouched holdout.

Predeclared rolling schedule: 720 bars feature warm-up, 1,728 training-reference
bars, 864 evaluation bars, four full folds, 3,456 unique evaluation bars.
141 trailing bars unused. All fold boundaries below are 02:40 IST and intervals
are start-inclusive/end-exclusive for bars.

| Fold | Train start | Train end/evaluation start | Evaluation end |
|---|---|---|---|
| 1 | Nov 26 | Dec 2 | Dec 5 |
| 2 | Nov 29 | Dec 5 | Dec 8 |
| 3 | Dec 2 | Dec 8 | Dec 11 |
| 4 | Dec 5 | Dec 11 | Dec 14 |

Training windows overlap; evaluation windows do not. Training is a fixed-policy
reference run, not optimization or parameter selection. Every train/evaluation/
stress run starts flat with fresh hypothetical USD 1,000. Warm-up is input-only,
no signals or portfolio metrics; first entry can follow the first completed
in-window candle. M25 replay is sliced to the individual endpoint, new entries
fill next open, amendments effective after close, remaining positions close at
the final bar. No future rows provided to the adapter; trusted adapter code is
not a sandbox. Earlier evaluation bars may enter a later rolling training
window, but never the earlier window's training. No pooled overlapping training
trade counts or stitched equity curve.

## Assumptions and robustness diagnostics

Same native lifecycle policies, feature adapter and cost assumptions as M25:
1% modeled risk, 20% margin allocation, 20x nominal leverage, 0.001 units per
contract, tick 0.01, 10,000 contract cap. Commission 1.1 bps/side, half-spread
0.25 bps/side, adverse slippage 0.5 bps/side, prorated conservative 1 bp/8h
funding; stress doubles these four assumptions. No verified historical exchange
costs or broker fills. Stress can change eligibility and trade paths.

Advisory count screens (research choices, not statistical significance):
30 trades per training reference, 30 evaluation trades pooled and at least
three populated folds, 10 trades per regime. Per-fold evaluation comparison
also flags fewer than 30 trades. Compare per-trade net expectancy, flag positive
training to nonpositive evaluation, evaluation expectancy below half positive
training, positive evaluation to nonpositive stress, no stress trades, missing
evidence and mixed fold profit signs. No overfitting proof or automatic strategy
eligibility/parameter change. No robustness established by counts alone.

## Evaluation results, baseline

| Strategy | Trades | Wins | Net USD | PF | Populated folds | Worst fold close-sampled DD USD |
|---|---:|---:|---:|---:|---:|---:|
| Trend Pullback | 3 | 2 | +3.383266 | 2.187447 | 1/4 | 6.436356 |
| Swing Continuation | 0 | 0 | N/A | N/A | 0/4 | 0 |
| Structure Breakout | 6 | 1 | -19.473444 | 0.034161 | 4/4 | 9.190095 |
| Volatility Expansion | 0 | 0 | N/A | N/A | 0/4 | 0 |
| VWAP Mean Reversion | N/A | N/A | N/A | N/A | 0/4 | N/A |
| Opening Range Breakout | N/A | N/A | N/A | N/A | 0/4 | N/A |

| Fold | Pullback train trades/net | Pullback evaluation trades/net | Structure train trades/net | Structure evaluation trades/net |
|---|---|---|---|---|
| 1 | 8 / -2.956045 | 3 / +3.383266 | 0 / N/A | 2 / -2.254224 |
| 2 | 7 / -7.120260 | 0 / N/A | 2 / -2.254224 | 2 / -7.962402 |
| 3 | 3 / +3.383266 | 0 / N/A | 4 / -10.201671 | 1 / -2.524654 |
| 4 | 0 / N/A | 0 / N/A | 3 / -10.468038 | 1 / -6.732163 |

Trend Pullback had one populated and profitable evaluation fold; its other
three folds had no eligible trades. Its worst fold drawdown was 0.6419%.
Structure Breakout was negative in all four folds; worst fold drawdown 0.9179%.
All strategy samples are insufficient; no strategy passed an evidence-based
robustness conclusion. Worst fold drawdown is not continuous account drawdown.

| Family | Regime | Trades | Net USD |
|---|---|---:|---:|
| Trend Pullback | trend | 1 | +1.440763 |
| Trend Pullback | mixed | 2 | +1.942503 |
| Structure Breakout | trend | 2 | -9.850595 |
| Structure Breakout | mixed | 4 | -9.622849 |

All regime counts below 10. Empty regimes are not zero-performance estimates.
Without verified VWAP, range identification is incomplete in M25 adapter.

## Cost sensitivity

Trend Pullback doubled-cost evaluation: 1 trade, +5.229310 USD, only one
populated fold, insufficient sample. This is NOT evidence of cost robustness;
different eligibility and quantity change the trade population. Structure
Breakout produced zero eligible stress trades. Swing/Expansion remain
no-trade and VWAP/ORB remain insufficient evidence. No fees were inferred or
trades forced. No model parameters changed in response to these results.

## Testing and limitations

12 new unit/integration methods + 544 existing = 556/556 passed, zero emitted
ResourceWarnings. Tests cover nonoverlapping folds, warm-up isolation, missing
history, scope and chronology, per-window trade boundary assertions, future
perturbation invariance, adapter resets, aggregation, stress and sample/overfit
diagnostics. Existing M25 all-six native long/short regression remains passing.
No genuine untouched data, complete trade tape, tick-level execution, actual
cost provenance, statistical power, fitted optimization pipeline or full
arbitration/risk/retention/recovery stack validated. M25's modeled assumptions
and limitations carry forward. No automatic live changes.

Reproduce from root using same read-only archive:
    from research.gold_v23.historical_backtest import Config, load_archive
    from research.gold_v23.walk_forward import run
    bars = load_archive(ARCHIVE_PATH, start=1795425000, end=1797238500, as_of=1797238500)
    c = Config("delta_india_demo","XAUTUSD",1000,.01,.2,20,.01,.001,10000,1.1,.25,.5,1.)
    result = run(bars,c)

M26_WALK_FORWARD_SUMMARY.json preserves aggregate and per-fold evidence without
raw market data. Next M27: isolated shadow-validation harness, no deployment.
