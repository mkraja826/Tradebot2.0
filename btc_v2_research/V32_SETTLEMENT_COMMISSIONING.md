# BTC V3.2 settlement commissioning boundary

This branch adds optional research proposals only. No demo service enables the new adapter.
The documented Delta wallet endpoint is `GET /v2/wallet/transactions`, with
asset_ids and microsecond start_time/end_time and cursor pagination. Reference:
https://docs.delta.exchange/#get-wallet-transactions

## Verification before enrolling a close

- Independently verify the BTC demo account and USD asset; check 0.001 BTC
  linear contract economics.
- Establish authenticated flat boundaries with no overlap with another episode,
  and an unambiguous engine-owned entry and reduce-only exit order lineage.
- Collect complete fill/order and USD ledger windows; check fill quantity,
  fees, gross cashflow, signed funding, and unique IDs.
- Commission the actual demo ledger posting semantics and late-posting
  finality. A successful HTTP response does not prove ledger finality.
- Do not assume missing funding is zero except within a verified complete,
  final, attributed ledger. Unknown adjustments, liquidation, reversals,
  ambiguous boundaries and discrepancies withhold enrollment.
- Do not auto-bootstrap from a current flat position or invent initial risk.
  Initialize the recovery journal only at a verified settlement checkpoint.
- Preserve existing protections and entry sizing until separately authorized.

The synthetic regression fixture uses the reported 45-contract loss economics
and hypothetical funding of -0.50 USD; that funding is NOT a historical fact.
The December archive still lacks the required market/stop and settlement
evidence for a valid historical replay. Do not claim improved strategy P&L.

Next work: obtain sanitized demo wallet and closure lineage evidence,
verify posting behavior, wire an authoritative sequence and trusted market
recovery observation, and replay with conservative costs. No execution
activation or VM deployment is included in this PR.
