"""Explain an already-declined native candidate on the evidence worker only.

The trusted planner is replayed with its frozen arguments. Observe its actual
return site, then resolve the short-circuited guard in the signed source.
There is no instrumentation on the execution thread or execution path.
"""
import ast
import builtins
import inspect
import operator
import sys
from functools import lru_cache
from math import isfinite
from .arbitration import REGISTRY

PLANNERS = {family:fn for family,_,_,fn in REGISTRY}
OPS = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,
       ast.Div:operator.truediv,ast.Mod:operator.mod}
REL = {ast.Lt:("<",">=",operator.lt),ast.Gt:(">", "<=",operator.gt),
       ast.LtE:("<=",">",operator.le),ast.GtE:(">=","<",operator.ge),
       ast.Eq:("==","!=",operator.eq),ast.NotEq:("!=","==",operator.ne),
       ast.Is:("is","is not",operator.is_),ast.IsNot:("is not","is",operator.is_not),
       ast.In:("in","not in",lambda x,y:x in y),
       ast.NotIn:("not in","in",lambda x,y:x not in y)}


@lru_cache(maxsize=6)
def guards(fn):
    src, line = inspect.getsourcelines(fn)
    tree = ast.increment_lineno(ast.parse("".join(src)),line-1)
    return {ret.lineno:test.test for test in ast.walk(tree) if isinstance(test,ast.If)
            for ret in test.body if isinstance(ret,ast.Return)}


def operand(node, env):
    def val(n):
        return operand(n,env)
    if isinstance(node,ast.Constant):return node.value
    if isinstance(node,ast.Name):
        if node.id in env:return env[node.id]
        if node.id in ("min","max","abs","type","isinstance","int","bool","float","len"):
            return getattr(builtins,node.id)
    if isinstance(node,ast.Attribute) and not node.attr.startswith("_"):
        return getattr(val(node.value),node.attr)
    if isinstance(node,ast.Tuple):return tuple(map(val,node.elts))
    if isinstance(node,ast.IfExp):return val(node.body if val(node.test) else node.orelse)
    if isinstance(node,ast.Slice):return slice(*(val(n) if n else None for n in (node.lower,node.upper,node.step)))
    if isinstance(node,ast.Subscript):return val(node.value)[val(node.slice)]
    if isinstance(node,ast.BinOp):return OPS[type(node.op)](val(node.left),val(node.right))
    if isinstance(node,ast.UnaryOp):return {ast.Not:operator.not_,ast.USub:operator.neg}[type(node.op)](val(node.operand))
    if isinstance(node,ast.Call) and isinstance(node.func,ast.Name) and node.func.id in (
            "min","max","abs","isinstance","len","type","finite","valid_bar","valid_session",
            "valid_range","valid_vwap","sequential","isfinite"):
        args=[]
        for item in node.args:
            if isinstance(item,ast.Starred):args.extend(val(item.value))
            else:args.append(val(item))
        return val(node.func)(*args)
    if isinstance(node,ast.BoolOp):
        return (all if isinstance(node.op,ast.And) else any)(val(v) for v in node.values)
    if isinstance(node,ast.Compare):
        return all(test[-1](x,y) for _,test,x,y,_ in comparisons(node,env))
    raise ValueError("unavailable_operand")


def comparisons(node,env):
    left=node.left
    for op,right in zip(node.ops,node.comparators):
        yield left,REL[type(op)],operand(left,env),operand(right,env),right
        left=right


def decisive(node,env,want=False):
    if isinstance(node,ast.UnaryOp) and isinstance(node.op,ast.Not):
        return decisive(node.operand,env,not want)
    if isinstance(node,ast.BoolOp):
        for child in node.values:
            if bool(operand(child,env))!=want:return decisive(child,env,want)
    if isinstance(node,ast.Compare):
        for left,test,x,y,right in comparisons(node,env):
            if bool(test[-1](x,y))!=want:
                return left.lineno,ast.unparse(left),x,test[0 if want else 1],ast.unparse(right),y
    return node.lineno,ast.unparse(node),not want,"==",str(want),want


def scalar(v):
    if isinstance(v,bool) or v is None:return v
    if type(v) in (float,int) and isfinite(v):return v
    if isinstance(v,type):return v.__name__
    if isinstance(v,tuple) and all(type(x) in (float,int) for x in v):return list(v)
    return "present"


def explain(candidate,economics):
    fn=PLANNERS[candidate.family]
    if sys.getprofile() is not None:return dict(status="profile_busy")
    sites=guards(fn)
    where=[]
    def observe(frame,event,arg):
        if event=="return" and frame.f_code is fn.__code__ and arg is None:
            where.append((frame.f_lineno,dict(frame.f_locals)))
    try:
        sys.setprofile(observe)
        plan=fn(candidate.setup,**economics.kwargs())
    finally:
        sys.setprofile(None)
    if plan is not None:return dict(status="replay_disagrees")
    line,env=where[0]
    guard=sites[line]
    desc=ast.unparse(guard)
    try:
        ln,name,x,op,rhs,y=decisive(guard,{**fn.__globals__,**env})
    except (TypeError,ValueError,KeyError,AttributeError,ArithmeticError,IndexError):
        ln,name,x,op,rhs,y=guard.lineno,desc,True,"==","False",False
    operands=(name+" "+rhs).lower()
    category="market"
    if any(k in operands for k in ("quantity","risk_budget","max_contracts","unit_risk")) or name=="q":
        category="sizing"
    elif any(k in operands for k in ("net","reward","cost","risk","spread")):
        category="economics"
    elif any(k in operands for k in ("finite","valid","type(","sequential","revision","setup_id","none")):
        category="feature"
    distance=abs(x-y) if type(x) in (int,float) and type(y) in (int,float) and isfinite(x-y) else None
    return dict(status="declined",category=category,condition=name,line=ln,
                source=fn.__module__.split(".")[-1]+".py",return_line=line,
                actual=scalar(x),required=scalar(y),operator=op,threshold=rhs,distance=distance)


def annotate(row,candidates,economics):
    index={(c.family,c.setup.side):c for c in candidates}
    for f in row["families"]:
        for d in f.get("directions",()):
            if d.get("reason")!="strategy_declined":continue
            try:d["decisive"]=explain(index[f["family"],d["side"]],economics)
            except Exception:d["decisive"]={"status":"unavailable"}
