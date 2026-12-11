# Gold V2.2 — M5 dashboard contract
The isolated React/TypeScript/Tailwind component is in research/gold_v22/dashboard/StrategyControlCentre.tsx. It is not mounted in the deployed dashboard and no live endpoint is implemented. Existing dashboard API/auth source and the failed export service remain unverified.

## Proposed adapter boundary
- Policy read: trusted authenticated response with exact version, six known IDs, valid modes, nonnegative integer revision and observed freshness. Validate schema and account/environment before supplying props. Cached stale policy is display-only.
- Mode update: authenticated owner session, CSRF protection, server-side role/account/family/mode validation, expected revision, actor from server session (never client), atomic persistence/audit and confirmed revision readback. Explicit approval required for new-strategy promotion; currently unsupported. Global entry gate and existing position management remain independent. No direct exchange calls from dashboard.
- Analytics read: read-only normalized verified cash-flow report for exact XAUTUSD demo account, USD currency, closed-episode cohort, preserved reporting epoch and requested UTC interval. IST calendar dates map to half-open UTC intervals. Validate report shape, reject stale/out-of-order responses, show unavailable on failure. Financial warnings must not affect entry control, risk or protection. Never show missing P&L as zero, or combine shadow with executed performance.
- Existing engine must keep last valid reviewed strategy policy on dashboard transport outage; separately define safe behavior for missing/corrupt authoritative policy. Current component is only a consumer of confirmed policy.
- Client must never claim a mode change on request success alone; refresh and validate the server policy. Concurrent writes use revision conflict semantics. No credentials or owner tokens in frontend.

## Acceptance still pending
- TypeScript build in actual dashboard repository, component rendering on mobile/desktop, keyboard interaction, range boundaries, warning display, unavailable/malformed data, stale responses, concurrent requests, authentication/CSRF, read-only mode, and actual confirmed policy readback.
- Complete metric extension (profit factor, expectancy, drawdown, holding time, last signal and verified management outcomes); no fabricated values.
- Fault injection proves dashboard and analytics failures cannot stop safe eligible trading or ongoing position management. Verify genuine broker exposure safety separately.
- No deployment or service repair authorized by this document. Keep all new strategies research-only pending validation and explicit promotion. M5 remains partial until real dashboard integration and test evidence exist.
