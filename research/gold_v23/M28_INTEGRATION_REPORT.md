# Gold V2.3 — M28 Full System Integration

Date: 2026-12-14 IST. Baseline: 7329065ef3b87c5886fe30e017766da9bf1bc54e.
Scope: isolated Delta India Demo XAUTUSD simulation only. No deployment,
exchange orders, service changes, V2.2 policy updates or operational DB writes.

## Composition

M28 integration.py composes the six native strategies, M13 arbitration,
M14 risk allocation, M15 close-sampled retention, M16 recovery classification
and reduced risk, M17 persistent compact learning ledger, M18 macro context,
M19 strategy settings, M21 position ownership and M20–M23 read-only dashboard
modules through the M27 shadow lifecycle. Default standalone M27 behavior
remains supported, and its original regression tests pass. No order API or
exchange client added.

Dedicated v23-integration-* directory, two separate shadow databases, two
separate learning ledgers and one shared settings registry. All bind demo
scope and account identity. The independent comparison lane runs each enabled
or shadow family as its own hypothetical portfolio; per-family arbitration
and allocation, never pooled capital. The shared simulation lane arbitrates
enabled candidates across families and permits at most one pending or active
owner across all six. Shadow candidates can rank but cannot win the shared
lane; disabled candidates cannot open. Shared capital equals initial equity
plus realized P&L across its six attribution records, with its own marked
equity and sampled drawdown. Per-family shared equity fields are attribution
bookkeeping, not six additional shared accounts.

Settings and risk weights sampled at observation processing; pending entries
recheck the current mode and cannot increase their original budget on a
later weight increase. Lower weight tightens the original cap. Existing
positions remain under their originating manager even if disabled. Last
valid policy retained on read failure, warning only. No new proposal if no
policy evidence exists. Archive settings reflect research configuration at
processing time, not historical operator settings.

NativeAdapter supplies common causal features. A separate optional session
VWAP mapping preserves ORB's exact reference session alongside UTC-day VWAP
for mean reversion; M13 consistency verifies the correct session. No fake
VWAP or incomplete tape substitution. Integrated entry proposal uses modeled
bid/ask instead of reference close, and explicit conservative round-trip
cost estimates in M13/M14. M25 actual simulated fill accounting does not
subtract adverse execution twice. Recheck quantity, brackets, economics,
risk and margin at next modeled open. M16 loss review memory reads the
originating lane's committed close records, not the other lane. Macro
evidence is caller-supplied and must be known by the feature boundary;
missing, future or malformed evidence is neutral with warnings. Scores are
heuristics, not probabilities.

Retain the M27 next-open fill model, atomic per-observation commits, native
SL/TP/exit decisions and retention overlay priority. Persist owner,
entry features, risk/score/policy metadata, amendments and last decision.
Separate lanes commit independently, not one distributed transaction. Retry
the exact latest observation after partial failure; no double fills. Late,
missing or conflicting observations warn; missing intervals are not invented.
Projection uses the actual closed simulated M15 episode, matching candidate
and entry snapshot. M17 record is idempotent. Projection failures are
warnings, not trading gates; explicit sync or next eligible observation
retries. Coverage mismatch is visible on analytics/review endpoints.
Projection currently scans closed records on sync; bounded history, but
trade records grow and sync/report scaling remains future work.

## Five dashboard modules

Optional mount(base, existing_api, lane=...) composes the existing authenticated
settings, analytics, positions, reviews and system monitoring routes.
The caller chooses one lane per mounted handler, default shared. Both lanes
are available through separate configured mounts, not a new browser lane
toggle. The existing PIN-aware owner auth and CSRF checks are reused;
no replacement authentication. Settings are shared research policy only.
Analytics/review consume the chosen lane's M17 close-sampled evidence and
label their source as isolated shadow. Position panel derives owned open
positions and simulated amendment references from that lane, never broker
orders. System page monitors the five dedicated DB files and host statistics,
with supplied shadow observation freshness, not live scanner/service claims.
Coverage diagnostics are advisory. Actual browser/PIN acceptance on the
deployed dashboard and live service adapter remain unverified.

## Archived integration pilot

Same 1,584 completed five-minute XAUTUSD bars as M27:
2026-11-29 14:40 IST to 2026-12-05 02:40 IST, start-inclusive/end-exclusive.
Read-only archive fingerprint:
45ba07f58baa4bfdcdd53d4831d37390feb54f9f2d64b9a22ccd91963119c6cb.
Previously examined archive, not genuinely forward observation. All six modes
explicitly enabled in the isolated fixture; default M19 risk weights. Reopened
both engines after 792 observations and again after completion; both final
reports identical after reopening. Every observation processed in both lanes.
Each lane's M17 ledger has exactly six records, matching its shadow history
with no projection coverage discrepancy. No historical macro dataset supplied;
neutral macro context with warnings. No actual live market feed.

Model assumptions: initial USD 1,000 per independent family and USD 1,000
total shared lane; 1% equity risk, 20% margin, 20x nominal leverage, tick 0.01,
0.001 units per contract, 10,000 contract cap. Commission 1.1 bps/side,
half-spread 0.25 bps/side, adverse slippage 0.5 bps/side, prorated conservative
funding 1 bp/8h; modeled, not verified historical exchange fees.

| Strategy | Independent trades/wins | Independent net USD | Shared trades/wins | Shared net USD |
|---|---:|---:|---:|---:|
| Trend Pullback | 4/3 | +3.168016 | 4/3 | +3.162651 |
| Swing Continuation | 0/0 | N/A | 0/0 | N/A |
| Structure Breakout | 2/1 | -2.438922 | 2/1 | -2.442389 |
| Volatility Expansion | 0/0 | N/A | 0/0 | N/A |
| VWAP Mean Reversion | unavailable | N/A | unavailable | N/A |
| Opening Range Breakout | unavailable | N/A | unavailable | N/A |

Independent portfolio P&L sums to +0.729094 USD across six hypothetical
accounts. Shared ending equity 1000.720261 USD, net +0.720261 USD, maximum
close-sampled drawdown 11.517285 USD (1.1451%). Do not combine lane totals.
Each lane recorded 22 native stop updates (21 pullback, one structure),
zero target changes, zero retention overlay amendments, two recovery-reduced
pending plans, zero remaining open positions or pending entries. Controlled
tests exercise native adaptive targets and retention even though the archive
did not. VWAP/ORB lacked complete trade-print evidence; other two families
generated no qualifying entries. Six trades per lane are too few for
profitability/robustness claims. M27 and M28 use different allocation and
entry proposal rules; differences are not out-of-sample improvements.

File sizes at pilot end: shadow-independent 303,104 bytes; shadow-shared
303,104; learning-independent 20,480; learning-shared 20,480; settings
16,384; total 663,552 bytes (648 KiB). Not a storage growth guarantee.
Raw archive and temporary databases not committed.

## Regression

16 new methods + 569 previous = 585/585 passed, zero emitted ResourceWarnings.
All six long/short native planner–M13/M14–persistent shadow–M17 paths,
restart, macro score adjustment and missing/future evidence, mode semantics,
one shared owner vs independent portfolios, pending risk reduction, recovery,
retention, session VWAP alignment, actual close records on composed HTTP
routes, simulated auth/CSRF, warning-only projection failures, lane rollback
and retry, scope separation and shared capital bookkeeping.
M27 native SL/TP long/short suites remain passing. Actual auth fixture is not
a production PIN test. M28_INTEGRATION_SUMMARY.json contains archived pilot
results and assumptions.

Reproduce:
    PYTHONDONTWRITEBYTECODE=1 python3 -W always::ResourceWarning -m unittest discover -s research/gold_v23/tests
    PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s research/gold_v23/tests -p test_integration.py

## Remaining release work

No real forward feed or genuine unseen validation, complete trade-print data,
verified macro/fee provenance, tick-level execution, broker adapter or actual
exchange order verification. Not a live trading engine or deployment package.
No production PIN acceptance/browser rendering tests. Two-lane transactions
and learning projections can diverge temporarily; replay retry and explicit
sync required, no automatic shutdown. Stable native setup identity provenance
and longer-running resource/load tests remain unvalidated. M29 consolidated
release packaging and acceptance next; V2.2 stays frozen.
