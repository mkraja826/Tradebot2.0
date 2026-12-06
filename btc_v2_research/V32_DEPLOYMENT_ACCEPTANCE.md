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
  authoritative posting-completeness rule for final reconciliation; the
  operator-approved provisional policy below is implemented for entry sizing.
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

## Approved provisional accounting policy (2026-12-06)

The operator approved verified closed-fill gross P&L minus commissions for
immediate conservative recovery sizing. Pending funding does not block the
next otherwise eligible demo entry. This does not waive ownership, complete
broker-fill coverage, account binding, flat state, or execution authorization.

`ProvisionalCheckpoint` and `ProvisionalRuntime` implement this separate mode.
The existing strict checkpoint cannot be mixed with it. Bootstrap remains
explicit and requires a reviewed, fully reconciled flat baseline. Funding
remains unknown until independently reconciled. Final settlement adjusts the
same ordered episode exactly once; a funding credit cannot erase an earlier
provisional loss reduction. Only verified positive closes with qualifying
market recovery restore risk, and no restoration is allowed with unresolved
funding records in the tail. A bounded pending backlog (1,000 episodes)
and late-fill changes withhold entry pending reconciliation, not protection.

The entry-critical refresh has no funding network dependency. A separate
commissioned audited provider must supply fully verified funding settlement
prefixes; no provider is invented here. The source and safe scheduling of
funding reconciliation, baseline bootstrap, candidate runtime composition,
stop-loss evidence, and deployment acceptance still require commissioning.
No default service enables provisional execution. V3.2 grant scope explicitly
binds the new accounting mode. This branch is not deployed.
