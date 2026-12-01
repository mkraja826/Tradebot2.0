"""Read-only commissioning. No credentials, balances or account IDs in report."""
from btc_v2_research.demo_account_binding import Binding
from btc_v2_research.demo_transport import DemoTransport

def commission_wallet(*, key, secret, btc_id, parent_id, gold_id):
    report = {"wallet_identity_verified": False,
              "parent_membership_verified": False,
              "execution_eligible": False}
    try:
        binding = Binding(btc_id, parent_id, gold_id)
        transport = DemoTransport(key, secret, endpoint=binding.endpoint)
        rows = transport.get("/v2/wallet/balances")
        report.update(binding.check_wallet(rows))
    except Exception as exc:
        report["failure_type"] = type(exc).__name__
    return report
