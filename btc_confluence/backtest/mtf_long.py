"""Minute replay for equal thirds, one position, equity risk sizing, no orders."""
import numpy as np
import pandas as pd
from . import compute_metrics
from .execution import stop_target, fill_price

RISK = dict(initial_capital=1000., risk_pct=.01, fee_rate=.001, slippage_rate=.0005)


def simulate_trade(minutes, candidate, equity=1000., funding=None, risk=None, *, target_factory=None):
    cfg=dict(RISK,**(risk or {}));t=pd.Timestamp(candidate['entry_time'])
    w=minutes.loc[minutes.index>=t]
    if w.empty or w.index[0]!=t:return None,None
    entry=fill_price(w.open.iloc[0],1,cfg['slippage_rate'],True)
    stop=float(candidate['stop'])
    targets=target_factory(entry,candidate['context']) if target_factory else candidate['targets']
    if targets is None:return None,None
    if not float(w.open.iloc[0])>stop or not stop<entry<targets[0] or not all(a<b for a,b in zip(targets,targets[1:])):return None,None
    distance=entry-stop
    actual_rr=(targets[0]-entry)/distance
    if candidate.get('components',{}).get('rr',False) and actual_rr<2:return None,None
    qty=equity*cfg['risk_pct']/distance
    # Perpetual proxy: no 1x spot cap; report implied leverage explicitly.
    fees=qty*entry*cfg['fee_rate'];cash=equity-fees;gross=0.;fund=0.;remaining=1.;k=0;exits=[];marks=[]
    rates=[] if funding is None else sorted((s,v) for s,v in funding.items() if s>t)
    funding_i=0
    raw_entry=float(w.open.iloc[0]);gross_unadjusted=0.
    for row in w.itertuples():
        stamp=row.Index
        # Entry at a settlement timestamp pays no prior holding-period funding.
        settled=0.
        while funding_i<len(rates) and rates[funding_i][0]<=stamp:
            settled+=rates[funding_i][1];funding_i+=1
        if settled:
            cost=qty*remaining*row.open*settled;fund+=cost;cash-=cost
        price,reason=stop_target(row,stop,targets[k])
        fills=[]
        if reason=='stop':fills=[(remaining,price,reason)]
        elif reason=='take_profit':
            while k<3 and row.high>=targets[k]:
                fraction=remaining if k==2 else 1/3
                fills.append((fraction,targets[k],f'tp{k+1}'))
                remaining-=fraction;k+=1
                if k==1:
                    stop=entry
                    if row.low<=stop:break
            # Unknown sequence after TP1: conservative BE within same minute.
            if remaining>1e-10 and row.low<=stop:
                fills.append((remaining,stop,'breakeven'));remaining=0.
            # Remaining is updated again below only for the stop branch.
        elif stamp==w.index[-1]:fills=[(remaining,row.close,'cap_mtm')]
        for fraction,raw_price,why in fills:
            px=fill_price(raw_price,1,cfg['slippage_rate']);f=qty*fraction*px*cfg['fee_rate']
            pnl=qty*fraction*(px-entry);cash+=pnl-f;gross+=pnl;fees+=f
            gross_unadjusted+=qty*fraction*(raw_price-raw_entry)
            exits.append(dict(time=stamp,price=px,raw_price=raw_price,fraction=fraction,reason=why))
            if why in ('stop','cap_mtm'):remaining-=fraction
        if reason=='take_profit' and remaining>1e-10 and stamp==w.index[-1]:
            px=fill_price(row.close,1,cfg['slippage_rate']);f=qty*remaining*px*cfg['fee_rate']
            pnl=qty*remaining*(px-entry);cash+=pnl-f;gross+=pnl;fees+=f
            gross_unadjusted+=qty*remaining*(row.close-raw_entry)
            exits.append(dict(time=stamp,price=px,raw_price=row.close,fraction=remaining,reason='cap_mtm'));remaining=0.
        marks.append((stamp,cash+qty*remaining*(row.close-entry)))
        if remaining<1e-10:break
    pnl=cash-equity
    record=dict(candidate,targets=targets,planned_targets=candidate['targets'],entry=entry,raw_entry=raw_entry,qty=qty,entry_equity=equity,
                implied_leverage=qty*entry/equity,exit_time=exits[-1]['time'],exit=exits[-1]['price'],
                exits=exits,pnl=pnl,fees=fees,funding=fund,r_multiple=pnl/(qty*distance),
                gross_r=gross_unadjusted/(qty*distance),exit_reason=exits[-1]['reason'],
                cap_mtm=exits[-1]['reason']=='cap_mtm',
                missing_minutes=int((exits[-1]['time']-t)/pd.Timedelta(minutes=1))+1-len(marks),actual_rr=(targets[0]-entry)/distance)
    return record,pd.Series(dict(marks),dtype=float)


def run_portfolio(minutes,candidates,funding=None,risk=None, *, target_factory=None):
    cfg=dict(RISK,**(risk or {}));equity=cfg['initial_capital'];trades=[]
    curve=pd.Series(equity,index=minutes.index,dtype=float)
    busy=None
    for c in sorted(candidates,key=lambda x:x['entry_time']):
        if busy is not None and c['entry_time']<=busy:continue
        if equity<=0:break
        trade,marks=simulate_trade(minutes,c,equity,funding,cfg,target_factory=target_factory)
        if trade is None:continue
        trades.append(trade);busy=trade['exit_time'];equity+=trade['pnl']
        curve.loc[marks.index]=marks;curve.loc[curve.index>busy]=equity
    metrics=compute_metrics(pd.DataFrame(trades),curve,cfg['initial_capital'])
    metrics['gross_avg_r']=float(np.mean([t['gross_r'] for t in trades])) if trades else 0.
    return dict(trades=trades,metrics=metrics),curve
