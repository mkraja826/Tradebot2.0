# Gold V2.2 — M1 integration contract
Tracking: #159. Development only; no live changes.
Baseline Gold: bfb51cca0349ed4739e640957e09fbd35f5791a4. Development parent: 1f8ff55eb4509be3dd04fe2c11e32a6c1942f068. Source lives under releases/gold-management-amendment/source/recover_trading/. Matching blobs were observed at both revisions for gold_v21_scoring.py, gold_v2_mark_controller.py, gold_v2_mark_entry.py, gold_v2_mark_model.py and gold_v2_management_adapter.py.

## Portfolio
Stable family IDs (proposed interface, not active settings):
| ID | Strategy | Initial candidate mode | Inputs |
|---|---|---|---|
| mark_trend_pullback | Trend Pullback | enabled | existing closed mark bars |
| mark_swing_continuation | Swing Continuation | enabled | existing closed mark bars |
| mark_structure_breakout | Structure Breakout | enabled | existing closed mark bars |
| mark_volatility_expansion | Volatility Compression & Expansion | shadow | validated closed bars |
| mark_vwap_mean_reversion | VWAP Mean Reversion | shadow | authenticated/verified trade-volume data, not mark volume |
| mark_opening_range_breakout | Opening Range Breakout | shadow | closed bars and versioned session calendar |
Both LONG and SHORT for each. Excluded entry families: mark_breakout_retest, mark_range_rejection, mark_rsi_reversal. Preserve historical provenance and existing open episode management. Initial modes are proposed for review; not authorization to deploy.

## Actual integration map
- gold_v2_mark_runtime.Loop: collects reference data, drives MarkController, existing EntryGate and owner lock. Keep one XAUTUSD demo controller.
- gold_v2_mark_model.evaluate_mark: checks corroborated closed mark data on existing timeframes and builds candidates (family, direction, atr, reference_close, stop_distance_atr_hypothesis, target_distance_atr_hypothesis). Existing three signal definitions unchanged. New missing input affects only its dependent strategy. VWAP cannot pretend mark bars contain traded volume.
- gold_v21_scoring.score and selected_reference: strict family allowlist, version, direction, timeframe confirmation, macro context, score/margin, allocation tiers. Existing scorer rejects new IDs. Use explicit versioned adapter and offline parity fixtures; do not silently relax existing thresholds or count correlated candidates as independent. Do not let shadow/paused signals influence executable scoring. Removal of old families necessarily can change aggregate scoring, so compare retained signals and scoring with the same eligible candidate set rather than promise identical results on all old reports.
- gold_v2_mark_entry.plan_mark/prepare_mark: retain existing broker, quote, account and mark geometry checks. Do not add direct order paths. Existing selected entry family and score provenance must survive.
- gold_v2_mark_controller.MarkController.entry_cycle: verify account, synchronize terminal entries, check unresolved episode/order/management, then prepare. Persist selected strategy ID and policy revision in reserved entry provenance before dispatch, and bind dispatch to a valid policy snapshot. Do not allow concurrent policy edits to cause an unapproved new entry. Define deterministic attribution; no duplicated P&L.
- gold_v2_controller.Controller._dispatch_prepared: existing durable reservation and DemoExecutor. Existing manage_cycle uses evaluate_episode and ManagementExecutor. No strategy mode or reporting dependency may interrupt existing positions' protection.
- gold_v2_mark_controller.management_report: keep completed demo mark bars and existing 500/201-bar historical-anomaly fallback restrictions.
- gold_v2_management_adapter.evaluate_episode: retain reconciled ownership, original stop/target geometry and existing lifecycle checks. Preserve management_lifecycle, management_executor, management_shadow and receipt checks; verify actual adaptive stop/TP behavior separately from code presence.
- gold_v2_episode and gold_v2_recovery: preserve complete broker evidence, terminal warnings and unresolved exposure checks; no fabricated attribution.
- Dashboard: separate authenticated entry-mode endpoint from read-only analytics. Persist policy revisions, audit owner changes, retain last valid reviewed policy on dashboard outage, enforce new-strategy approval before enabling; expose confirmed state. Preserve global entry gate authority. Dashboard inventory and interface audit still pending.

## Accounting boundary
One realized trade episode per executed entry, immutable primary strategy, supporting strategies informational, deduplicate fills, signed funding and fees, partial exits combined. Verified wins/closed verified count, breakeven included in denominator; unknown financial outcomes separately visible with coverage. Shadow metrics separate. Reporting discrepancies, unknown historical attribution, unavailable analytics are warnings only, not entry-gate inputs. Real unknown orders/positions/protection still require existing reconciliation safeguards.

## Acceptance / next work
M1 remaining: inventory dashboard backend and active configuration without secrets, record data coverage and actual module/entry-policy flags, baseline replay fixtures, verify branch parent and release packaging. M2: research-only isolated deterministic candidate modules plus unit tests; no controller or active deployment changes. M3/M4/M5: review policy and accounting contracts, authenticated controls, analytics and UI. M6/M7: out-of-sample, cost and fault-injection evidence; no promotion based on assumed profitability. M8: separately approved signed release, checkpoint, rollback, postdeploy verification and separate authorized resume. No forced trades.
