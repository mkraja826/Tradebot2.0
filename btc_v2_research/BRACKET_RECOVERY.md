# Filled-parent bracket recovery correction

Read-only Demo commissioning established that a positively acknowledged filled
entry can return `order_not_found` from the client-ID lookup while its confirmed
numeric order ID remains readable. Native SL/TP children use timezone-qualified
ISO timestamps. The old recovery code used the client lookup and interpreted
child creation times only as numeric microseconds, so it left matching children
unowned. Separately, health sent an SL+TP pair to a legacy single-stop validator
and reported an ambiguous structure.

The correction reads only a confirmed entry acknowledgement from the existing
account-bound journal, re-reads that exact numeric parent ID with authenticated
GET, and verifies account, order ID, client ID, symbol, side, quantity and attached
bracket prices. It reuses the broker journal's timestamp parser. Both children
must still be unique, full-size, reduce-only, opposite-side, mark-triggered and
match the original exact prices and entry time window. Missing acknowledgements,
foreign/mismatched parents, unknown children, invalid timestamps and read failures
stay blocked. Failures emit bounded reason/stage/error-type diagnostics without
HTTP response bodies, credentials or request headers. There is no write retry.

Runtime health and recovery now share the existing whole-position SL/TP checks.
The legacy single-stop takeover contract remains unchanged. Structural inspection
does not claim ownership, identity verification or execution permission.

Regression fixtures use synthetic accounts and prices. They reproduce the closed
client-ID failure and ISO children, reopen the journal, verify durable ownership
without another order submission, and reject missing/changed parent evidence,
foreign accounts, bad timestamps and invalid protection. Raw live evidence is
retained privately on the VM, never committed here.

Deployment requires a new exact-revision authorization. Do not relabel this code
as the already approved release, hand-edit live ownership rows, cancel/recreate
the existing broker protection or reuse an incompatible execution grant. Recheck
the current position and original child order IDs/prices before a BTC-only restart.
Gold, Admin and dashboard are outside this correction.
