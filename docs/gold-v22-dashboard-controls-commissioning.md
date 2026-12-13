# Complete existing Gold strategy dashboard commissioning

Dashboard-only integration. Active Gold f06fcbc5920dce1a34ddff94bbccb153be89ec6b
and Admin e12aced05e50a54b4780b103a9f8e531dc27f97d stay unchanged.

The deployed Gold-only frontend is a distinct compiled application. Preserve
its existing bundle, intelligence view, PIN management and reporting. Append
the isolated strategy-controls HTML/JS/CSS and navigation link; do not replace
its index bundle with the historical Nexus frontend.

The existing StrategyAPI and StrategyWorkspace are reused. The controls use
Enable / Shadow / Pause, expected revisions, confirmed readback and audit.
Only the six registry families can be changed. Existing-position management
remains independent. No engine restart, journal restore or entry-gate change.

The production mount now reuses the existing PIN store and middleware, as
well as the existing signed Cloudflare Access owner check, origin and CSRF.
The actual dashboard Access audience differs from the Admin approval audience;
commission only the observed dashboard audience in the protected existing
/etc/recover-dashboard/gold-v22-access.json configuration. Never trust a
forwarded email without the matching signed owner assertion and PIN session.

Prepare the dashboard module overlay against its actual deployed file hashes,
preserving its read_intelligence import and gold_intelligence callback. Opt in
through the existing --gold-strategy-policy flag and root-owned Access config.
Use the same policy database; never initialize or replace it. Check dependencies
under the existing dashboard interpreter before changing its service arguments.
Back up affected dashboard files/configuration and record their hashes first.

Build: npm run build (both existing and controls entries), or
npx vite build --config vite.strategies.config.ts (append-only controls assets).
The latter produces strategy-controls.html plus isolated assets. The server's
existing asset serving loads appended assets after a dashboard-only restart.
Add gold-strategy-controls-link.js to the retained page to expose the controls
from its Strategies and Control Centre pages. The controls HTML is served by
the authenticated existing mount at /strategy-controls.

Validate signed owner, wrong subject/audience/issuer, missing PIN, origin,
CSRF, stale revisions, durable audit, confirmed update and dashboard failure
isolation. Then verify owner-authenticated mobile UI and exact persistent
readback through the normal API. Promote the three shadow strategies only
through that API, using fresh expected revisions. Do not edit SQLite directly.

Rollback: restore only backed-up dashboard source/assets/unit arguments and
Access configuration. Preserve the policy database, audit and all journals.
If reverting strategy modes, use fresh API revisions; never restore an old DB.

Current local validation: 24 dashboard/registry tests passed; TypeScript check
and isolated Vite build passed. No live dashboard deployment or policy update
is claimed by this document. Exact reviewed package acceptance precedes the
operational dashboard change.
