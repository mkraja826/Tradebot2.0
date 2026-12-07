"""Fail-closed source-scope guard for the NexusTrade dashboard release.

This checks *only which tracked paths differ* from the dashboard base.
It cannot prove running-broker reconciliation, operational isolation, or
permission to deploy. No service mutation, broker call, or network needed.

Usage:
  python scripts/check_nexustrade_release_scope.py \
    --base FETCH_HEAD --head HEAD
"""
from argparse import ArgumentParser
from pathlib import Path
import subprocess
import sys

# Explicitly reviewed, version-controlled dashboard/reconciliation surface.
# Changes to services, trading engines, release operators, secrets, deployment
# scripts or other paths require a separate project and approval.
ALLOWED_PATHS = frozenset({
    # Options commissioning evidence only: no broker client or order paths.
    "dashboard-next/src/OptionsWorkspace.tsx",
    "src/tradebot/dashboard_options_adapter.py",
    "tests/test_dashboard_options_adapter.py",
    "dashboard-next/src/BotOverview.tsx",
    "dashboard-next/src/domain/botSummary.ts",
    "tests/test_bot_summary.cjs",
    "dashboard-next/src/domain/marketStream.ts",
    "dashboard-next/src/useMarketStream.ts",
    "dashboard-next/src/LiveMarketStrip.tsx",
    "tests/test_market_stream.cjs",
    "dashboard-next/src/domain/observedResults.ts",
    "tests/test_observed_results.cjs",
    "ops/nexustrade_storage_worker.py",
    "ops/nexustrade-storage-worker.service.in",
    "ops/nexustrade-storage-worker.path.in",
    "src/tradebot/dashboard_storage.py",
    "tests/test_dashboard_storage.py",
    "dashboard-next/src/SystemHealth.tsx",
    "src/tradebot/dashboard_health_adapter.py",
    "ops/nexustrade_health_export.py",
    "ops/nexustrade-health-export.service.in",
    "ops/nexustrade-health-export.timer.in",
    "tests/test_dashboard_health.py",
    ".gitignore",
    "dashboard-next/src/styles.css",
    "tests/test_dashboard_export_adapter.py",
    "docs/NEXUSTRADE_PRODUCTION_DEPLOYMENT_20261205.md",
    "ops/nexustrade-dashboard.service.in",
    "dashboard-next/src/TradingChart.tsx",
    ".github/workflows/nexus-react-build.yml",
    "dashboard-next/src/EngineMonitor.tsx",
    "dashboard-next/src/ObservedPerformance.tsx",
    "dashboard-next/src/Performance.tsx",
    "dashboard-next/src/domain/dateRange.ts",
    "dashboard-next/src/main.tsx",
    "src/tradebot/dashboard_chart_adapter.py",
    "src/tradebot/dashboard_export_adapter.py",
    ".github/workflows/nexustrade-dashboard.yml",
    "docs/NEXUSTRADE_BROKER_EVIDENCE_QA_20261205.md",
    "docs/NEXUSTRADE_DASHBOARD_V1.md",
    "docs/NEXUSTRADE_RELEASE_CANDIDATE.md",
    "scripts/check_nexustrade_release_scope.py",
    "scripts/verify_nexustrade_dashboard_endpoint.py",
    "src/tradebot/dashboard.py",
    "src/tradebot/dashboard_static/index.html",
    "src/tradebot/dashboard_static/nexus-date-ranges.js",
    "src/tradebot/dashboard_static/performance.js",
    "src/tradebot/dashboard_static/workspace.css",
    "src/tradebot/isolated_performance.py",
    "src/tradebot/nexus_staging.py",
    "tests/dashboard_browser.py",
    "tests/test_equity_monitor.py",
    "tests/test_isolated_performance.py",
    "tests/test_nexus_dashboard_assets.py",
    "tests/test_nexus_date_ranges.cjs",
    "tests/test_nexus_release_probe.py",
    "tests/test_nexus_release_scope.py",
    "tests/test_nexus_staging_preview.py",
    "tests/test_nexus_staging_launcher.py",
})
REQUIRED_PATHS = frozenset({
    "src/tradebot/dashboard_static/nexus-date-ranges.js",
    "src/tradebot/dashboard_static/performance.js",
    "src/tradebot/isolated_performance.py",
    "src/tradebot/dashboard.py",
    "tests/test_nexus_release_probe.py",
})


def check_changes(changes):
    """Return an immutable summary, raising for any out-of-scope change.

    Each input is a Git diff name-status pair. Refuse removals/renames and
    any name not explicitly reviewed, even if it appears dashboard-related.
    """
    changes = tuple(changes)
    if not changes:
        raise ValueError("Empty release candidate difference")
    unexpected = sorted({name for status, name in changes
                         if status not in ("A", "M") or name not in ALLOWED_PATHS})
    if unexpected:
        raise ValueError("Unapproved change paths: " + ", ".join(unexpected))
    names = {name for _, name in changes}
    missing = REQUIRED_PATHS - names
    if missing:
        raise ValueError("Missing required candidate files: "
                         + ", ".join(sorted(missing)))
    return {"status": "dashboard_path_scope_verified",
            "changed_file_count": len(names),
            "trading_or_service_mutation_approved": False,
            "deployment_approved": False}


def _git_changes(base, head):
    cmd = ["git", "diff", "--name-status", "--no-renames",
           "-z", base, head, "--"]
    result = subprocess.run(cmd, capture_output=True, check=True, timeout=25)
    fields = result.stdout.decode("utf-8", errors="strict").split("\x00")
    if fields[-1] != "":
        raise ValueError("Unterminated git diff paths")
    fields.pop()
    if len(fields) % 2:
        raise ValueError("Invalid git name-status response")
    return tuple(zip(fields[::2], fields[1::2]))


def main(argv=None):
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--head", default="HEAD")
    args = parser.parse_args(argv)
    try:
        report = check_changes(_git_changes(args.base, args.head))
    except (ValueError, UnicodeError, subprocess.CalledProcessError,
            subprocess.TimeoutExpired, OSError) as exc:
        print("RELEASE SCOPE BLOCKED:", str(exc), file=sys.stderr)
        return 1
    print("RELEASE SCOPE VERIFIED:", report["changed_file_count"],
          "explicitly reviewed files; no trading/service release permission")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

