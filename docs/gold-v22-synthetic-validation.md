# Gold V2.2 — initial synthetic validation
Source commit: c75313ce0a79080db78958cc29ba41d96998ea34.
Tested in an isolated local Python environment, not the trading VM, using copies verified by git hash-object:
- research/gold_v22/signal_hypotheses.py: c9b64aa92337a9db1745d8d30557ac433658dced
- research/gold_v22/test_signal_hypotheses.py: 0008165902e26a60d0a603095f9b362a7822eddd

Command from the research directory: python -B -m unittest -v test_signal_hypotheses
Result: Ran 12 tests in 0.001s, OK.
- Volatility: 3 test methods passed, including both directions and stale/future/gapped input rejection.
- VWAP: 4 passed, including both directions, zero volume, wrong source label, missing session start.
- Opening range: 5 passed, including both directions, no repeated crossing, incomplete range, pre-range timing, invalid session bounds.

These are deterministic synthetic cases, not market-data backtests or exchange execution verification. The VWAP source label is an input contract, not proof of authenticated traded-volume provenance. Reviewed session calendar, actual data availability, threshold validation, baseline compatibility, dashboard API, controls and full integration remain outstanding. All three modules remain research-only and disconnected from the order path. No VM or running engine changes.
