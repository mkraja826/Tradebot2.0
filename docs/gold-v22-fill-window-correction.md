# Gold V2.2 active-episode fill window

The signed Admin integration 7a984d5 installed successfully. Gold f6950d60
remained running, PID 2314497, restart count zero, with its protected reporting
session unchanged. V2.2 provisioning succeeded without selecting its release.

Authenticated GET-only diagnostics on December 12, 2026 found one long XAUTUSD
demo position and matching protective legs, no unresolved submissions or pending
management attempts, but `fill_window_incomplete`. This is current exposure,
not a financial reporting discrepancy; no position/order changes were made.

The existing reader requests fifty fills per page and stops after five pages.
The genuine account history had 257 fills: five pages of fifty followed by a
sixth page of seven with no continuation. Receipt
`28866d96bfcc7963680fdc685d57bbe5e2afe4c5307bf17b3c42ccc3d9fda5ea`,
job `8976ead891e04ff3b601ea6e0e4c7bb1`, exit zero. No history was missing from the
exchange in that diagnostic; the local account-wide page budget was exhausted.

The correction scopes management/recovery reads to the immutable episode's
flat anchor using Delta's documented `start_time` in epoch microseconds.
Reduce/close receipt verification uses its existing pre-submission
`position_observed` timestamp, so unrelated history cannot exhaust that read
either. Its order submission, sizing, SL/TP and outcome checks are unchanged.
Fractional microseconds round down. The five-page budget, cursor checks,
receipt/fill identity, quantities, account/product guards and authenticated
snapshot reconciliation remain intact. A genuinely oversized/incomplete active
episode still fails closed. Unscoped history/accounting requests are unchanged.
The read-only Admin probe declares the active-episode history scope explicitly;
it does not claim all historical financial records have reconciled.

References: [Delta India fills API](https://docs.delta.exchange/#get-user-fills-by-filters)
and [history pagination update](https://community.delta.exchange/t/api-update-changes-to-history-endpoints-and-parameter-clarifications/2261).

This changes executable bytes. It requires updated exact inventories,
independent review and existing signatures before operational use. The running
engine and signed packages must never be hot-patched. Deployment's existing
verified-flat maintenance boundary remains mandatory; this fix does not authorize
closing the open position, changing its protection, or bypassing that boundary.
