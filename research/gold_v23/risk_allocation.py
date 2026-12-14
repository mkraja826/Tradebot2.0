"""M14: offline demo-only sizing after M13 arbitration.

No broker, order, account lookup or execution authority. Account inputs are
caller-supplied research evidence. Default multipliers are uncalibrated.
"""
from dataclasses import dataclass, replace
from math import floor
from .contracts import EntryPlan, finite
from .market_features import Features, Economics
from .arbitration import arbitrate, Result, FAMILIES, VERSION as ARBITRATION_VERSION

VERSION="gold-v23-risk-allocation.1"
WEIGHTS=tuple(zip(FAMILIES,(1.,.9,.85,.7,.7,.8)))
EPS=1e-8

@dataclass(frozen=True)
class DemoCapital:
    environment: str
    symbol: str
    equity_usd: float
    available_margin_usd: float
    leverage: float
    flat: bool
    pending_entry: bool

    def valid(self):
        return (self.environment=="delta_india_demo" and self.symbol=="XAUTUSD"
            and finite(self.equity_usd,self.available_margin_usd,self.leverage)
            and self.equity_usd>0 and 0<=self.available_margin_usd<=self.equity_usd
            and 1<=self.leverage<=20 and type(self.flat) is bool
            and type(self.pending_entry) is bool)

@dataclass(frozen=True)
class RiskPolicy:
    # Required caller limits: fractions, not percentages.
    max_equity_risk_fraction: float
    max_available_margin_fraction: float
    strategy_weights: tuple=WEIGHTS

    def valid(self):
        if (not finite(self.max_equity_risk_fraction,self.max_available_margin_fraction)
            or not 0<self.max_equity_risk_fraction<=1
            or not 0<self.max_available_margin_fraction<=1
            or type(self.strategy_weights) is not tuple
            or len(self.strategy_weights)!=len(FAMILIES)):
            return False
        keys=[]
        for row in self.strategy_weights:
            if (type(row) is not tuple or len(row)!=2 or row[0] not in FAMILIES
                or not finite(row[1]) or not 0<row[1]<=1):
                return False
            keys.append(row[0])
        return len(set(keys))==len(FAMILIES)

@dataclass(frozen=True)
class Allocation:
    plan: EntryPlan
    score: int
    family_weight: float
    score_factor: float
    volatility_factor: float
    spread_factor: float
    base_budget_usd: float
    adjusted_budget_usd: float
    margin_budget_usd: float
    estimated_margin_usd: float
    estimated_cost_usd: float
    notional_usd: float
    limiting_caps: tuple[str,...]

@dataclass(frozen=True)
class AllocationResult:
    status: str
    arbitration: Result|None=None
    allocation: Allocation|None=None
    version: str=VERSION
    execution_effect: str="none"

def volatility_factor(f: Features)->float:
    # Do not increase budget for quiet markets. Unknown reference gets a
    # conservative discount, not a fabricated ATR.
    if f.prior_atr is None:
        return .75
    return max(.35,min(1.,f.prior_atr/f.atr))

def score_factor(score: int)->float:
    # M13 scores are integer basis points of a 0..100 heuristic score.
    if type(score) is not int or not 0<=score<=10000:
        raise ValueError("invalid_opportunity_score")
    return .25+.75*score/10000

def allocate(f: Features,e: Economics,candidates,capital: DemoCapital,
             policy: RiskPolicy,*,modes=None,macro=None)->AllocationResult:
    """Re-run M13 using identical snapshot/economics; size only its winner.

    Never change strategy, entry, SL, TP, version or increase original quantity.
    If winner is unaffordable, return a diagnostic, not a different winner.
    Costs per unit are from M13, including estimated funding/adverse execution.
    Margin is a conservative simple notional/leverage estimate plus cost reserve,
    not an exchange margin quote or a guarantee of maximum loss.
    """
    if not isinstance(capital,DemoCapital) or not capital.valid():
        return AllocationResult("invalid_demo_capital")
    if not capital.flat or capital.pending_entry:
        return AllocationResult("existing_exposure_or_pending_entry")
    if not isinstance(policy,RiskPolicy) or not policy.valid():
        return AllocationResult("invalid_risk_policy")
    result=arbitrate(f,e,candidates,modes=modes,macro=macro)
    if result.selected is None:
        return AllocationResult(result.status,result)
    winner=result.selected
    p=winner.plan
    s=p.side
    try:
        sf=score_factor(winner.score)
        weight=dict(policy.strategy_weights)[p.family]
        vf=volatility_factor(f)
        spread_factor=.5 if f.spread>.2*f.atr else 1.
        base=min(e.risk_budget_usd,capital.equity_usd*policy.max_equity_risk_fraction)
        budget=base*weight*sf*vf*spread_factor
        margin_budget=capital.available_margin_usd*policy.max_available_margin_fraction
        risk_unit=(s*(p.entry-p.stop)+e.costs)*e.contract_units
        reward_unit=(s*(p.target-p.entry)-e.costs)*e.contract_units
        notional_unit=p.entry*e.contract_units
        cost_unit=e.costs*e.contract_units
        margin_unit=notional_unit/capital.leverage
        reserve_unit=margin_unit+cost_unit
        if (not finite(base,budget,margin_budget,risk_unit,reward_unit,notional_unit,
                       cost_unit,margin_unit,reserve_unit)
            or min(base,risk_unit,reward_unit,notional_unit,reserve_unit)<=0):
            return AllocationResult("invalid_allocation_economics",result)
        raw=(budget/risk_unit,margin_budget/reserve_unit)
        if not finite(*raw):
            return AllocationResult("invalid_allocation_economics",result)
        caps={"original_plan":p.contracts,"venue_cap":e.max_contracts,
              "adjusted_risk":floor(raw[0]),"available_margin":floor(raw[1])}
        q=min(caps.values())
        if q<1:
            return AllocationResult("insufficient_budget_for_one_contract",result)
        risk=q*risk_unit
        reward=q*reward_unit
        margin=q*margin_unit
        costs=q*cost_unit
        notional=q*notional_unit
        if (not finite(risk,reward,margin,costs,notional)
            or risk>budget+EPS or margin+costs>margin_budget+EPS):
            return AllocationResult("invalid_allocation_economics",result)
        sized=replace(p,contracts=q,risk_usd=risk,net_reward_usd=reward)
        return AllocationResult("allocated",result,Allocation(
            sized,winner.score,weight,sf,vf,spread_factor,base,budget,
            margin_budget,margin,costs,notional,
            tuple(sorted(k for k,v in caps.items() if v==q))))
    except (ValueError,TypeError,ArithmeticError,KeyError,AttributeError):
        return AllocationResult("invalid_allocation_economics",result)


