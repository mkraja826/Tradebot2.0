# NexusTrade AI Dashboard V1 — Implementation Contract

Branch: feature/nexustrade-dashboard-v1-20261205
Base: recover/dashboard-react-redesign

## Scope
Build a mobile-first, dark-first institutional trading dashboard for isolated BTC V3.1 and Gold V2 Delta India demo subaccounts. This branch is dashboard-only; no trading engine, order, risk, broker credential, systemd or deployment changes.

## Existing source of truth
- Python HTTP dashboard: src/tradebot/dashboard.py
- Existing browser workspace: src/tradebot/dashboard_static/workspace.js
- Isolated broker account read model: src/tradebot/isolated_dashboard.py
- Existing GET /api/isolated/overview is the authoritative isolated-account overview, not legacy parent FIRE data.

## Presentation
- Palette: background #07090F; surface #0F1420; border #1E2638; blue #3B82F6; violet #8B5CF6; gain #10B981; loss #F43F5E; warning #F59E0B.
- Mobile-first: bottom navigation; desktop sidebar; accessible light mode.
- Pages: Overview, BTC, Gold, Analytics, Activity; chart-first layout with candlesticks and overlays when source data exists.
- Date ranges: 7d, 30d, custom inclusive start/end; explicit IST display timezone; source timestamps retained in UTC.
- Analytics baseline: 2026-12-01T00:00:00+05:30, with BTC and Gold independent.
- Trade metrics: realized P&L only from reconciled closed fills with fees/funding; unrealized P&L labeled separately; unknown values displayed as unverified, never zero.
- Clearly distinguish mock streaming demo UI from real broker-connected market data. Never display mock prices as live.

## Data contract
- Read-only GET requests only; no POST, order submission, model invocation, or frontend secrets.
- Do not aggregate unrelated account equity as if it were a single broker wallet.
- Mark stale, partial, unavailable, mismatched and unverified responses visibly.
- Handle empty trading history and missing dates without fabricating performance.
- Filter trades by timestamp before computing summaries; separate open positions from closed trades.
- Ensure filter boundaries and pagination do not drop or duplicate fills.

## Acceptance criteria
1. BTC and Gold identities are independently verified; legacy main account never substituted.
2. December 1 onward trade history is correctly attributed to the corresponding subaccount.
3. 7d, 30d, and custom date ranges produce consistent totals and visible selected dates.
4. Broker reconciliation failures remain unverified rather than positive/flat.
5. Mobile layout passes at 393px viewport; desktop layout and keyboard navigation pass.
6. All UI controls have functional behavior; no dead controls.
7. Existing dashboard tests and new frontend tests pass.
8. No trading services restarted or modified.
9. No merge or VM deployment until separate review and approval.

## Implementation order
1. Inspect existing HTML/CSS/JS and endpoint response shapes.
2. Introduce isolated frontend view model and date filtering utilities.
3. Implement responsive visual shell and charts.
4. Implement analytics, reconciliation, stale/error states and accessibility.
5. Run tests and prepare screenshot-based review.
6. Request explicit deployment approval.


## Official analytics inception — 1 December 2026 IST

- The first eligible reporting instant is **2026-12-01 00:00 Asia/Kolkata** (2026-11-30T18:30:00Z).
- All earlier trades, cashflows, and performance belong to experimentation and MUST be excluded from official dashboard-period metrics.
- BTC V3.1 and Gold V2 remain isolated; never aggregate their signed broker evidence into a fabricated account-level figure.
- The 7-day, 30-day, and custom filters clip their start to this inception date. A 30-day label does not imply 30 days of collected evidence.
- Historical totals may be displayed only when the broker confirms complete, signed evidence for the selected period. Never extrapolate missing days or infer zero results from missing history.
- The rolling seven-day broker report and 40-row trade presentation sample remain. Separately, read-only historical collectors attempt inception-to-date wallet and FIRE cohort coverage for at most 30 days with strict source pagination and receipt limits. Missing evidence always withholds totals; 30 days of selectable UI does **not** imply 30 days of verified strategy profitability.
- The 2026-12-05 read-only QA documented in `docs/NEXUSTRADE_BROKER_EVIDENCE_QA_20261205.md` found a BTC trade opened before inception but closed after, plus incomplete Gold trade history. FIRE-request cohorts and broker close-time summaries are not interchangeable; signed account wallet postings can include carry-in settlements.
- This is a read-only dashboard policy; no trading engine, order, strategy, or service change is authorized.
