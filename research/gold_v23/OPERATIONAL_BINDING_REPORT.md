# Gold V2.3 operational binding — development acceptance
Baseline cf01bf202e36455bd498be4f816a573181d72d31, December 14, 2026.
No deployment, service change, activation, authenticated exchange request
or order submission occurred in this increment.

## Implemented
broker_observation.py: caller-injected existing DeltaDemo type, exact demo
endpoint, wallet owner/product checks, USD vanilla XAUT contract, complete
bounded paginated order and fill reads, duplicate/cursor rejection, scoped
entry receipts and linked terminal reduction receipts, replay from reserved
flat anchor through fill new-position quantities. Read-only numeric lookup
of previously observed protective orders; no arbitrary position adoption.
Current position and order reads repeated to detect changes; this is not
an atomic exchange snapshot. Leverage must be supplied explicitly from
verified venue evidence, funding requires a scoped complete supplied
settlement record. Neither is independently authenticated by the adapter.
If funding is missing, no closed P&L or learning is invented. Read errors
report sanitized warnings. No credentials, client construction or network
mutations. Tested against offline fake responses, not authenticated exchange.
Strict schema may require adaptation to actual venue responses.

operational_preview.py: dedicated local flock lease, journal scope, read-only
completed archive windows, current normalized quote and capital, native
strategy candidate preview, M13/M14/M16 risk allocation, strategy registry
and persistent local recovery memory. No staging or dispatch in runtime.
Reuses execution bridge observe lifecycle on supplied evidence and records
matching observed protective IDs against the owner across restart.
Known protective IDs are observed position-level evidence, not independently
verified venue parent-child links. A close before first protective observation
can remain unattributed. Local process lock covers cooperative workers in one
isolated namespace only, not the actual account or V2.2. No cutover performed.
No scheduler, live subscription, entry activation or management mutation.
The native open-position runtime management/retention update binding still
needs original setup context and actual quote/feature sampling. NativeAdapter
archive feature construction has prior limitations (no complete tape, modeled
costs and caller-provided evidence). Actual feed provenance unverified.

operational_projection.py: separate PIN-aware read-only JSON route with six
strategy rows, dated attributable closed-trade records, realized net/gross,
fees, funding, win rate, profit factor, loss labels and owned position
snapshot. No raw account or order IDs exposed in the projection. No mixing
with M17 shadow data. Reuses persisted bridge M16 reviews; unknown MFE/MAE,
capture and unrealized net remain null. Missing attribution is a warning,
not a zero P&L trade. Unattributed rows lacking timestamps reported separately.
No production page or dashboard mount installed; actual M17/live dashboard
integration and late funding attribution repair remain pending.

## Tests
638/638 complete Python regression tests (627 previous + 11 new);
zero emitted ResourceWarnings. Offline contract fixture tests scoped flat
read, missing leverage, foreign account/exposure, repeated cursor,
completed feed preview and gaps, lease exclusion/release, owned entry fill
replay, invalid chain/unowned exit, linked close with explicit settlement,
durable protective lineage across restart, unknown funding, and read-only
authenticated HTTP projection. Fixture acknowledgments are local callbacks;
the fake client exposes only audited reads. Existing RC.1 remains immutable.
No actual exchange acceptance or real trading outcomes inferred.

## Actual read-only operational audit
At epoch 1797249303, the existing archive supplied 9/12 contiguous requested
completed XAUTUSD bars, latest completed candle age 903 seconds. Missing
interval and freshness warnings; no venue provenance or trade tape verified.
Both local V2.2 owner records agree; latest observed statuses 49 closed,
4 flat_attribution_unverified, 53 total. No current broker flatness claim.
Admin health at 1797249322: running, 0 restarts, runtime age 9.62 s,
QA age 6.62 s, controller no_candidate, execution readiness unconfirmed.
Independent broker evidence inventory at 1797249325: packet_unavailable.
No change to the existing Dec 13–20 V2.2 observation period.

## Remaining acceptance before an exchange-capable package
Real authenticated read-only client/venue schema and independent evidence;
verified leverage, funding, product and protective linkage; cross-version
exclusive account handover and current position ownership; original setup
and native management/retention runtime binding, live forward market feed,
late attribution, actual excursions and full dashboard/M17 integration;
operational crash/rollback rehearsal and owner PIN/browser acceptance.
Then package the complete candidate, independent review/signing and explicit
deployment approval. This supplement is not a complete operational release
and must not be activated as one. Seven-day V2.3 testing has not started.
