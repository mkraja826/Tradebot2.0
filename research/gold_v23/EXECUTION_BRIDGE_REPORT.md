# Gold V2.3 — demo execution bridge acceptance

Baseline development revision: 2e430657b94bf63d34007603caa34d07c3c06783 (M30).
Date: 2026-12-14. Development only; no deployment, activation or exchange orders.

## Implementation

execution_contract.py defines explicitly scoped supplied account/product,
position, order and fill evidence, plus wire requests matching the existing
V2.2 DeltaDemo and single-leg target amendment contracts. Numeric order IDs,
mark-triggered reduce-only bracket legs, complete position/order flags,
current executable quotes and demo-only XAUTUSD identity are explicit.
demo_execution.py composes M13/M14/M16 on supplied current capital and
features (never shadow equity), reserves one owned episode and command in a
dedicated SQLite journal before any dispatch, and invokes the native owner
manager for subsequent decisions. Fresh identity, risk/margin estimates,
mode and trigger geometry are checked before dispatch. Stop amendments
cannot loosen protection; target amendments change a single leg. Closing
requests are reduce-only, with actual remaining owned contracts.
Optional M15 retention proposal accepts a compatible supplied recent episode;
automatic authenticated quote sampling is not yet wired. No production
settings, dashboard authentication or V2.2 journal modified.

Acknowledgment is not a fill. A durable attempting/unknown state is never
blindly retried. Terminal partial entry and terminal reduce-only partial
reduction require compatible supplied receipts and current quantity; unowned
positions are not adopted. Flatness must be explicit with no remaining orders.
Missing close attribution after terminal entry and supplied flat evidence is
a warning, with no invented P&L. Complete supplied close evidence produces
gross/fee/funding-based net P&L and a compact persistent M16 review based on
planned initial risk and first observed entry time. Unknown excursions are
null; no fabricated MFE/MAE. Invalid/future/conflicting external learning
evidence warns; trusted local review preferred. Analytics never authorize
orders. Actual transaction safety checks are distinct from advisory analytics.

legacy_demo_transport.py binds explicitly to an injected instance of the
existing DeltaDemo class only when its demo endpoint matches the V2.2
contract. USD wallet owner and product identity are checked before an
allowlisted mutation. Disabled by default; no creation of authenticated
clients, secrets, scheduler, automatic service binding or activation.
The real authenticated client was NOT instantiated or invoked in development.
The bridge uses caller-supplied normalized evidence; matching evidence is
not independent authentication of raw fills, order ownership or freshness.
A real collector and exclusive runtime lease remain mandatory integration
work. The transport has not been tested against the exchange.

## Regression

627/627 Python tests passed (609 previous +18 new), zero emitted
ResourceWarnings. All six actual native entry planners and adaptive SL
managers, both directions, with restart ownership recovery. Native Trend
Pullback TP amendment, unchanged SL verification, reduce-only exit,
partial entry and partial reduction, fee/funding accounting, failed-setup
memory across restart, default-disabled dispatch, duplicate/timeout handling,
receipt identity mismatch, mode/scope/quote/position completeness rejection,
warning-only external memory handling and offline legacy transport fixture.
M24/M28 native TP and profit-retention tests remain passing.
Legacy method/endpoint and wire payload contracts inspected from the
V2.2 release source; no live HTTP request in these tests.

Reproduce from repository root:
    PYTHONDONTWRITEBYTECODE=1 python3 -W always::ResourceWarning -m unittest discover -s research/gold_v23/tests

## Operational status and outstanding acceptance

Admin read-only observation at epoch 1797247592: V2.2 running, zero
restarts, fresh runtime and QA scanner, controller unknown, actual execution
readiness unconfirmed. Independent broker evidence packet unavailable
(epoch 1797247595). No order or service state changed.

This is a bridge candidate supplement, not a complete exchange-capable
operational release. RC.1 remains immutable. Remaining work: authenticated
read-only raw account/position/order/fill normalization with independent
evidence; exclusive ownership lease and actual runtime feed/strategy control
binding, including real quote sampling and M17 dashboard/ledger projection;
real contract, margin, fee, funding and trigger semantics acceptance;
missing/changed protective order repair and attribution resolution; actual
process crash and code rollback rehearsal; verified dashboard login/browser
acceptance; package the complete operational release, independent signing
and separate deployment approval. No activation or submission is authorized.
The seven-day V2.3 test starts only after separately verified deployment.
