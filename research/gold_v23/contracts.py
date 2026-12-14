"""Offline Gold V2.3 contracts. No broker access or execution authority."""
from dataclasses import dataclass
from math import isfinite, floor, ceil
from typing import Literal

Side = Literal[1, -1]
Action = Literal["maintain", "close", "update_stop", "update_target"]
FAMILY = "mark_trend_pullback"
VERSION = "gold-v23-trend-pullback.1"

def finite(*values):
    return all(isinstance(x, (int, float)) and not isinstance(x, bool) and isfinite(x) for x in values)

def tick_floor(value, tick):
    return round(floor(value / tick + 1e-9) * tick, 10)

def tick_ceil(value, tick):
    return round(ceil(value / tick - 1e-9) * tick, 10)

@dataclass(frozen=True)
class EntryPlan:
    family: str
    version: str
    side: Side
    entry: float
    stop: float
    target: float
    atr: float
    contracts: int
    risk_usd: float
    net_reward_usd: float
    costs_per_unit: float

@dataclass(frozen=True)
class Decision:
    action: Action
    reason: str
    stop: float | None = None
    target: float | None = None

@dataclass(frozen=True)
class Position:
    plan: EntryPlan
    fill: float
    current_stop: float
    current_target: float
    extensions: int = 0

@dataclass(frozen=True)
class MarketUpdate:
    mark: float
    close: float
    atr: float
    completed_bars: int
    best_completed_close: float
    confirmed_trailing_swing: float | None = None
    next_structural_target: float | None = None
    trend_aligned: bool = True
    structure_invalidated: bool = False
    momentum_confirmed: bool = False
    costs_per_unit: float | None = None
