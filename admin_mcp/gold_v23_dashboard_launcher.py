"""Extend the existing policy-bridge launcher; preserve its PIN/Auth backend.

The optional package path is set only by the reviewed service configuration.
No credentials, new listeners, authentication fallback or database write grants.
"""
import os,runpy,sys
from policy_bridge import RemoteRegistry,remote_v23_registry,v23_binding,DB
from research.gold_v22.dashboard import backend
backend.Registry=RemoteRegistry
V23_PACKAGE=None


def wrap(create_handler,package):
    root,manifest,config=v23_binding(package)
    # Keep current dashboard/PIN modules first. Add only the signed Gold source
    # for the V2.3 policy and read-only reporting implementation.
    sys.path.insert(1,str(root))
    from research.gold_v23.operational_projection import mount_dashboard,ReadOnlyJournal
    from research.gold_v23.execution_contract import Scope
    def handler(state,*args,**kwargs):
        base=create_handler(state,*args,**kwargs)
        existing=backend.configured(DB,state.storage_maintenance)
        scope=Scope(config["account_id"],config["product_id"])
        journal=ReadOnlyJournal('/var/lib/recover-trading/gold-v23-execution/v23-execution-operational.sqlite',scope)
        registry=remote_v23_registry(scope.account_id)
        current=mount_dashboard(base,journal,registry,existing,kwargs.get('allowed_hosts') or ())
        from reporting_v105.dashboard import mount as reporting_mount
        return reporting_mount(current,existing,kwargs.get('allowed_hosts') or ())
    return handler


def main():
    package=V23_PACKAGE
    if package:
        import tradebot.dashboard
        tradebot.dashboard.create_handler=wrap(tradebot.dashboard.create_handler,package)
    runpy.run_module('tradebot.nexus_staging',run_name='__main__',alter_sys=True)

if __name__=='__main__':main()
