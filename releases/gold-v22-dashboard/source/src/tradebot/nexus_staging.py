"""Isolated, loopback-only NexusTrade dashboard staging server.

This is a separate candidate entrypoint. It NEVER instantiates DashboardData,
FIRE execution controllers, or background order/market-data workers.

Default --mock-only mode returns explicitly UNAVAILABLE synthetic account
evidence. It is not suitable for financial sign-off. --broker-readonly mode
requires a separate, specifically approved run with child-account access;
only the existing IsolatedAccountsDashboard read-only clients are constructed.

No service deployment, systemd changes, credential copying, proxy changes
or engine lifecycle changes are performed by this module.
"""
import argparse
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
from types import SimpleNamespace
from http.server import ThreadingHTTPServer
from tradebot.dashboard_export_adapter import read_dashboard_exports, read_current_execution_exports
from tradebot.dashboard_chart_adapter import DashboardChartAdapter
from tradebot.dashboard_health_adapter import read_health_export
from tradebot.dashboard_storage import StorageMaintenance


class _ExportSnapshot:
    def __init__(self, directory):
        self.directory = directory
        self.performance = self

    def snapshot(self):
        return read_dashboard_exports(self.directory)


from tradebot.dashboard import create_handler


DEFAULT_STAGING_PORT = 18867
# VM preflight (2026-12-05) discovered 18767 enrollment, 18768 admin
# approval, and 18769 BTC approval listeners. Never bind these ports.
_PROTECTED_PORTS = frozenset((8765, 18766, 18767, 18768, 18769))


class _StaticSnapshot:
    def __init__(self, report):
        self._report = report

    def snapshot(self):
        return self._report


def _mock_isolated_accounts():
    now = datetime.now(timezone.utc).isoformat()
    accounts = {}
    financials = {}
    for label, symbol in (("BTC", "BTCUSD"), ("GOLD", "XAUTUSD")):
        accounts[label] = {
            "status": "unavailable", "symbol": symbol,
            "reason": "synthetic_preview_no_broker",
            "realized_pnl_verified": False,
            "positions": None, "open_orders": None,
        }
        financials[label] = {
            "status": "unavailable", "symbol": symbol,
            "reason": "synthetic_preview_no_signed_history",
            "official_inception": "2026-11-30T18:30:00+00:00",
            "official_since_inception_status": "history_unavailable",
            "official_trade_history_status": "official_trade_evidence_unavailable",
            "official_wallet_date_basis": "signed_broker_posting_time",
            "official_trade_date_basis": "fire_request_recorded_at_ist",
            "official_trade_excludes_pre_inception_requests": True,
            "official_since_inception_wallet": None,
            "official_trade_cohorts": None,
            "is_account_net_realized_pnl": False,
        }
    overview = _StaticSnapshot({
        "mode": "read_only", "source": "isolated_child_accounts",
        "checked_at": now, "accounts": accounts,
        "is_mock": True, "realized_pnl_verified": False,
    })
    overview.performance = _StaticSnapshot({
        "mode": "read_only",
        "source": "isolated_signed_broker_performance",
        "checked_at": now, "stale": True,
        "accounts": financials, "is_mock": True,
        "is_account_net_realized_pnl": False,
    })
    return overview


def build_state(*, broker_readonly=False, data_root=None, key_dir=None, export_dir=None, maintenance_dir=None):
    """Create just read-only isolated account readers, never trade controllers."""
    if export_dir is not None:
        if broker_readonly or data_root is not None or key_dir is not None:
            raise ValueError("Export mode cannot use broker credentials")
        overview = _ExportSnapshot(export_dir)
    elif not broker_readonly:
        if data_root is not None or key_dir is not None:
            raise ValueError("Mock preview may not use broker or VM filesystem paths")
        overview = _mock_isolated_accounts()
    else:
        if data_root is None or key_dir is None:
            raise ValueError("Read-only child data and credential directories required")
        root = Path(data_root)
        keys = Path(key_dir)
        if (not root.is_dir() or root.is_symlink() or
                not keys.is_dir() or keys.is_symlink() or
                not (root / "btc-isolated").is_dir() or
                not (root / "gold-isolated").is_dir()):
            raise ValueError("Required isolated child account directories unavailable")
        if not (os.environ.get("DELTA_DEMO_API_KEY") and
                os.environ.get("DELTA_DEMO_API_SECRET")):
            raise ValueError("Read-only signed parent identity not configured")
        from tradebot.isolated_dashboard import IsolatedAccountsDashboard
        overview = IsolatedAccountsDashboard(root, key_dir=keys)
    return SimpleNamespace(
        isolated_accounts=overview,
        chart_desk=DashboardChartAdapter() if export_dir is not None else None,
        current_execution=(lambda: read_current_execution_exports(export_dir)) if export_dir is not None else None,
        system_health=(lambda: read_health_export(export_dir)) if export_dir is not None else None,
        storage_maintenance=StorageMaintenance(maintenance_dir, os.environ.get('NEXUS_MAINTENANCE_OWNER_EMAIL', '')) if maintenance_dir and export_dir else None,
        snapshot=lambda: {"mode": "read_only",
                          "status": "staging_dashboard_only",
                          "trade_authorized": False,
                          "is_mock": not broker_readonly and export_dir is None},
    )


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_STAGING_PORT)
    parser.add_argument("--broker-readonly", action="store_true",
                        help="Opt into real signed demo child account GETs")
    parser.add_argument("--ack-demo-readonly", action="store_true",
                        help="Confirm separate authorization for read-only broker staging")
    parser.add_argument("--export-dir", help="Read-only existing dashboard export directory")
    parser.add_argument("--react-dir", help="Explicit compiled React distribution directory")
    parser.add_argument("--allowed-host", action="append", default=[],
                        help="Exact additional hostname behind existing authenticated routing")
    parser.add_argument("--production", action="store_true",
                        help="Allow the existing dashboard port in export-only read-only mode")
    parser.add_argument('--storage-maintenance-dir', help='Opt into the fixed package-cache review queue')
    parser.add_argument('--gold-strategy-policy', help='Existing provisioned Gold V2.2 strategy registry')
    parser.add_argument('--gold-strategy-analytics', help='Existing sanitized Gold strategy export')
    parser.add_argument("--data-root")
    parser.add_argument("--key-dir")
    parser.add_argument("--check-only", action="store_true",
                        help="Validate safe configuration without binding a port")
    args = parser.parse_args(argv)
    if args.gold_strategy_policy and (not args.production or not args.storage_maintenance_dir):
        parser.error('Strategy controls reuse the production maintenance authorization')
    if args.gold_strategy_analytics and not args.gold_strategy_policy:
        parser.error('Strategy analytics require the configured Gold strategy API')
    if args.storage_maintenance_dir and (not args.production or args.storage_maintenance_dir != '/var/lib/nexustrade-maintenance'):
        parser.error('Storage maintenance requires production and the fixed maintenance directory')
    if args.production and (not args.export_dir or not args.react_dir or args.broker_readonly):
        parser.error("Production requires read-only exports and compiled React assets")
    if any(not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?", h)
           or ".." in h for h in args.allowed_host):
        parser.error("Allowed hosts must be exact lowercase DNS names, without ports or wildcards")
    if (args.port in _PROTECTED_PORTS and not (args.production and args.port == 18766)) or not (1024 <= args.port <= 65535):
        parser.error("Staging must use an unreserved loopback port 1024-65535")
    if args.export_dir and (args.broker_readonly or args.data_root or args.key_dir):
        parser.error("Export mode cannot use broker credentials")
    if args.broker_readonly != args.ack_demo_readonly:
        parser.error("Real demo mode requires both explicit opt-in flags")
    if args.broker_readonly:
        if not args.data_root or not args.key_dir:
            parser.error("Broker mode requires both --data-root and --key-dir")
    elif args.data_root is not None or args.key_dir is not None:
        parser.error("Mock-only mode rejects all broker filesystem flags")
    return args


def main(argv=None):
    args = parse_args(argv)
    if args.check_only:
        print(json.dumps({
            "mode": "exports_readonly" if args.export_dir else ("broker_readonly" if args.broker_readonly else "mock_only"),
            "bind_host": "127.0.0.1",
            "port": args.port,
            "read_only_http": True,
            "orders_permitted": False,
            "creates_service_or_deployment": False,
        }, sort_keys=True))
        return 0
    state = build_state(
        broker_readonly=args.broker_readonly,
        data_root=args.data_root, key_dir=args.key_dir, export_dir=args.export_dir, maintenance_dir=args.storage_maintenance_dir)
    handler = create_handler(state, allowed_hosts=args.allowed_host,
                             read_only=True, react_dir=args.react_dir)
    if args.gold_strategy_policy:
        from research.gold_v22.dashboard.backend import configured, mount
        api = configured(args.gold_strategy_policy,state.storage_maintenance,args.gold_strategy_analytics)
        ui = Path(args.react_dir)/"strategy-controls.html"
        handler = mount(handler,api,args.allowed_host,ui=ui if ui.is_file() else None)
    server = ThreadingHTTPServer(("127.0.0.1", args.port),handler)
    print("NexusTrade staging on loopback 127.0.0.1:" + str(args.port) +
          " (broker_readonly=" + str(args.broker_readonly) + ")", flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
