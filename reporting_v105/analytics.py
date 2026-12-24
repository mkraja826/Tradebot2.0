"""Gold-only FastMCP registrations. Existing research code remains offline."""
from typing import Literal
from .publish import safe, read
from .contract import SCOPE, START, summarize

Market = Literal["XAUTUSD"]
RETIRED = ("liquidation_ema_backtest","liquidation_forward_validation","liquidation_history",
           "liquidation_status","positioning_history")


def metrics(s):
    return dict(snapshot_id=s["snapshot_id"], as_of_utc=s["as_of_utc"],account_scope=s["account_scope"],
                release=s["release"],controller=s["controller"],position_state=s["position_state"],
                scanner_fresh=s["scanner_fresh"], policy_revision=s["policy_revision"],
                modes=s["modes"],performance=s["performance"],strategies=s["strategies"],evidence=s["evidence"])


def register(server, reader=read, research=None):
    def view(symbol, section, limit=20, start=None, end=None):
        if symbol!="XAUTUSD" or type(limit)!=int or not 1<=limit<=100:
            raise ValueError("Gold only, limit 1 to 100")
        s=safe(reader)
        if not s:
            return dict(**SCOPE,available=False,status="snapshot_missing_stale_or_invalid")
        result=dict(**SCOPE,**metrics(s),available=True,status="observed" if s["runtime_fresh"] else "history_only",
                    schema=s["schema"],warnings=s["warnings"],engine=s["release"]["version"],
                    start=START,generated=s["as_of"],currency="USD",accounting_pending=s["pending"])
        if section=="cost":
            if type(start)!=int or type(end)!=int or not 0<=start<end:
                raise ValueError("invalid interval")
            rows=[t for t in s["trades"] if start<=t["closed_at"]<end]
            result.update(start=start,end=end,window=summarize(rows),trades=rows[-limit:],
                          basis="verified closed episodes",partial_window=start<START or end>s["as_of"]+1)
        elif section=="history":
            result.update(trades=s["trades"],historical_archive=s["archive"],undated=s["undated"],history_complete=None)
        elif section=="summary":
            result.update(wallet_report=s["wallet"],position=s["position"],orders=s["orders"],
                          account=s["account"],market=s["market"],execution_enabled=s["execution_enabled"],
                          heartbeat_utc=s["observed_utc"],cycles=s["cycles"],account_lease_held=s["lease"])
        elif section=="strategies":
            result.update(strategies=s["strategies"],historical_archive=s["archive"],shadow=s["shadow"],decisions=s["decisions"])
        elif section=="learning":
            result.update(learning=s["learning"],feedback="reporting_only",ai_reviews=None)
        elif section=="management":
            result.update(position=s["position"],management=s["management"],movements=s["movements"][:limit])
        elif section=="entry":
            result.update(decisions=s["decisions"],market=s["market"],scan_utc=s["scan_utc"])
        elif section=="capital":
            result.update(account=s["account"],position=s["position"],wallet=s["wallet"])
        elif section=="trades":
            result.update(trades=s["trades"][-limit:],strategies=s["strategies"])
        return result

    @server.tool()
    def performance_summary(symbol:Market)->dict:
        """Current verified Gold performance, account and execution state."""
        return view(symbol,"summary")

    @server.tool()
    def trade_history(symbol:Market)->dict:
        """Closed execution episodes. Accounting backlog stays separate."""
        return view(symbol,"history")

    @server.tool()
    def strategy_performance(symbol:Market)->dict:
        """Current Gold families and independently labelled shadow results."""
        return view(symbol,"strategies")

    @server.tool()
    def trading_cost_report(symbol:Market,start:int,end:int,limit:int=10)->dict:
        """Fees and signed funding for all verified exits in [start,end)."""
        return view(symbol,"cost",limit,start,end)

    @server.tool()
    def ai_learning(symbol:Market)->dict:
        """Read existing Gold learning projection only. No model or feedback."""
        return view(symbol,"learning")

    @server.tool()
    def gold_entry_report(limit:int=10)->dict:
        """Latest actual Gold family decisions."""
        return view("XAUTUSD","entry",limit)

    @server.tool()
    def position_management_report(symbol:Market,limit:int=10)->dict:
        """Journal-observed protection and management actions."""
        return view(symbol,"management",limit)

    @server.tool()
    def trade_intelligence_report(symbol:Market,limit:int=10)->dict:
        """Gold strategy attribution and verified closed episodes."""
        return view(symbol,"trades",limit)

    @server.tool()
    def capital_allocation_report(symbol:Market,limit:int=10)->dict:
        """Account exposure and wallet evidence with timestamps."""
        return view(symbol,"capital",limit)

    def deprecated():
        return dict(**SCOPE,available=False,deprecated=True,status="retired_btc_only",
                    reason="No supported XAUTUSD data source. No BTC resources accessed.")

    @server.tool()
    def liquidation_status(symbol:Market="XAUTUSD")->dict:
        """Deprecated. No supported Gold source."""
        return deprecated()

    @server.tool()
    def liquidation_history(symbol:Market,start:int,end:int,limit:int=100,offset:int=0)->dict:
        """Deprecated. No supported Gold source."""
        return deprecated()

    @server.tool()
    def positioning_history(symbol:Market,start:int,end:int,limit:int=100,offset:int=0)->dict:
        """Deprecated. No supported Gold source."""
        return deprecated()

    @server.tool()
    def liquidation_ema_backtest(symbol:Market,start:int,end:int,split:int)->dict:
        """Deprecated. No supported Gold source."""
        return deprecated()

    @server.tool()
    def liquidation_forward_validation(symbol:Market="XAUTUSD")->dict:
        """Deprecated. No supported Gold source."""
        return deprecated()

    # Reuse all eight historical tools. They consume archived research snapshots
    # and must never be represented as current execution or attributed returns.
    if research is None:
        from recover_trading.tb2_intelligence_tools import register as intel
        from recover_trading.tb2_backtest_tools import register_backtests
        research=(intel,register_backtests)
    from functools import wraps
    class Archive:
        def tool(self):
            def bind(fn):
                if fn.__name__ not in ("historical_candles","ema_backtest","trade_replay","backtest_comparison",
                        "learning_evidence_report","market_regime_report","research_status","saved_research_validation"):
                    return fn
                @wraps(fn)
                def archived(*args,**kwargs):
                    import inspect
                    values=inspect.signature(fn).bind(*args,**kwargs)
                    if values.arguments.get("symbol","XAUTUSD")!="XAUTUSD":
                        raise ValueError("Gold only")
                    data=fn(*args,**kwargs)
                    if not isinstance(data,dict):
                        return dict(**SCOPE,status="invalid_research_response",available=False)
                    if fn.__name__=="saved_research_validation" and "markets" in data:
                        scoped=[m for m in data["markets"] if isinstance(m,dict) and m.get("symbol")=="XAUTUSD"]
                        if len(scoped)!=1:
                            return dict(**SCOPE,status="gold_audit_unavailable",available=False)
                        data={k:data.get(k) for k in ("version","snapshot_started_utc","snapshot_finished_utc","audit_age_seconds")}
                        data.update(markets=scoped,status="archived_gold_validation")
                    return {**data,"reporting_scope":"historical_research","execution_effect":"none"}
                server.tool()(archived)
                return fn
            return bind
    paths=dict(data_dir="/var/lib/recover-mcp-snapshots/demo",
               learning_dir="/var/lib/recover-mcp-snapshots/outcome-learning")
    research[0](Archive(),**paths,audit_file="/opt/recover-mcp/research-audit.json")
    research[1](Archive(),**paths)


def main():
    import sys
    from mcp.server.fastmcp import FastMCP
    sys.path.insert(0,"/opt/recover-gold/components/analytics/releases/gold-only-01")
    server=FastMCP("Recover Trading",instructions="Read-only XAUTUSD demo reporting and archived research.")
    register(server)
    server.run(transport="stdio")


if __name__=="__main__":
    main()
