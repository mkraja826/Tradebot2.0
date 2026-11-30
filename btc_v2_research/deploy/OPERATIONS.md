# BTC V2 public research release

The package requires Linux, Python 3.11+ with SQLite and zoneinfo, tzdata, system CA roots and systemd. The archive includes a hash-locked pure-Python WebSocket client. Build from the branch using a downloaded wheel.

    python -m pip download --no-deps --only-binary=:all: --platform any --require-hashes -r btc_v2_research/requirements-stream.txt -d /tmp/btc-v2-wheels
    python btc_v2_research/deploy/build.py /tmp/btc-v2-wheels/websockets-15.0.1-py3-none-any.whl /tmp/recover-btc-v2.zip

Verify the release archive digest against the approved source and its manifest before installation. The manifest detects corruption. Authenticity and any future host change require the existing administrative approval process. Place each approved release in its own read-only version directory under /opt/recover-btc-v2-research. The unit resolves the current symlink. The companion logrotate policy requires the host logrotate timer. RAM limit is 256 MiB. Main research database limit is 64 MiB, QA retains 4,096 events with an 8 KiB event cap and SQLite page ceiling. SQLite rollback journals can temporarily consume additional disk space. Reserve 512 MiB free. A dedicated filesystem quota is required for a hard aggregate ceiling.

Run collector.pyz health --directory /var/lib/recover-btc-v2-research to verify individual source status and ages. A degraded exit code means a source is missing, failed or stale. Capture the release digest, health JSON and distinct service identity before accepting a change. A later authorized rollback repoints current atomically to the previous verified release and restarts this isolated unit only. Check database schema compatibility before rollback. If uncertain, retain the original state directory and test the previous release against a copy. Existing trading service directories are outside the package.

This research process accepts a state directory and public HTTPS/WSS data only. It does not consume account IDs, authentication headers or secrets. No execution adapter ships. Any future execution release requires independently verified dedicated Delta India BTC demo subaccount identity, symbol BTCUSD, rejection of Gold and main account, and administrative authorization.
