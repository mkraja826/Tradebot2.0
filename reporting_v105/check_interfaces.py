"""Offline review against one captured observation and exact signed Admin sources."""
import contextlib
import hashlib
import inspect
import json
import os
from pathlib import Path
import sys
import types
from unittest.mock import Mock, patch
from http.client import HTTPMessage
from io import BytesIO
from . import analytics, admin_build, contract, dashboard
from .admin_view import CHECKS
from .publish import validate

class Registry:
    def __init__(self,*args,**kwargs):
        self.tools={}
    def tool(self):
        def add(fn):
            assert fn.__name__ not in self.tools
            self.tools[fn.__name__]=fn
            return fn
        return add
    def run(self,transport):
        assert transport=="stdio"


class Base:
    def _headers(self,n,mime,status):
        self.code=status


def page(doc,authorized=True,method="GET",host="localhost"):
    existing=Mock()
    existing.authorize.return_value=authorized
    handler=dashboard.mount(Base,existing,reader=lambda:doc)()
    handler.headers=HTTPMessage()
    handler.headers.add_header("Host",host)
    handler.client_address=("127.0.0.1",0)
    handler.wfile=BytesIO()
    handler.path=dashboard.API
    handler.reporting(method)
    return handler.code,json.loads(handler.wfile.getvalue())


def signed_admin(directory, manager,patched):
    # Invoke the real signed registration and transport registration in a mock
    # FastMCP registry. No command processor, server, socket or service launch.
    tb=types.ModuleType("tb2_admin")
    original=(directory/"tb2_admin.py").read_text()
    src=admin_build.render(original) if patched else original
    server=Registry()
    shim=types.ModuleType("mcp.server.fastmcp")
    shim.FastMCP=lambda *a,**kw:server
    with patch.dict(sys.modules,{"tb2_admin":tb,"mcp.server.fastmcp":shim}),patch.object(sys,"path",[str(directory),*sys.path]):
        exec(compile(src,"tb2_admin.py","exec"),tb.__dict__)
        vm=types.ModuleType("vm_connector")
        exec(compile((directory/"vm_connector.py").read_bytes(),"vm_connector.py","exec"),vm.__dict__)
        vm.OperationClient=lambda:manager
        vm.serve()
    return server.tools,tb


def exercise(src,admin,baseline):
    doc=contract.build(src)
    now=src['as_of']
    validate(doc,now)
    assert doc["runtime_fresh"]
    r=Registry()
    analytics.register(r,reader=lambda:validate(doc,now))
    names={k for k in baseline["schemas"] if not k.startswith("admin_")}
    assert set(r.tools)==names
    manager=Mock()
    before,_=signed_admin(admin,manager,False)
    # Do not move either observation in time. Replay at the later of the two.
    compared_at=max(now,baseline["post"].get("observed_at",0))
    with patch("time.time",return_value=compared_at):
        after,tb=signed_admin(admin,manager,True)
    expected=set(baseline["admin"]["tools"])|{"connector_revision"}
    assert set(after)==set(before)==expected and len(after)==77
    for name,fn in after.items():
        assert str(inspect.signature(fn))==str(inspect.signature(before[name])),name
    for name,fn in r.tools.items():
        schema=baseline["schemas"][name]["args"]
        for arg in inspect.signature(fn).parameters:
            assert arg+":" in schema or arg+"?:" in schema,(name,arg)
    with patch.dict(os.environ,{"RECOVER_ADMIN_COMMIT":admin_build.BASE}):
        assert after["connector_revision"]()["commit"]==admin_build.BASE
    # Route two fixture mutations to a mock only. The live operations client
    # and release manager are never used by the test.
    manager.request.return_value={"fixture":True}
    assert after["gold_entry_pause"](contract.COMMIT,contract.MANIFEST,"0"*64)=={"fixture":True}
    assert manager.request.call_args.args[0]=="gold_entry_pause"
    assert after["sync_source"](contract.COMMIT)=={"fixture":True}
    assert manager.request.call_args.args[0]=="sync_source"
    manager.reset_mock()
    calls={}
    for name in sorted(names):
        if name in analytics.RETIRED:
            params=inspect.signature(r.tools[name]).parameters
            result=r.tools[name](**{k:{"symbol":"XAUTUSD","start":1,"end":3,"split":2}[k]
                                     for k,p in params.items() if p.default==p.empty})
            assert result["deprecated"] and result["execution_effect"]=="none"
            calls[name]="explicitly retired"
        elif name in {"research_status","historical_candles","market_regime_report","learning_evidence_report",
                      "saved_research_validation","ema_backtest","trade_replay","backtest_comparison"}:
            calls[name]="archive schema"
        else:
            kw={} if name=="gold_entry_report" else {"symbol":"XAUTUSD"}
            if name=="trading_cost_report":kw.update(start=contract.START,end=now+1)
            data=r.tools[name](**kw)
            assert data["snapshot_id"]==doc["snapshot_id"]
            assert data["performance"]==doc["performance"]
            if name=="trading_cost_report":assert data["window"]==doc["performance"]
            if name=="trade_history":assert data["trades"]==doc["trades"]
            calls[name]="projection passed"
    # Inject the frozen clock into the exact rendered reader without changing
    # the production verifier or opening the live Admin transport.
    with patch.object(tb,"_gold_diagnostic_export",return_value={"service_running":True,"runtime_fresh":False}),patch("time.time",return_value=compared_at):
        manager.inspect.return_value=baseline["post"]
        results={}
        for name in ("gold_execution_health","gold_control_status"):
            # Substitute the reader only in the fixture's nested wrapper.
            read_cell=after[name].__closure__[after[name].__code__.co_freevars.index("reader")]
            read_cell.cell_contents=lambda:validate(doc,compared_at)
            results[name]=after[name]()
            assert results[name]["reporting"]==analytics.metrics(doc)
            assert results[name]["controller_status"]==doc["controller"]
    assert not manager.request.called and not manager.execute.called
    code,body=page(doc)
    assert code==200 and body==doc
    assert page(doc,False)[0]==403 and page(doc,True,"POST")[0]==405
    assert page(doc,True,host="foreign.invalid")[0]==403
    assert page(None)[0]==503
    return {"comparison_epoch":compared_at,"snapshot":doc,"admin_signatures":{k:str(inspect.signature(v)) for k,v in after.items()},
            "analytics":calls,"admin_reports":results,"dashboard":"fixture GET passed"}


if __name__=="__main__":
    base=Path(sys.argv[1])
    src=json.loads((base/sys.argv[2]).read_bytes())
    result=exercise(src,base/"admin/admin_mcp",json.loads((base/"baseline.json").read_bytes()))
    (base/"comparison.json").write_bytes(contract.encode(result))
    print(len(result["admin_signatures"]),len(result["analytics"]),result["snapshot"]["performance"])
