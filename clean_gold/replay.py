"""Offline sequential replay using confirmed candles and next-bar fills."""
from .engine import preview
from .strategy import bracket, NY
from .backtest import exit_on_bar, net_pnl

def replay(bars, frames, *, initial_equity, contract_size, lot_step, min_lots,
           risk_fraction=0.01, leverage=20, atr_multiplier=1.5, fee_rate=0.0005):
    equity=float(initial_equity)
    if equity<=0: raise ValueError("Positive equity required")
    peak=equity
    drawdown=0.0
    trades=[]
    pending=None
    position=None
    last_day=None
    previous=None
    for bar in bars:
        if bar.open_time.tzinfo is None or bar.close_time.tzinfo is None or bar.open_time>=bar.close_time or (previous and bar.open_time<previous):
            raise ValueError("Bars must be chronological and nonoverlapping")
        previous=bar.close_time
        if pending is not None:
            stop,target=bracket(pending["side"],bar.open,pending["atr"],atr_multiplier)
            position=dict(side=pending["side"],entry=bar.open,stop=stop,target=target,
                          lots=float(pending["sizing"]["lots"]),entry_time=bar.open_time)
            pending=None
        if position is not None:
            hit=exit_on_bar(position["side"],position["stop"],position["target"],bar)
            if hit:
                reason,price=hit
                pnl=net_pnl(position["side"],position["entry"],price,position["lots"],contract_size,fee_rate)
                equity+=pnl["net"]
                peak=max(peak,equity)
                drawdown=max(drawdown,(peak-equity)/peak)
                trades.append(dict(position,exit_price=price,exit_bar_close=bar.close_time,reason=reason,**pnl))
                position=None
        if position is None and equity>0:
            decision=preview(frames=frames,bar_open=bar.open_time,bar_close=bar.close_time,
                last_trade_date=last_day,flat=True,equity=equity,available_margin=equity,
                reference_price=bar.close,contract_size=contract_size,lot_step=lot_step,min_lots=min_lots,
                risk_fraction=risk_fraction,leverage=leverage,atr_multiplier=atr_multiplier,fee_rate=fee_rate)
            if decision["status"]=="preview":
                pending=decision
                last_day=bar.close_time.astimezone(NY).date()
    wins=sum(t["net"]>0 for t in trades)
    gains=sum(max(t["net"],0) for t in trades)
    losses=sum(max(-t["net"],0) for t in trades)
    return dict(trades=trades,closed_trades=len(trades),wins=wins,
                win_rate=wins/len(trades) if trades else None,
                profit_factor=gains/losses if losses else None,
                initial_equity=initial_equity,closed_equity=equity,
                net_profit=equity-initial_equity,max_closed_equity_drawdown=drawdown,
                open_position=position,pending_signal=pending)
