# Recover Trading BTC V2 research review

**Decision on 30 November 2026: reject this candidate for trading at the prescribed 20% allocation and 20× leverage.** Across 697 Delta India days it entered three simulated positions, lost on all three and lost 46.05% net. Two protective stops were farther from entry than the modeled liquidation threshold. Public minute mark and trade candles independently put the liquidation trigger first in both cases.

## Architecture and isolation

| Component | Implemented path and boundary |
|---|---|
| Public market snapshots | public_probe, collector, derivatives, binance_derivatives and oi_history distinguish spot, linear and inverse markets, quote currencies, local captures, source timestamps and OI units. SQLite snapshots support historical comparisons. |
| Microstructure | Delta India ob_updates checks each sequence and top-ten CRC32, applies incremental size changes and discards invalid books. Its trades channel tracks observed session CVD in contracts. Existing Bybit processes maintain displayed depth, trade-flow windows and observed liquidation clusters. These are venue-specific observations. |
| Macro and institutions | evidence, macro and context_sources validate each source independently. The latest closed-day decision records BTC/equity return correlation and the matched-day Binance aggressive-flow disagreement. Institutional releases and news remain contextual. |
| Decision | history, technicals, daily and strategy form an isolated closed-bar research engine. Daily research records features, individual conditions, regime, missing inputs and eligibility. |
| Validation and independent QA | replay models margin and costs. validation runs chronological folds, alternative assumptions and block resampling. qa checks causal timestamps, eligibility, bracket direction and stop distance to liquidation. exit_audit independently resolves exit ordering using minute data. |
| Runtime | service supervises collectors, slow context, closed-day decisions and bounded event storage. deploy packages the supervisor and its locked dependency. The process accepts no broker credentials and exposes no order methods. |

Account scope for any future execution adapter is Delta Exchange India BTCUSD dedicated BTC demo subaccount only. Gold/XAUTUSD and main-account access are outside the package. No account identity or account balance was read. There is no live fill, entitlement, passkey or host acceptance claim.

## Frozen strategy specification

Signals use completed UTC daily bars. EMAs use SMA seeds. ATR, RSI and ADX use Wilder smoothing. The 20-bar high/low excludes the signal bar. Swing points require two confirming bars. Weekly momentum compares completed Sunday closes four weeks apart. Volume-weighted typical price and a 12-bin typical-price volume profile approximate intrabar volume distribution. The week anchor is Monday UTC.

Classify high volatility first at ATR/close of at least 7%, then a close outside prior 20-day bounds as breakout. Otherwise ADX at least 25 is trend, below 20 is range and the interval between is transition. A trend or breakout entry requires ADX at least 25, aligned EMA 9/21/50/200, matching four-week direction, and a retest following a previous close outside the prior channel. An opposing sweep rejects that direction. A range entry requires a failed downside/upside break and RSI below 35/above 65 respectively. High volatility and transition generate a recorded rejection. Daily macro or cross-venue flow does not override the rule.

Enter at the following open with adverse slippage. Trend brackets use 1.5 ATR risk and 2.5 times that distance as reward. Range brackets use 1 ATR and 1.25 times risk. After a close more than one current ATR in profit, move the next session's stop to at least breakeven and trail by one ATR without loosening. The target is conditional on regime and volatility at entry. Only one simulated position can be open. Every accepted and rejected decision is reproducible with the optional journal.

Research motivation: Liu and Tsyvinski report time-series momentum in their cryptocurrency sample. That motivates testing directional continuation. The periods, retest, range reversal, thresholds and trailing rules are original research assumptions. Evidence for momentum does not establish profitability of these rules. https://www.nber.org/papers/w24877

## Independent replay

| Metric | Delta BTCUSD | Longer BTC spot-price proxy |
|---|---:|---:|
| Evaluation dates | 2025-01-01 to 2026-11-28 | 2018-01-01 to 2024-01-19 |
| Trades | 3 | 10 |
| Net return | -46.05% | +19.13% |
| Maximum daily marked drawdown | 46.05% | 36.38% |
| Profit factor | 0.00 | 1.17 |
| Average net trade, % of equity at entry | -18.56% | +4.79% |
| Win rate | 0% | 60% |
| Annualised daily Sharpe, zero risk-free rate | -1.45 | 0.24 |
| Longest loss streak | 3 | 2 |
| Modeled liquidations | 2/3 | 4/10 |
| Gross unlevered buy-and-hold return | -36.57% | +194.91% |
| EMA direction with the same simulator and brackets | -88.35% | -99.87% |
| Cash | 0% | 0% |

Source A is 1,066 consecutive UTC dates with public Delta trade, mark, funding-rate and OI candles. The exact canonical response data is compressed in fixtures/delta-daily.json.gz. Raw SHA-256 is c9e2ea0dc31c51afd22f9f5f86eda6f0677056432687cf7015993d2e8e0db057. The provider may revise current downloads. Source B is a third-party historical daily OHLCV CSV with no independent venue settlement verification. The file contains a null day on January 20 and a potentially incomplete final day. The comparison ends on January 19. Spot candles proxy the mark and funding is a scenario assumption. Input provenance: https://github.com/PMH2003/Bitcoin/blob/master/BTC-USD%20(2014-2024).csv

    python -m btc_v2_research.validation delta btc_v2_research/fixtures/delta-daily.json.gz --start-year 2025 --journal /tmp/new-btc-journal.jsonl
    python -m btc_v2_research.exit_audit /tmp/new-btc-journal.jsonl
    python -m btc_v2_research.validation spot_proxy BTC-USD.csv --start-year 2018
    python -m btc_v2_research.evidence

The annual forward folds use continuously available indicator history with independent flat starts and year-end exits. No coefficients were fitted or tuned per fold. This is a retrospective chronological holdout; prospective performance remains unknown. The continuously carried run is the primary result. A prefix-invariance test checks features before and after appending future candles. Entries use prior-bar features and newly trailed stops take effect the next day. Reports include prior-90-day bull, bear and sideways attribution. Delta had 200 bull, 214 bear and 283 sideways evaluation days. Two trades opened in sideways conditions, one in bear conditions and zero in bull conditions.

Delta ADX thresholds 20 and 30 returned -54.76% and -46.05%. Doubling fees and slippage returned -46.75%. A stop-first daily ordering scenario returned -52.16%. Stop-first can exaggerate loss when the displayed stop is beyond the modeled liquidation price. Actual minute data confirms the primary ordering for these three exits. With 1,000 circular seven-day block-bootstrap paths and seed 826, Delta's fifth-percentile return was -69.97% and 95th-percentile drawdown 70.61%. Three trades cannot establish a reliable tail distribution. The spot proxy had no bear-regime entries and only ten total entries. A profitable spot-proxy result cannot validate Delta execution.

## Risk and implementation assumptions

Twenty percent initial margin at 20× produces 4× starting account notional. A 1% adverse move costs roughly 4% of equity before costs. At an assumed constant maintenance ratio of 0.25%, the modeled long liquidation is about 4.76% below entry, and short liquidation about 4.74% above entry before funding. One modeled liquidation exhausts the allocated 20% margin plus the entry fee. Position size is continuous in normalized account equity. Fractional contract rounding, INR settlement, size-dependent margin tiers and partial liquidations need an account-size-specific simulation before execution.

Each regular fill assumes 5 bps taker commission, 18% GST on that fee and 3 bps adverse slippage. The target-venue market marks are independent of traded OHLC. Funding uses the daily closing percentage applied three times to positions carried to close; exact intraday settlements, funding on an exit day, queue priority, gaps between ticks, venue liquidation fees and changing spreads are unresolved. Daily-close drawdown understates possible intraday drawdown. Public product data returned a BTC contract value of 0.001 BTC, base maintenance of 0.25%, and taker rate of 0.0005. Venue references: https://www.delta.exchange/contracts and https://www.delta.exchange/fees

## Public API validation and coverage

reports/public-api.json records 32 actual requests, URLs, capture times, HTTP status, rate-limit headers where provided, schema outcomes and selected observations. Thirty passed schema validation in this run. A schema pass alone does not establish freshness, uptime or availability at a historical decision time.

| Source family | Evidence and limits |
|---|---|
| Price and derivatives | Binance, Delta India, Coinbase and Deribit returned usable schemas. Bybit returned HTTP 403 from this environment. Binance usage-weight counters were observed. Long/short ratio represents accounts, not dollar exposure. |
| Depth, trade flow and liquidations | Delta BTCUSD public book and trades delivered data; sequence and CRC are checked during updates. Bybit WebSocket handshakes failed during a bounded probe. All three processes recorded retries at 1, 2, 4, 8, 16, 32 and 60 seconds. A fixture verified reconnection resets CVD. Actual Bybit reconnection, liquidation coverage and long-duration soak remain unverified. |
| Dollar, yields, Fed, prices, employment and equities | DXY chart and 12 FRED CSV series parsed. Broad-dollar series is independently identified from DXY. Series frequency and observation dates are retained. These are latest-vintage values; revisions and precise release timestamps preclude hindsight-safe macro backtesting. |
| Calendars, capital flows and positioning | BLS iCalendar timestamps converted to UTC. Farside reported fund table dates back to 2024-01-11 and reports net USD millions. CME positioning uses the CFTC BTC financial-futures series, contract 133741. Its reporting date is not its publication instant. BLS calendar covers its own releases; complete BEA/FOMC calendar coverage remains open. |
| Stablecoins, on-chain and large transfers | DefiLlama supplied USD-pegged circulation; Coin Metrics returned active-address, transaction and exchange-flow metrics. Mempool recent transactions measure observed gross output size, including change. Public information does not establish beneficial owners or definitive whale movements. |
| Sentiment and geopolitics | Fear-and-greed index and timestamp parsed. Dated BBC world-news links were available. GDELT returned HTTP 503. No causal geopolitical trading score is assigned. |

Delta documents weighted quota of 20,000 per five minutes and a 2,000-candle response maximum. Bybit documents 600 HTTP requests per five seconds per IP by default. Provider-specific ceilings for every endpoint were not independently established. The audit does not intentionally exhaust quotas. Missing headers remain unknown. Collection uses bounded timeouts and separate cadences. Historical access was exercised for Delta candles, dated ETF flows and FRED CSVs; full backfills of every source have not been demonstrated. https://docs.delta.exchange/ and https://bybit-exchange.github.io/docs/v5/rate-limit

## Verification and readiness

The original branch contained 50 commits over main. Initial V2 tests ran 60 cases with two context-manager mock errors. Those fixtures were repaired. The local repository suite passed 1,437 tests, plus 24 and 54 optimized-Python commissioning checks. Research tests exercise calculation seeds, no-lookahead prefixes, regime decisions, multiple execution scenarios, source failures, storage, independent audits, resubscription and custody of the session book. GitHub Actions builds the archive, runs discovered tests and compares the frozen target replay with the committed result.

The reproducible archive is generated from source and the hash-locked wheel, with a manifest, systemd unit, log rotation policy, health command and rollback instructions. Two local builds compared byte-for-byte. The packaged health command reported missing/degraded data as expected and the unit passed systemd-analyze verify. Production host installation, filesystem quota enforcement, rollback under systemd, account isolation against a broker, passkey approval, order execution and real slippage remain untested. No production readiness or profitable trading claim follows from these results.

Independent choices included daily and completed-weekly horizons, the first evaluation dates, fixed indicator thresholds, bracket multiples, funded-margin model, cost scenarios, 90-day market labels, bootstrap block size and seven-day Actions artifact retention. Historical bot or portfolio trades were never inputs.
