# Separate Admin tunnel publication review

This change must be separately authorized before being applied. BTC installation
does not authorize modification of the existing Admin gateway or tunnel.

The isolated BTC approval service listens at **127.0.0.1:18769**. Its source and
systemd unit are in PR116. It has no broker credentials, root ledger access or
ability to publish an activation grant. All routes, including assets, verify an
RS256 Cloudflare Access JWT, issuer, audience, expiry and the existing enrolled
operator subject. Passkey completion requires the exact root-issued request,
fingerprint, origin, RP and user verification. It durably spools one assertion;
root independently verifies it before any subsequent execution activation.

Proposed publication, preserving all existing destinations and policies:

1. Add `tradingbot.micirql.com/btc/approve` as an additional protected destination
   of the existing Recover Trading approval Access application, retaining its
   existing operator identity policy and audience. Do not use Bypass or Everyone.
   If a separate Access application is required instead, independently verify its
   identity policy and audience and update only BTC's root-owned verifier config.
2. Add the following tunnel ingress entry before the existing hostname catch-all:

```yaml
- hostname: tradingbot.micirql.com
  path: ^/btc/approve(/.*)?$
  service: http://127.0.0.1:18769
```

Do not change any existing ingress, DNS target, trading service, Admin gateway,
dashboard or chart feed. Inspect whether the tunnel is remotely or locally
managed. Use remote configuration propagation when available. A required restart
of the Admin tunnel needs explicit authorization; never assume it is permitted.

Rollback is removal of only the added BTC destination and ingress. Never remove
existing Admin protection. Preserve before/after configuration and audit evidence.

Verify externally that unauthenticated requests cannot obtain the review, assets
or assertion endpoint; then verify the authorized operator sees the exact scope.
Unauthenticated loopback probes must return403. The URL is:

`https://tradingbot.micirql.com/btc/approve?request=EXACT_ROOT_REVIEW_SHA256`

This is a proposed URL until publication and external protection are verified.
Do not invent a review fingerprint or report the route as ready before those checks.

The passkey authorizes one time-limited autonomous policy grant, not each trade.
No activation occurs merely by installing or publishing this UI. The final
operator ceremony and independent root verification remain mandatory.
