# Clean Gold deployment acceptance

Status: NOT READY FOR ACTIVATION.

Verified offline: strategy, sizing, candle scheduling, persistent ledger, simulated execution and demo submission contract.

Required before deployment:
- Verify existing broker and market client imports and constructors in the actual packaged environment.
- Verify authenticated demo account identity, contract specifications, actual leverage and current positions.
- Verify market candle timestamps and freshness against the exchange.
- Verify order acknowledgement schema and attached bracket protection.
- Resolve reference-price versus actual-fill risk/reward differences.
- Integrate execution scheduling and recovery without duplicate submissions.
- Verify reporting compatibility with both existing plugins.
- Verify service user, environment file, storage and systemd paths.
- Establish exclusive execution ownership before replacing legacy services.
- Package and validate exact release using the supported Admin deployment interface.

Do not install the preview service as an autonomous trading replacement. It is read-only.
No credentials belong in the repository.
