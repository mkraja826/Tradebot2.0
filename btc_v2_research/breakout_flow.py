"""Experimental confirmation only. Missing historical flow is not zero flow."""
import math

def confirm(side,asof,flow,oi,book):
    if side not in (-1,1):
        raise ValueError("invalid direction")
    checks={}
    for name,row,age in (("flow",flow,30),("oi",oi,300),("book",book,15)):
        if not row or row.get("coverage_verified") is not True:
            return {"status":"unavailable","reason":name+"_coverage","execution_eligible":False}
        if not isinstance(row.get("available_at"),(int,float)) or not math.isfinite(row["available_at"]) or not 0<=asof-row["available_at"]<=age:
            return {"status":"unavailable","reason":name+"_freshness","execution_eligible":False}
    for row,key in ((flow,"delta_ratio"),(oi,"change_pct"),(book,"imbalance")):
        if not isinstance(row.get(key),(int,float)) or not math.isfinite(row[key]):
            return {"status":"unavailable","reason":key,"execution_eligible":False}
    if abs(flow["delta_ratio"])>1 or abs(book["imbalance"])>1:
        raise ValueError("invalid normalized feature")
    checks["aggressive_flow"]=side*flow["delta_ratio"]>=.10
    checks["position_expansion"]=oi["change_pct"]>0
    checks["displayed_liquidity"]=side*book["imbalance"]>=.05
    return {"status":"observed","checks":checks,"research_confirmed":all(checks.values()),"execution_eligible":False}
