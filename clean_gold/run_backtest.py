"""Offline CSV backtest CLI. No network, credentials or order submission."""
import argparse
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from .history import load_bars, load_frames
from .replay import replay

def encode(value):
    if isinstance(value,datetime): return value.isoformat()
    if isinstance(value,Decimal): return str(value)
    raise TypeError(type(value).__name__)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--execution",required=True)
    p.add_argument("--timeframe",choices=("1m","5m"),default="1m")
    for frame in ("15m","1h","4h"):
        p.add_argument("--"+frame,required=True,dest="frame_"+frame)
    p.add_argument("--equity",type=float,required=True)
    p.add_argument("--contract-size",type=float,required=True)
    p.add_argument("--lot-step",type=float,required=True)
    p.add_argument("--min-lots",type=float,required=True)
    p.add_argument("--risk",type=float,default=.01)
    p.add_argument("--leverage",type=float,default=20)
    p.add_argument("--atr-multiplier",type=float,default=1.5)
    p.add_argument("--fee-rate",type=float,default=.0005)
    p.add_argument("--output",required=True)
    a=p.parse_args()
    frames=load_frames({f:getattr(a,"frame_"+f) for f in ("15m","1h","4h")})
    bars=load_bars(a.execution,a.timeframe)
    result=replay(bars,frames,initial_equity=a.equity,contract_size=a.contract_size,
        lot_step=a.lot_step,min_lots=a.min_lots,risk_fraction=a.risk,leverage=a.leverage,
        atr_multiplier=a.atr_multiplier,fee_rate=a.fee_rate)
    report={"mode":"offline","instrument":"XAUTUSD (user supplied data)",
            "configuration":vars(a),"execution_bars":len(bars),
            "limitations":["No funding or liquidation simulation","Closed-equity drawdown only",
                           "Stop-first ambiguous candles","Input provenance not verified"],
            "result":result}
    with Path(a.output).open("x",encoding="utf-8") as f:
        json.dump(report,f,default=encode,allow_nan=False,indent=2)
    print("Offline report written:",a.output)

if __name__=="__main__":
    main()
