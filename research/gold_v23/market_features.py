"""Shared, immutable XAUTUSD feature and cost contracts for offline arbitration.

Inputs are completed-bar observations, not a live feed. Optional data remains
unknown instead of being fabricated. All thresholds are research hypotheses.
"""
from dataclasses import dataclass
from .contracts import finite
from .opening_range_breakout import Session, valid_session

@dataclass(frozen=True)
class Features:
    boundary: int
    as_of: int
    close: float
    prior_close: float
    atr: float
    bid: float
    ask: float
    prior_atr: float|None=None
    ema9: float|None=None
    ema21: float|None=None
    hourly_ema20: float|None=None
    hourly_ema50: float|None=None
    mid_direction: int|None=None
    adx5: float|None=None
    adx15: float|None=None
    macd: float|None=None
    prior_macd: float|None=None
    bandwidth: float|None=None
    prior_bandwidth: float|None=None
    compression_percentile: float|None=None
    vwap: float|None=None
    prior_vwap: float|None=None
    sessions: tuple[Session,...]=()
    session_vwaps: tuple[tuple[Session,float],...]=()

    @property
    def spread(self):
        return self.ask-self.bid

    def entry(self,side):
        return self.ask if side==1 else self.bid

    def valid(self):
        required=(self.close,self.prior_close,self.atr,self.bid,self.ask)
        if (type(self.boundary) is not int or type(self.as_of) is not int
            or self.boundary<=0 or self.boundary%300
            or not 0<=self.as_of-self.boundary<300
            or not finite(*required) or min(required)<=0 or self.bid>self.ask):
            return False
        positive=(self.prior_atr,self.ema9,self.ema21,self.hourly_ema20,
                  self.hourly_ema50,self.bandwidth,self.prior_bandwidth,
                  self.vwap,self.prior_vwap)
        if any(v is not None and (not finite(v) or v<=0) for v in positive):
            return False
        if any(v is not None and (not finite(v) or not 0<=v<=100)
               for v in (self.adx5,self.adx15,self.compression_percentile)):
            return False
        if any(v is not None and not finite(v) for v in (self.macd,self.prior_macd)):
            return False
        if self.mid_direction is not None and (type(self.mid_direction) is not int or self.mid_direction not in (-1,0,1)):
            return False
        return (type(self.sessions) is tuple and all(valid_session(w) for w in self.sessions)
                and len({w.name for w in self.sessions})==len(self.sessions)
                and type(self.session_vwaps) is tuple
                and all(type(row) is tuple and len(row)==2 and row[0] in self.sessions
                        and finite(row[1]) and row[1]>0 for row in self.session_vwaps)
                and len({row[0] for row in self.session_vwaps})==len(self.session_vwaps))

@dataclass(frozen=True)
class Economics:
    tick: float
    contract_units: float
    risk_budget_usd: float
    max_contracts: int
    # Explicit round trip costs per gold unit (not per contract).
    commission: float
    adverse_execution: float
    funding: float

    @property
    def costs(self):
        return self.commission+self.adverse_execution+self.funding

    def valid(self):
        return (finite(self.tick,self.contract_units,self.risk_budget_usd,self.commission,
                       self.adverse_execution,self.funding) and
                min(self.tick,self.contract_units,self.risk_budget_usd)>0 and
                min(self.commission,self.adverse_execution,self.funding)>=0
                and finite(self.costs) and type(self.max_contracts) is int and self.max_contracts>=1)

    def kwargs(self):
        return dict(tick=self.tick,contract_units=self.contract_units,
                    risk_budget_usd=self.risk_budget_usd,max_contracts=self.max_contracts,
                    costs_per_unit=self.costs)

@dataclass(frozen=True)
class Regime:
    primary: str
    trend_side: int
    active_openings: tuple[str,...]
    thin_liquidity: bool
    evidence: tuple[str,...]

def classify(f: Features)->Regime:
    if not f.valid():
        raise ValueError("invalid_features")
    evidence=[]
    trend=0
    if f.hourly_ema20 is not None and f.hourly_ema50 is not None:
        diff=f.hourly_ema20-f.hourly_ema50
        sign=1 if diff>0 else -1 if diff<0 else 0
        if sign and f.mid_direction==sign and f.adx15 is not None and f.adx15>=25:
            trend=sign
            evidence.append("aligned_hourly_mid_trend")
    expansion=(f.prior_atr is not None and f.bandwidth is not None
               and f.prior_bandwidth is not None and f.atr>=1.2*f.prior_atr
               and f.bandwidth>=1.25*f.prior_bandwidth)
    compression=(f.compression_percentile is not None and f.compression_percentile<=25
                 and f.bandwidth is not None and f.prior_bandwidth is not None
                 and f.bandwidth<=f.prior_bandwidth)
    ranging=(f.adx5 is not None and f.adx5<=22 and f.vwap is not None
             and f.prior_vwap is not None and abs(f.vwap-f.prior_vwap)<=.15*f.atr)
    primary=("expansion" if expansion else "compression" if compression else
             "trend" if trend else "range" if ranging else "mixed")
    evidence.append(primary)
    active=tuple(sorted(w.name for w in f.sessions if w.range_end<=f.boundary and f.as_of<w.entry_cutoff))
    if active:
        evidence.append("reference_opening_window")
    thin=f.spread>.2*f.atr
    if thin:
        evidence.append("wide_spread")
    return Regime(primary,trend,active,thin,tuple(evidence))

