"""Task21 frozen, causal 4h/1h long pilot. No network or trading interfaces."""
from dataclasses import dataclass, asdict
import numpy as np
import pandas as pd
from btc_confluence.core.bars import resample_closed
from btc_confluence.indicators import atr, ema, swing_points, zigzag_points
from btc_confluence.levels.key_levels_v2 import KeyLevelsV2


@dataclass(frozen=True)
class Components:
    trend: bool = True                 # 1
    levels: bool = True                # 2: off disables A; B may still trade
    vegas: bool = True                 # 3: off disables B and band checks
    proximity: bool = True             # 4
    entry_a: bool = True               # 5A
    entry_b: bool = True               # 5B
    volume: bool = True                # 6
    skips: bool = True                 # 7
    stop: bool = True                  # 8: no safe fallback; off = no entries
    targets: bool = True               # 9: off = no entries
    rr: bool = True                    # 10


def target_prices(entry, context):
    """Ordered down-leg retracements; replace unavailable targets by resistances."""
    leg = context.get('down_leg')
    if leg is None:
        return None
    high, low = leg
    raw = [low + r*(high-low) for r in (.382, .5, .618)]
    resistance = sorted(set(z['lo'] for z in context['zones'] if z['role'] == -1 and z['lo'] > entry))
    out = []
    for value in raw:
        floor = out[-1] if out else entry
        if value <= floor:
            value = next((x for x in resistance if x > floor), None)
        if value is None:
            return None
        out.append(float(value))
    return out


def build_context(raw):
    """Full history replay. Snapshots are published at actual 4h close times.

    Reuses v2 endpoints/merging/tests, while trading zones use center +/-0.3%.
    The state machine never rewrites an earlier published snapshot or trendline.
    """
    h = resample_closed(raw, '1h', 60000, False)
    b = resample_closed(raw, '4h', 60000, False)
    a = atr(b.high, b.low, b.close, 14)
    median = b.volume.shift(1).rolling(20).median()
    bands = {n: ema(b.close, n) for n in (144,169,576,676)}
    pivots = {}
    for e in swing_points(b.high,b.low,3).itertuples():
        pivots.setdefault(e.confirm_pos, []).append(e)
    endpoints = []
    for tf in ('1d','4h'):
        f = resample_closed(raw, tf, 60000, False)
        for e in zigzag_points(f.high,f.low,f.close,atr(f.high,f.low,f.close,14),'atr',3.).itertuples():
            endpoints.append((e.confirm_time+pd.Timedelta(tf),e.price))
    endpoints.sort()
    tracker = KeyLevelsV2(2)
    ep = 0; highs=[]; lows=[]; active=None; broken=None; bullish=False; hh=None
    up_leg=None; down_leg=None; recent_breaks=[]; broken_supports=[]
    held={}; pending={}; touch_events=[]; last_drop=-100; snapshots=[]; lines=[]
    secondary=False; rally=False; rally_pos=None; latest_low=None
    prev_close=None
    for i,r in enumerate(b.itertuples()):
        end=r.Index+pd.Timedelta(hours=4)
        # Confirmed pivot events become usable only at this bar's close.
        for e in pivots.get(i,[]):
            if e.kind=='high':
                if lows and lows[-1].pivot_pos < e.pivot_pos:
                    up_leg=(lows[-1].price,e.price)
                if broken and e.pivot_pos > broken['break_pos'] and e.price > broken['high']:
                    hh=e.pivot_pos
                if highs and e.price < highs[-1].price:
                    prior=highs[-1]
                    # The newest descending pair defines the current decline leg.
                    if active: active['end']=end
                    active=dict(x1=prior.pivot_pos,y1=prior.price,x2=e.pivot_pos,y2=e.price,
                                start=end,end=None,t1=prior.pivot_time,t2=e.pivot_time)
                    lines.append(active)
                else:
                    if active: active['end']=end
                    active=None
                highs.append(e)
            else:
                if highs and highs[-1].pivot_pos < e.pivot_pos:
                    down_leg=(highs[-1].price,e.price)
                if hh is not None and broken and e.pivot_pos > hh:
                    bullish=e.price > broken['low']
                    broken=None; hh=None
                lows.append(e); latest_low=e; secondary=False; rally=False; rally_pos=None
        if lows and r.close < lows[-1].price:
            bullish=False; broken=None; hh=None
        line_value=None
        if active:
            slope=(active['y2']-active['y1'])/(active['t2']-active['t1']).total_seconds()
            line_value=active['y2']+slope*(r.Index-active['t2']).total_seconds()
            prior_value=active['y2']+slope*(b.index[max(0,i-1)]-active['t2']).total_seconds()
            if broken is None and lows and prev_close is not None and prev_close <= prior_value and r.close > line_value:
                broken=dict(break_pos=i,high=highs[-1].price,low=lows[-1].price)
                hh=None
        if latest_low and i > latest_low.confirm_pos:
            if not rally and r.close > latest_low.price*1.02:
                rally=True; rally_pos=i
            if rally and i > rally_pos and r.low <= latest_low.price*1.02 and r.low >= latest_low.price and r.close > latest_low.price:
                secondary=True
        if i>=6 and r.close/b.close.iloc[i-6]-1 < -.08:
            last_drop=i
        prices=[]
        while ep<len(endpoints) and endpoints[ep][0]<=end:
            prices.append(endpoints[ep][1]);ep+=1
        before={z.identity:(z.touches,z.testing,z.lo,z.hi,z.role) for z in tracker.zones}
        tracker.step(r.high,r.low,r.close,a.iloc[i],prices)
        for z in tracker.zones:
            old=before.get(z.identity,(0,0,z.lo,z.hi,z.role))
            if z.touches>old[0] and z.identity in pending:
                start,lo,hi,role=pending[z.identity]
                visit=h.loc[(h.index>=start)&(h.index<end)]
                contact=visit.loc[(visit.low<=hi)&(visit.high>=lo)]
                if len(contact) and role==1:
                    t=contact.low.idxmin()
                    held.setdefault(z.identity,[]).append(dict(confirmed=end,touch_time=t,volume=float(h.loc[t,'volume'])))
            if z.testing and not old[1]:
                pending[z.identity]=(r.Index,z.lo,z.hi,z.role)
            if not z.testing: pending.pop(z.identity,None)
        zones=[]
        for z in tracker.valid():
            lo,hi=z.price*.997,z.price*1.003
            # Role on the requested +/-0.3% envelope, retained while inside it.
            old_role=next((x['role'] for x in snapshots[-1]['zones'] if x['id']==z.identity),z.role) if snapshots else z.role
            role=1 if r.close>hi else -1 if r.close<lo else old_role
            if role==-1 and old_role==1:
                if broken_supports and z.price >= broken_supports[-1][2]:
                    broken_supports=[]
                broken_supports.append((z.identity,i,z.price))
            if role==1:
                if old_role==-1:
                    broken_supports=[]
                if old_role==-1:
                    recent_breaks.append(dict(id=z.identity,pos=i,time=end,volume=float(r.volume),median=float(median.iloc[i]),price=hi))
            fib_bonus=False
            if up_leg:
                low,high=up_leg
                fib_bonus=lo<=high-.618*(high-low) and hi>=high-.666*(high-low)
            zones.append(dict(id=z.identity,lo=lo,hi=hi,price=z.price,role=role,score=z.touches,
                              fib_bonus=fib_bonus,visits=list(held.get(z.identity,[])),
                              climax=bool(r.low<=hi and r.high>=lo and r.volume>2*median.iloc[i])))
        vegas={}
        for name,ns in [('fast',(144,169)),('slow',(576,676))]:
            lo,hi=sorted(float(bands[n].iloc[i]) for n in ns)
            touch=bool(r.low<=hi and r.high>=lo and r.close>hi)
            if touch: touch_events.append((i,name))
            vegas[name]=dict(lo=lo,hi=hi,close_below=bool(r.close<lo),
                             touches=sum(j>i-120 and k==name for j,k in touch_events))
        snapshots.append(dict(time=end,pos=i,zones=zones,bullish=bullish,one_way=len(set(x[0] for x in broken_supports))>=3,
                              vegas=vegas,vegas_confirmed=vegas['slow']['touches']>=2,
                              breakouts=[x for x in recent_breaks if x['pos']>=i-29],
                              drop_wait=i-last_drop<=3,secondary_test=secondary,down_leg=down_leg,up_leg=up_leg,
                              trendline=dict(active) if active else None,line_value=line_value))
        prev_close=r.close
    return h,b,snapshots,lines


def generate_candidates(hourly, contexts, start, end, components=Components()):
    """Decisions use closed 1h bars. Planned RR is a feature; actual RR gates fills."""
    c=components; pending={}; band_pending={}; out=[]; rejects={}; j=0; ctx=None
    def reject(reason): rejects[reason]=rejects.get(reason,0)+1
    for idx,r in enumerate(hourly.itertuples()):
        decision=r.Index+pd.Timedelta(hours=1)
        while j<len(contexts) and contexts[j]['time']<=decision:
            ctx=contexts[j];j+=1
        if ctx is None:continue
        # Replay entry pattern state before the window too; only fills in window.
        if decision>=end:break
        choices=[]
        if c.entry_a and c.levels:
            for z in ctx['zones']:
                key=z['id'];p=pending.get(key)
                if p and idx-p['idx']>6:pending.pop(key);p=None
                if not p and z['role']==1 and r.low<z['lo']:
                    p=dict(idx=idx,low=float(r.low),zone=dict(z),volume=float(r.volume),time=r.Index)
                    pending[key]=p
                if p:
                    p['low']=min(p['low'],float(r.low))
                    if r.close>p['zone']['hi']:
                        zone=p['zone'];visits=[v for v in zone['visits'] if v['confirmed']<=p['time']]
                        ratio=p['volume']/np.mean([v['volume'] for v in visits]) if visits else None
                        choices.append(dict(type='A',low=p['low'],zone=zone,break_time=p['time'],
                                            volume_ratio=ratio,low_volume_break=ratio is not None and ratio<.7))
                        pending.pop(key)
        if c.entry_b and c.vegas:
            for name,band in ctx['vegas'].items():
                if band['close_below']:band_pending.pop(name,None);continue
                if r.low<=band['hi'] and r.high>=band['lo']:
                    p=band_pending.setdefault(name,dict(low=float(r.low),time=r.Index,break_pos=ctx['pos']))
                    p['low']=min(p['low'],float(r.low))
                p=band_pending.get(name)
                if p and r.close>band['hi']:
                    eligible=[x for x in ctx['breakouts'] if x['pos']<=p['break_pos']]
                    if eligible and ctx['vegas_confirmed']:
                        choices.append(dict(type='B',low=p['low'],band=name,zone=dict(band),break_time=p['time'],breakout=eligible[-1]))
                    band_pending.pop(name,None)
        if decision<start:continue
        for event in choices:
            z=event['zone'];entry=float(r.close)
            # These filters are independent, named components for ablation.
            if c.trend and (not ctx['bullish'] or ctx['one_way']):reject('trend');continue
            distance=max(z['lo']-entry,entry-z['hi'],0)/entry
            if c.proximity and distance>.015:reject('proximity');continue
            if c.volume and event['type']=='B':
                x=event['breakout']
                if not x['volume']>x['median']:reject('volume');continue
            if c.skips:
                chase=c.vegas and any(0<(v['lo']-entry)/entry<=.005 for v in ctx['vegas'].values() if entry<v['lo'])
                if ctx['drop_wait'] or not ctx['secondary_test'] or chase:reject('skips');continue
            if not c.stop or not c.targets:reject('exit_disabled');continue
            stop=event['low']*.999
            targets=target_prices(entry,ctx)
            if stop>=entry or targets is None:reject('invalid_exit');continue
            rr=(targets[0]-entry)/(entry-stop)
            out.append(dict(event,signal_time=r.Index,decision_time=decision,entry_time=decision,ref_price=entry,
                            stop=stop,targets=targets,planned_rr=rr,context=ctx,components=asdict(c)))
            break  # A has deterministic precedence over B, closest tracker identity first.
    return out,rejects
