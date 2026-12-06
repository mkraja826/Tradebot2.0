# BTC V3.2 deployment acceptance — evidence at 2026-12-06

## Observed historical wallet reconciliation

Read-only authenticated BTC demo observations from Dec 3 UTC onward:
27/27 commission rows match fill UUID and fee; 27/27 match GST decomposition;
13/13 cashflow rows match signed contract quantity and entry/exit price formula.
Six funding credits total USD 0.57973001. Each maps to exactly one of the six
scheduled funding snapshots crossed by the 13 closed episodes. Observed posting
delay about 292 seconds. These are observations, not a finality guarantee.
The additional Dec 1 cashflow and the later open-position commission explain
the earlier scope mismatch. No historical recovery state has been bootstrapped.

Reference: https://www.delta.exchange/support/solutions?articleId=80001183756
The published schedule describes BTCUSD 8-hour snapshots and asynchronous
posting, with an approximate 5–10 minute log delay; it is not an SLA.

## Release requirements

- Latest candidate CI and all regression/authorization tests pass.
- Verify the actual demo product funding interval independently. Obtain an
  authoritative posting-completeness rule or explicitly review an alternative
  provisional accounting policy. The latter is not implemented in this PR.
- Commission the finality/episode provider: stable flat boundaries, owned
  entry/exit IDs, initial monetary risk, ledger coverage and trusted
  market-recovery evidence. No generic true callbacks.
- Confirm full historical mark/candle and feature evidence for stop replay;
  if unavailable, explicitly review an alternative forward demo validation.
- Wire the runtime, provider and V3.2 execution policy as one account-bound
  dependency set. Default service remains V3.1. No automatically enabled flag.
- Prepare distinct V3.2 acceptance artifacts and revision-bound authorization.
  The generic V3.1 grant does not authorize V3.2.
- Prefer a verified flat cutover. Do not liquidate a current position to make
  the cutover possible. Preserve the exchange-side bracket and Gold isolation.
- Verify disk capacity, backup/rollback, service identity, and immutable
  candidate revision before cutover; no automatic restart from this document.
- After explicitly authorized deployment, verify service revision, demo
  account binding, protection, exact size, recovery state, and no foreign
  orders. Revert only with a documented safe position/journal recovery plan.

## Decision needed

The strict policy requires verified funding finality before reduced risk is
computed for a new entry. Exchange support does not publish an absolute
posting deadline. Do not replace evidence with an arbitrary waiting time.
A possible separate design is conservative provisional recovery based on
verified fill gross minus commission, with funding adjustments reconciled
later and no risk restoration based on unverified funding. That is a
material policy change requiring review and tests; not approved by this note.
