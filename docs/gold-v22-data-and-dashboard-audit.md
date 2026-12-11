# Gold V2.2 — M1 data and dashboard audit
Development branch only; observed baseline on 2026-12-12 IST. No deployment or service changes.

## Observed evidence
- Active release inventory reports Gold mark demo service running from bfb51cca0349ed4739e640957e09fbd35f5791a4; Admin source checkout verified at 1f8ff55eb4509be3dd04fe2c11e32a6c1942f068. Hybrid and six-shadow services also active; these are not proof of additional execution controllers.
- The later authenticated postdeploy check returned backend_unavailable_or_unverified with no checks. Do not infer fresh execution readiness from process presence. Investigate separately, read-only first; do not alter live services as part of V2.2 development.
- gold_v2_mark_aggregation.collect explicitly sets volume=0 before normalization. Mark candles cannot supply traded-volume VWAP. Obtain a separately identified and validated traded-price/volume feed (actual trade tape or documented candle volume), with product, source, coverage, closed-bar timing and unit verification. Do not silently substitute zero, mark-price volume, or a different asset.
- gold_v2_engine.Bar and quality expect closed UTC epoch close timestamps, oldest first. Volatility strategy can reuse this price interface; no independent availability or profitability claim yet.
- gold_v2_entry_hours.entry_pause_reason uses America/New_York dates and a static NYSE full-holiday calendar for 2026–2028. It is a global entry-hours rule, not an ORB session definition. Preserve it. ORB requires explicit session anchor, range duration, holiday/early-close calendar, DST conversion and closed-bar completeness. Session parameters remain research hypotheses requiring review.
- gold_v2_mark_runtime uses observe_mark, separate reference product/ticker checks and an existing EntryGate; preserve this path.
- Service inventory reports recover-dashboard-current-export.service failed; wallet-export inactive/dead, chart-feed and reference-feed active. These are service observations only. Dashboard exporter failure diagnosis via service_diagnostics was rejected (release request failed); exact dashboard API/auth implementation remains unverified. GitHub default-branch code search returned no results, and bounded checkout path inventory did not return usable output. Do not claim API integration or exporter repair.
- No real-trade validation of the new strategies exists; historic aggregate signals do not prove profitability.

## M2 design constraints
1. Volatility Compression & Expansion: deterministic closed-bar research candidate using past-only compression baseline and subsequent expansion; no existing entry scoring or management changes during module development.
2. VWAP Mean Reversion: offline algorithm with explicit verified traded-volume input contract; reject missing or unusable volume for this strategy only. Validate source provenance before shadow/live eligibility. Distinguish exact trade VWAP from candle-based approximation.
3. Opening Range Breakout: offline candidate with explicit timezone-aware session window from reviewed calendar, no incomplete opening range and no future bars. No modification of global entry hours.

## M1 remaining
Dashboard source/API inventory, exporter diagnosis, historical data coverage for price/volume/session inputs, baseline replay and live-readiness recheck. These gaps do not prevent isolated research module development, but do prevent declaring M1 fully complete or integrating/deploying a new live engine. Preserve existing release, protective management, risk, reporting epoch and signing/rollback process. Reporting faults remain warning-only; actual order, position and protection uncertainty remains subject to existing safety checks.
