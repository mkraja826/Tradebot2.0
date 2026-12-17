# M04.01 candidate lifecycle audit
Scope: offline Gold demo candidate, no deployment.
- Journal.entry rejects f.boundary <= last_boundary. Five-minute completed candle fence applies across all strategies. An early exit can therefore wait almost five minutes, even if another strategy qualifies. Deterministic client ID uses boundary, family and side. Preserve this fence until M04.04 introduces scoped deduplication.
- Runtime._cycle previously returns immediately on durable closure; Runtime.run waits remainder of 15-second default scan interval. Fixed: explicit closure rescan flag causes immediate new full observation, not reuse of closure snapshot.
- Journal.cancel_reserved retains last_boundary even for never-attempted reservation. This may suppress a valid signal until next boundary; changing reservation identity semantics deferred to M04.05.
- Unknown/attempting submissions preserve ownership. Do not release solely on flatness; terminal evidence required. M03 retains verified filled entry and defers historical accounting.
- No fixed cooldown found in the inspected Journal.entry and Runtime cycle paths. Existing calendar, policy, freshness, market geometry and ownership checks unchanged.
- Runtime still requires multiple broker reads and market history; timing improvement is an offline control-flow result, not measured exchange latency.
- Same-candle re-entry and strategy-specific deduplication not implemented in this step.

## M04.05
Atomically expire never-attempted reservations before broker reads. Recovered entry dispatch rechecks current exposure inside the existing entry window. Ambiguous attempts remain fenced. Existing global candle restriction retained; M04.04 deferred until before M13 integration. Correct integer-second comparison for fractional exposure timestamps.

## M04.06
Fresh post-closure evaluation traverses all six strategy families. Isolate per-family evidence or signal exceptions and discard invalid family batches, preserving healthy candidates. Remove duplicate persisted recovery-memory read at runtime; Journal.entry remains the authoritative verified-review reader. No same-candle restriction change.

## M04.07
Bounded in-memory cycle metrics, monotonic re-entry and dispatch timing, rejection counters, read-only historical closure latency from verified timestamps. Unknown exchange exit remains unknown; counters reset at restart. No new broker reads or analytics writes. Analytics exceptions warning-only. Same-candle restriction remains deferred.
