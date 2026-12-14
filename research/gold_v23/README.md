# Gold V2.3 — isolated research development

Baseline: f06fcbc5920dce1a34ddff94bbccb153be89ec6b.
This directory is advisory/research-only and is not imported by the V2.2 runtime.
Implemented research policies: Trend Pullback (M07), Swing Continuation (M08),
Structure Breakout (M09), Volatility Expansion (M10), VWAP Mean Reversion (M11),
and Opening Range Breakout (M12). All six use pure entry planning and strategy-owned
advisory lifecycle decisions.
No exchange access, executable order submission, database migrations or service changes.
All inputs must be derived from completed observations in a future integration adapter.
Parameter defaults are research hypotheses, not validated for profitability.
The caller must provide an actual fill, current protective orders, original strategy
identity, confirmed swing evidence, cost estimates and extension count; persistence,
reconciliation, replay, execution integration and independent review remain pending.
A close decision is a research proposal only.

Run: python3 -m unittest discover -s research/gold_v23/tests -v

Swing Continuation: fresh higher-high/higher-low or mirrored short structure,
EMA/ADX/MACD momentum, anti-chasing and failed swing revision checks, cost-aware
risk sizing, Chandelier-style trailing that tightens when momentum decays,
cost break-even, target extension and contraction, invalidation, reversal,
profit giveback and time exits. Swing revision and extrema must be derived from
completed bars by a future adapter; a new ID per scan is not valid evidence.

Structure Breakout: direct and retest variants with completed candle body/wick
quality, ATR expansion, optional reliable relative volume, anti-chasing and
stable failed-range revision checks. Immutable originating range, structural
stop tightening after acceptance, cost-aware break-even, post-consolidation
measured-move target extension, rejection target contraction, range re-entry,
profit giveback and time exits. Inputs and range revision must be derived from
verified completed observations by a future integration adapter.

Volatility Expansion: explicit compression-to-expansion transition using band
width percentile, squeeze duration, ATR acceleration, candle strength,
directional momentum and spread. Targets are bounded by range projection,
ATR and structural barriers; require gross reward >= 2x estimated costs and
net reward/risk >= 1.3. Adaptive volatility trailing, cost breakeven,
renewed-expansion target extension, contraction target reduction and four
independent exits. Cycle revision and evidence require a future adapter.
Thresholds are uncalibrated hypotheses and costs must include execution costs
and applicable funding without double-counting spread.

VWAP Mean Reversion: volume-weighted mean and population deviation from supplied
trade prints; no mark-price pseudo-volume. Completed-bar deviation-band reclaim,
higher-low/lower-high reversal confirmation, RSI recovery, low ADX, flat VWAP,
ATR/spread checks and stable failed-reversal revision. Cost-aware position sizing,
structural recovery-swing trailing, cost breakeven, and target contraction toward
current equilibrium without chasing it away. Independent exits for invalidation,
adverse trend, giveback, equilibrium, eroded reward, time and session reset.
Trade-print provenance, full session coverage, deduplication, feature derivation
and persistent reversal identity remain future adapter responsibilities.

Opening Range Breakout: research reference anchors Tokyo 09:00, London 08:00,
New York 08:20 local time via IANA zoneinfo, with weekday/supplied-holiday
handling. These are research anchors, not actual XAUTUSD venue opening hours.
15/30-minute ranges from exact completed 5-minute bars, two-close acceptance,
VWAP/momentum alignment, spread and fee-aware sizing, structural trailing,
cost breakeven, bounded measured-move target extension, near-cutoff target
contraction, failure/giveback/stall exits, and originating-session time cutoff.
Default entry cutoff is 90 minutes and exit cutoff 180 minutes after the anchor.
Venue calendar, trustworthy VWAP, complete bar history, stable setup revisions,
and fill-relative lifecycle wiring require future integration validation.

Validation: 33 Opening Range Breakout tests and 131 regression tests (33 VWAP,
29 Volatility Expansion, 27 Structure Breakout, 24 Swing Continuation, 18 Trend
Pullback) passed in separate isolated runs, including London/New York DST tests.
All six standalone research policies implemented. No historical profitability
validation or execution integration.

M13 Intelligent Strategy Arbitration: immutable common completed-bar snapshot,
side-specific bid/ask entry reference, explicit commission/adverse-execution/
funding estimates per gold unit, shared risk budget and quantity cap. All six
existing independent planners are registered and called without changing their
entry or management rules. Common supplied features must match the snapshot;
missing optional features decline only dependent candidates. Duplicate
family/side candidates are isolated. Invalid common inputs return diagnostics.
Market regime labels (trend/range/compression/expansion/mixed) and wide-spread
proxy plus active supplied reference opening windows inform suitability priors.
Score: 45% net reward/risk (capped at 3R), 25% gross target reward retained after
estimated costs, 30% regime fit. Rank by score, net reward/risk, fee efficiency,
canonical family order and side. Enabled candidates may be selected; shadow
candidates rank for comparison only, disabled candidates do not plan. Recompute
risk and net reward independently and preserve original strategy plan/version.
Selection is advisory only, not a probability, profitability claim or order.
No global minimum score or adaptive capital allocation was introduced.

M13 validation: 189 tests passed in a combined isolated run (25 arbitration +
164 existing strategy tests); real planner calls for all six covered. Raw feed
feature derivation, actual cost/venue provenance, persistent mode and position
ownership, live execution integration and historical calibration remain pending.

M14 Adaptive Risk Allocation: research-only XAUTUSD Delta India demo capital
contract and explicit caller-provided equity-risk and available-margin fractions.
Re-run M13, size only its selected enabled plan, preserve entry/SL/TP/strategy
identity and never increase original contracts or change leverage. Base risk is
min(shared dollar budget, equity * risk fraction). Six configurable strategy
weights default to 1.0/0.9/0.85/0.7/0.7/0.8 in registry order. Score factor is
0.25 + 0.75 * score/10000; ATR factor is prior/current clamped to 0.35..1,
or 0.75 if prior ATR missing; wide spread halves the adjusted budget. Size
is capped by fee-inclusive stop risk, original plan, venue quantity cap and
available-margin fraction using simple notional/leverage plus cost reserve.
Existing exposure/pending entry or non-demo context cannot yield allocation.
If winner is unaffordable return a diagnostic, do not substitute another strategy.
All inputs are caller-supplied, no live account verification; margin estimates
are not exchange quotes, and actual losses may exceed modeled stop risk.
Weights and multipliers are research defaults, not optimized parameters.

M14 validation: 215 tests passed in a combined isolated run (26 new + 189 prior).
No live integration or deployment.

M15 Profit Retention Intelligence: immutable fixed-quantity demo XAUTUSD episodes
with strategy/version and trade identity. Gross observed MFE/MAE from actual fill
and executable-side quotes (long bid, short ask), with chronological observations.
Net peak/current/realized P&L deduct actual entry fee, contemporaneous estimated
exit costs or actual exit fee, and signed cumulative funding. Giveback, net capture,
net R and exit attribution are separate metrics. Capture is undefined without a
positive net peak; negative capture identifies profitable episodes turned into losses.
Closed-trade summaries group by family/version and report quote coverage, net P&L,
excursions, wins, giveback and peak-weighted capture. Duplicate IDs are rejected.
Six distinct protection priors activate at different net R and retention fractions.
Advisory tightening requires fresh evidence and a normal maintain decision from the
originating strategy; never override exits or amendments, widen stops, change TP,
or cross quote/mark/target. No order transmission. Samples are not continuous
market coverage; estimated protection is not guaranteed execution. Full-position
single-entry/exit episodes only; partial fill/reduction aggregation, provenance,
persistence and lifecycle wiring remain pending. Priors require replay calibration.

M15 validation: 243 tests passed in a combined isolated run (28 new + 215 prior).
M16 Loss Recovery Intelligence: immutable closed-episode reviews classified from
observed net/gross P&L, positive peak evidence and strategy-specific exit reasons.
Compact caller-supplied memory keyed by strategy family, version, direction and
native stable setup identity; duplicate trade IDs and future history rejected.
Failed setup IDs cannot repeat; numeric setup revisions must advance relative to
failed revisions on the same side. Candidate duplicates remain subject to M13.
Each strategy has its own consecutive-loss risk factors: first/repeated losses
0.85/0.60, 0.80/0.55, 0.80/0.55, 0.70/0.45, 0.70/0.45, 0.75/0.50 in registry order.
Nonnegative result resets the streak but not failed-setup history. Fresh candidates
use ordinary M13 scoring and M14 sizing, then only reduce the selected allocation.
No loss-dollar escalation, martingale, leverage change, quantity rounding up, or
SL/TP alteration; other strategies retain independent evaluation. No broker access.
Classification is evidence-based, not causal proof. Memory is in-process only;
verified episode/setup linkage, stable revisions, chronological complete history,
account identity provenance, persistence and replay calibration remain pending.

M16 validation: 268 tests passed in a combined isolated run (25 new + 243 prior).
M17 Independent Strategy Memory: explicit new SQLite research ledger, scoped to
one caller-supplied Delta India demo XAUTUSD account. Application ID and schema
version checked; foreign databases rejected. One immutable scalar row per closed
M15 episode with original setup ID, family/version, side, entry snapshot regime,
opening reference sessions, planned entry/SL/TP, actual fills, quantity, ATR,
fees/funding, risk, gross/net P&L, excursions, net peak and M16 loss classification.
No raw candle/quote duplication. Transactional idempotent retries; conflicting
trade ID rejected without overwrite. Indexed as-of queries prevent future closed
trade leakage in replay. SQL summaries by family/version and entry regime (or
all regimes), net expectancy via mean net R, profit factor, peak-weighted capture,
giveback, quote coverage and loss counts. Restore typed M16 Memory after restart.
Rollback journal, FULL synchronous commits, integrity check, tested interrupted
transaction rollback. All six actual planners covered. Synthetic 1,000-trade
ledger measured 360448 bytes (352 KiB), including SQLite indexes; actual growth
varies. No live database paths or migrations, no automatic parameter updates.
Closed fixed-quantity episodes only; true account/setup provenance, open-position
recovery, complete observation coverage, backup policy and live integration pending.

M17 validation: 289 tests passed in a combined isolated run (21 new + 268 prior).
M18 Macro Intelligence: optional offline point-in-time macro snapshot for DXY,
US 2-year and 10-year Treasury yields and scheduled/released economic events.
One-hour price/yield changes (55..65 minutes), 30-minute maximum age, timestamped
availability, source labels; DXY percent changes scaled by 0.25%, yield percentage
point changes by 0.05 (5bp). Fixed weights DXY 0.40, 2y 0.15, 10y 0.25, latest
eligible release surprise 0.20; directional signs are research priors, bounded,
not reweighted for missing data. Confidence is absolute net direction, not win
probability; coverage and event uncertainty reported separately. Economic
surprise uses pre-release consensus and caller-supplied positive scale; expires
after one hour, decays with age, simultaneous releases averaged. FOMC statements,
minutes and speeches provide scheduled event-risk context only. Event penalty
windows: 30 minutes before and 15 minutes after known scheduled/released events.
Six independent suitability pairs (directional / uncertainty points): 8/2,
9/3, 7/3, 6/2, 4/5, 7/3 in registry order. Optional M13 score adjustment bounded
within +/-10 points out of 100; retain original plan, mode, eligibility and
base score. M14 and M16 pass the optional context through; normal sizing and
recovery caps remain in force. Missing, stale, malformed or future evidence
contributes zero; evaluation fallback is neutral. No macro minimum score,
blanket trading shutdown, live data fetch or direct execution. Existing no-macro
path remains supported. Source verification, live feed adapters, calendar
completeness, point-in-time archival and historical calibration remain pending.

M18 validation: 317 tests passed in a combined isolated run (28 new + 289 prior).
Next: M19 strategy control panel, dashboard read models, shared data adapters,
persistent position ownership, replay and lifecycle integration; keep V2.2 frozen.

M19 Independent Strategy Control Panel: a separate, explicitly initialized demo
XAUTUSD settings SQLite registry with six modes (enabled/shadow/disabled per
family), independent risk multipliers (1..100% of base risk, default M14 weights),
revision compare-and-swap, no-op handling and compact actor/time/old/new audit.
Existing foreign/V2.2 databases are not migrated or initialized. All six initial
modes must be explicitly supplied during future commissioning; no live defaults.
The browser page, CSS and JS use same-origin requests, confirmed saves, revision
conflict refresh and paginated audit, with no optimistic runtime status.
The optional M19 route mount reuses the existing PIN-aware dashboard StrategyAPI
authorize method and StorageMaintenance same-origin/CSRF write authorization.
No independent listener or new credential mechanism. The base V2.2 branch has
an older Access-only API; do not mount M19 until the existing PIN-aware adapter
from the deployed dashboard is available and verified. No edits to PIN enrollment,
session storage, access config, V2.2 launcher or existing strategy policy.

Future dashboard integration (explicit release wiring, not performed):
construct Registry with a NEW provisioned V2.3 path and verified demo account,
initialize once with six explicitly approved modes, then construct
ControlAPI(registry, existing_pin_aware_strategy_api) and wrap the existing
dashboard handler with control_api.mount(handler, api, allowed_hosts=...).
Add a navigation link to /strategy-controls-v23 only after authenticated
acceptance. The API namespace /api/gold/v23/strategies is separate from V2.2.
No runtime change is implied by saving settings. research_inputs returns one
consistent revision/modes/weights snapshot for future M13/M14/M16 research calls.
Policy reads must not change existing position ownership or exit management.

M19 validation: 336 tests passed in a combined isolated run (19 new + 317 prior).
HTTP mount tests used a loopback server with a simulated existing PIN/owner/CSRF
adapter; real signed access/PIN session and browser end-to-end acceptance,
navigation wiring, production backend mount, account provenance and runtime
policy consumption remain pending. No deployment or existing database edits.
Next: M20 strategy analytics and dashboard read models.

M20 Strategy Analytics Dashboard: separate read-only M17 ledger reader using
SQLite mode=ro, query_only and one read transaction. Explicit demo XAUTUSD account
and schema validation; never initialize, migrate, or write to the learning or
settings database. Reports closed episodes with start-inclusive/end-exclusive
timestamps, as-of cutoff, up to 366 days, optional family and entry-regime
filters, IST daily realized net P&L and six family summaries. Gross/net P&L,
entry/exit fees, signed funding, wins/losses/breakevens, win rate (wins/all
closed trades), profit factor (undefined without net losses), mean MFE/MAE,
mean net R, positive-peak-weighted capture, giveback, quote coverage and loss
classifications. No records are distinct from zero P&L and unavailable evidence.
Gross/fill, net/cost, excursion and loss-label discrepancies are warning counts;
retain valid numeric recorded P&L, exclude structurally invalid records with an
explicit count. Missing quote samples warn about excursion coverage. No warning
affects trading, settings or strategy eligibility. No broker reconciliation or
account-wide P&L claim. Current registered versions only; unknown versions warn.
Authenticated page, JS/CSS and GET-only API reuse existing PIN-aware owner
authorization. Same-origin frontend, date presets/custom dates, strategy/regime
filters, KPI cards, daily P&L plot, strategy and retention/regime tables, warning
display and cross-navigation with M19. Mount alongside M19 using
analytics_api.mount(handler, AnalyticsAPI(Analytics(new_v23_ledger_path,
account_id=verified_demo_account, environment="delta_india_demo",
symbol="XAUTUSD"), existing_pin_aware_strategy_api), allowed_hosts=...).
Route /strategy-analytics-v23 and /api/gold/v23/analytics. No actual production
mount, credentials, auth changes or deployment.
M20 validation: 357 Python tests passed together (21 new + 336 prior);
read-only file preservation, M17 metric agreement, scope, dates, warnings,
HTTP authentication, and composition with M19 tested on temporary data and
a simulated auth adapter. Node/NodeJS not available in test VM; browser
runtime and actual signed-access/PIN acceptance remain pending. Live data
provenance, ledger completeness and open/partial episodes remain unverified.
Next: M21 position intelligence panel.

M21 Position Intelligence Panel: explicit read-only snapshot provider contract,
account-scoped to demo XAUTUSD. Reports originating strategy/version, entry
setup and regime, base/adjusted score, macro context, modeled risk, fill, mark,
planned/reported quantity, initial and reported SL/TP, chronological amendments
(proposed/observed/rejected), and advisory exit decision. Observed amendments
require an evidence reference; references are not independently broker verified.
M15 fixed-quantity sampled episode metrics show executable-side quote, entry fee,
estimated exit cost, signed funding, gross/net unrealized P&L, MFE/MAE, net R,
positive-peak capture, giveback and strategy-specific retention policy.
Missing/future/invalid evidence is unavailable or warning-only; complete flat
snapshot is distinguished from missing/incomplete data. Stale snapshots/quotes,
quantity disagreements, crossed brackets, stop loosening and inconsistent
amendment chains are display warnings, never execution gates. Invalid position
records are excluded from the display with warning. No settings or order writes.
Authenticated GET-only page, CSS/JS and API at /position-intelligence-v23 and
/api/gold/v23/positions reuse existing PIN-aware owner authorization. Optional
mount alongside M19/M20 using position_api.mount(handler,
PositionAPI(Monitor(trusted_snapshot_provider, account_id=verified_demo_account,
environment="delta_india_demo", symbol="XAUTUSD"), existing_pin_aware_strategy_api),
allowed_hosts=...). Cross-navigation between the three pages is included.
No default live provider, broker access or production dashboard wiring.
M21 validation: 378 Python tests passed together (21 new + 357 prior), including
all six ownership identities, M15 net P&L, long/short quote side, stale and
inconsistent evidence, read-only HTTP, simulated auth and composed routes.
Node/NodeJS unavailable in VM; browser runtime and actual signed-access/PIN
acceptance pending. Verified live position source, persistent open-episode
recovery, amendment provenance and partial-position support remain pending.
Next: M22 trade review system.

M22 Intelligent Trade Review: read-only M17 closed episode reviews, account
scoped to demo XAUTUSD. Records preserve original strategy/version, setup,
regime, direction, quantity, timestamps, actual fills and recorded costs/P&L.
Entry review measures adverse signed slippage (price, USD and ATR), signal
boundary-to-entry delay and planned net reward / modeled risk. Original
signal quality is not available from the compact ledger. Initial stop/target
review compares recorded gross MAE/MFE with fill-relative initial bracket
distance and actual exit price; does not infer order execution or adaptive
amendment effectiveness. M15 capture/giveback and net R, recorded exit reason
and M16 loss classification drive six family-specific evidence review prompts,
not automatic policy changes. Missing/invalid evidence produces warnings;
structurally invalid records are excluded from the page, inconsistent numeric
P&L retained as recorded, invalid excursion ratios suppressed. No execution
or settings authority. SQLite mode=ro and query_only, explicit schema/account
validation, no database creation or writes. Date filters (IST in browser,
half-open epoch interval), family, regime, outcome, loss label, exact trade ID,
as-of cutoff and bounded descending timestamp/trade-ID cursor pagination.
Authenticated GET-only page /trade-review-v23 and API /api/gold/v23/reviews,
with existing PIN-aware owner auth, CSS/JS, expandable individual reviews and
cross-navigation. Optional mount:
review_api.mount(handler, ReviewAPI(Reviews(new_v23_ledger_path,
account_id=verified_demo_account, environment="delta_india_demo",
symbol="XAUTUSD"), existing_pin_aware_strategy_api), allowed_hosts=...).
M22 validation: 396 Python tests passed together (18 new + 378 prior).
Includes calculations, all six feedback identities, date filters, tied-time
pagination, scope, readonly preservation, warning-only discrepancies and
HTTP route composition with M21. Simulated auth only. Node/NodeJS unavailable;
browser runtime and actual PIN acceptance pending. Full signal provenance,
closed-trade adaptive amendment history, partial-position review and independent
broker reconciliation remain pending. No live dashboard or engine deployment.
Next: M23 storage and system monitoring.

M23 Storage and System Monitoring: read-only Linux host resource snapshots
using statvfs, /proc/stat CPU counter deltas (minimum one-second interval),
and /proc/meminfo MemAvailable. Host-wide measurements, not engine-specific
CPU/RAM. Disk used/total excludes reserved blocks from used; available space
is shown separately. Explicit configured database file paths only (max 32);
stat regular files and SQLite WAL/SHM/rollback sidecars, compare logical and
allocated sizes, no SQL, recursive scan, cleanup, checkpoint or vacuum.
Symlink paths rejected. Bounded in-process growth cache (120 samples per file,
at most one retained sample per minute); hourly rate estimated over oldest
retained sample to current observation, minimum 60 seconds; negative growth
is permitted, history resets on restart/missing file/backward timestamp.
Inventory is partial and not whole-disk usage. File sizes may vary during
concurrent writes; no atomic filesystem snapshot.
Explicit demo XAUTUSD health provider supplies service status/restarts,
controller and market/scanner timestamps; no default live provider, service
management or broker verification. Missing/future/stale health data warnings
are isolated from host metrics. Initial configurable advisory thresholds:
disk 80% or less than 2 GiB available, CPU 90%, memory 85%, growth 100 MiB/h,
market/scanner/service age greater than 60 seconds. All diagnostics are
warnings only; no automatic deletion, service restart or trading shutdown.
Authenticated GET-only page /system-monitor-v23 and API /api/gold/v23/system
reuse existing PIN-aware owner auth. Same-origin page, CSS/JS, cross-navigation,
no client-supplied paths or action endpoints. Future optional mount:
system_api.mount(handler, SystemAPI(Monitor(account_id=verified_demo_account,
environment="delta_india_demo", symbol="XAUTUSD", disk_path=provisioned_path,
databases=approved_file_inventory, health_provider=trusted_health_provider),
existing_pin_aware_strategy_api), allowed_hosts=...).
M23 validation: 416 Python tests passed together (20 new + 396 prior).
Tests cover resource calculations, bounded growth, stale/missing/scope evidence,
read-only routes, and all five dashboard mounts. Full suite emitted SQLite
unclosed-connection ResourceWarnings; investigate fixture/connection lifetime
before release. M23 file-size monitor does not open SQLite connections.
Node/NodeJS unavailable; browser runtime and actual PIN acceptance pending.
No deployment or production data changes. Live provider, inventory provisioning,
historical persistent resource trends and engine-specific telemetry pending.
Next: M24 independent strategy testing.

M24 independent strategy validation: 110 new deterministic synthetic tests
(18 per family, plus two Trend Pullback cost-rounding boundary cases).
All six actual planners/managers exercised separately long and short across
entry/risk economics, adaptive SL/TP, exit/ownership, costs/invalid evidence,
regime/arbitration/allocation, profit retention, loss recovery and all five
regime score priors. Two fractional-tick fee break-even tests initially
failed; corrected Trend Pullback cost candidate rounding toward profit
without changing structural buffer, thresholds or bracket feasibility checks.
Baseline reproduced 16 SQLite ResourceWarnings from test fixture connection
lifetimes; explicitly close connections while retaining transaction scopes.
Final combined run 526/526, zero emitted ResourceWarnings (Python 3.13.5).
See M24_TEST_REPORT.md for family-level results, methodology and limitations.
No historical performance claim, production data changes or deployment.
Next: M25 historical backtesting.

M25 historical replay: historical_backtest.py and backtest_features.py provide
independent demo-only XAUTUSD portfolios, chronological completed-bar inputs,
next-open fills, risk and margin cap checks, conservative gaps and both-bracket
resolution, native strategy SL/TP/exit proposals effective after close, explicit
fee/spread/slippage/funding scenarios, realized P&L, MFE/MAE, sampled drawdown,
profit factor, regime and cost summaries. Missing true trade-print tape means
VWAP and ORB cannot be evaluated on candle-only data. No synthetic substitute.
Existing archive inspected in mode=ro; 6,045 contiguous 5m bars, 17 simulated
closed trades in baseline (11 pullback, six direct structure breakout).
Swing/expansion produced no eligible trades. Separate doubled-cost sensitivity
reported. See M25_BACKTEST_REPORT.md and M25_BACKTEST_SUMMARY.json for actual
replay evidence, assumptions and limitations. 18 new tests and 526 previous
tests passed together (544/544), zero emitted ResourceWarnings. No live adapter,
production data changes, or deployment. Next: M26 walk-forward validation.

M26 rolling walk-forward validation: fixed-policy training-reference runs
and disjoint evaluation folds with earlier feature-only warmup, isolated
capital/positions, slice-bounded causal replay and fold boundary checks.
Advisory sample counts, train/evaluation expectancy comparisons, cost stress,
pooled nonoverlapping evaluation and regime summaries, worst fold drawdown.
Same M25 archive fingerprint (previously examined, not untouched holdout).
Four full folds, 3,456 evaluation bars, 141 unused tail; three Trend Pullback
and six Structure Breakout simulated evaluation trades. All families lack
robustness evidence. No tuning, forced trades or deployment. 12 new + 544
previous tests passed (556/556), zero emitted ResourceWarnings. See
M26_WALK_FORWARD_REPORT.md and M26_WALK_FORWARD_SUMMARY.json.
Next: M27 shadow trading validation.

M27 persistent independent shadow simulator: dedicated identity-bound SQLite
snapshot and closed trade/review records; native planners/managers, modeled
next-open fills, warning-only input diagnostics, M15 close-sampled profit
protection after native decisions, M16 loss classification and reduced risk,
restart recovery, bounded history, read-only performance report. No broker,
service or live runtime authority. Archive pilot 1,584 observations, reopened
halfway and after completion; four pullback and two structure trades, two
candle-based families without trades, two tape-dependent families unmeasured.
569/569 tests passed (13 new + 556 prior), zero emitted ResourceWarnings.
See M27_SHADOW_REPORT.md and M27_SHADOW_SUMMARY.json. No live forward feed,
production DB provision, dashboard mount or deployment. Next: M28 full system
integration.

M28 full system integration: integration.py composes the six native strategies,
M13/M14/M15/M16/M17/M18/M19 controls and intelligence with M27 persistent
shadow lifecycle. Independent family portfolios and single-owner shared
arbitration lane, separate ledgers, causal common features with session VWAP
mapping, warning-only projection diagnostics, shared policy and optional
five authenticated dashboard mounts. Archive pilot 1,584 observations per lane,
six simulated closed trades and matching M17 records each; restarted halfway
and final state recovered. 585/585 Python tests passed (16 new + 569 prior),
zero emitted ResourceWarnings. No live forward feed, production auth
acceptance, exchange orders or deployment. See M28_INTEGRATION_REPORT.md and
M28_INTEGRATION_SUMMARY.json. Next: M29 consolidated release packaging.

M29 consolidated offline release candidate gold-v23-rc.1: explicit 81-file
payload inventory plus manifest, deterministic 704,485-byte ZIP, SHA-256
integrity checks, standard-library dependency preflight, strict demo config,
bounded archive and supplied-observation adapters, quiescent isolated V2.3
SQLite restore rehearsal, optional existing authenticated dashboard mounts,
advisory storage budget. 598/598 tests passed from extracted package (13 new
+585 prior), zero emitted ResourceWarnings. Actual 864-bar archive subset
rehearsal and restored state/learning coverage verified, source hashes
unchanged. See RELEASE_RUNBOOK.md, RELEASE_MANIFEST.json,
M29_RELEASE_REPORT.md and M29_RELEASE_SUMMARY.json. No exchange execution
adapter, independent signature, live forward feed, production PIN/browser
acceptance or V2.2 operational migration. Not deployed. M30 operational
acceptance prerequisites remain; no automatic activation.

M30 operational readiness supplement (no deployment): scoped read-only
completed-bar adapter, local ownership evidence and normalized comparison,
existing PIN-aware auth compatibility, immutable RC.1 signing-statement
preparation and quiescent isolated restore checks. 609/609 tests passed
(11 new +598 prior), zero emitted ResourceWarnings. Current archive check
11/12 contiguous candles; local owner records match, 49 closed and four
unverified-flat episode statuses. Installed auth method fixtures passed for
five modules; actual PIN/browser and independent broker evidence unavailable.
RC.1 digest unchanged, unsigned review statement only. See
M30_READINESS_REPORT.md, M30_READINESS_SUMMARY.json,
M30_READINESS_RUNBOOK.md and M30_SIGNING_STATEMENT.json. Frozen V2.2
observation remains intact. Operational adapter, real evidence, signature,
migration/rollback and deployment approval remain pending.

Demo execution bridge supplement: normalized evidence/wire contract,
durable strategy-owned execution journal, native adaptive management,
explicit legacy Delta India Demo client binding, injected-transport tests,
fee-based close records and restart loss-recovery memory. 627/627 tests
passed (18 new +609 prior), zero emitted ResourceWarnings. No real client
constructed or invoked. See EXECUTION_BRIDGE_REPORT.md and
EXECUTION_BRIDGE_REVIEW.json. Raw authenticated broker normalization,
exclusive runtime ownership, operational feed, M17/actual dashboard
projection and deployment acceptance remain pending. RC.1 unchanged;
no activation, exchange orders or deployment.

Operational binding supplement: read-only DeltaDemo evidence normalization,
linked fill replay, local ownership lease, completed archive/native allocation
preview, persistent observed protective IDs and separate authenticated
execution-journal projection. 638/638 tests passed (11 new +627 prior),
zero ResourceWarnings. No real authenticated broker request or exchange
mutation. Actual venue/ownership acceptance, native live management,
M17/dashboard integration and cutover remain pending. See
OPERATIONAL_BINDING_REPORT.md and OPERATIONAL_BINDING_REVIEW.json.
No deployment or activation; original RC.1 and V2.2 unchanged.
