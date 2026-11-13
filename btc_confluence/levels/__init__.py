"""Point-in-time price bands; only core is imported internally."""
from collections import deque
import math
import heapq
import numpy as np
import pandas as pd
from btc_confluence.core import LevelBand

__all__ = ['swing_pivot_bands', 'SwingPivotBands', 'floor_pivots', 'floor_pivot_bands',
           'vegas_bands', 'fib_bands', 'FibonacciBands', 'volume_profile_bands',
           'RollingVolumeProfile', 'LiquidationEstimator']

def _swing_bands(events, t, cfg):
    groups = []
    for e in sorted(events, key=lambda e: e.price):
        if not groups or e.price > math.nextafter(groups[-1][-1].price*(1+cfg['cluster_pct']), math.inf):
            groups.append([])
        groups[-1].append(e)
    out = []
    for g in groups:
        latest = max(e.confirm_pos for e in g)
        w = np.array([2**(-(latest-e.confirm_pos)/cfg['time_decay_half_life_bars']) for e in g])
        decay = 2**(-(t-latest)/cfg['time_decay_half_life_bars'])
        kinds = {e.kind for e in g}
        label = 'A:mixed' if len(kinds)>1 else 'A:swing_'+g[0].kind
        out.append(LevelBand(float(np.clip(np.average([e.price for e in g], weights=w), g[0].price, g[-1].price)), g[0].price,
                             g[-1].price, 'swing_pivot', label, float(w.sum()*decay)))
    return out

class SwingPivotBands:
    """Monotonic positions only; O(events + bars * keep_last_m log keep_last_m)."""
    def __init__(self, events, cfg):
        self.events = list(events.sort_values(['confirm_pos', 'pivot_pos']).itertuples(index=False))
        if cfg['keep_last_m'] <= 0 or cfg['time_decay_half_life_bars'] <= 0 or cfg['cluster_pct'] < 0:
            raise ValueError('invalid swing configuration')
        self.cfg, self.cursor, self.t = dict(cfg), 0, -1
        self.recent = deque(maxlen=cfg['keep_last_m'])

    def bands(self, t_pos):
        if t_pos < self.t:
            raise ValueError('positions must be monotonic')
        self.t = t_pos
        while self.cursor < len(self.events) and self.events[self.cursor].confirm_pos <= t_pos:
            self.recent.append(self.events[self.cursor])
            self.cursor += 1
        return _swing_bands(self.recent, t_pos, self.cfg)

    def iter_bands(self, positions):
        for t in positions:
            yield self.bands(t)

def swing_pivot_bands(events, t_pos, cfg):
    return SwingPivotBands(events, cfg).bands(t_pos)

def floor_pivots(bars):
    daily = bars.tz_convert('UTC').resample('1D').agg({'high':'max', 'low':'min', 'close':'last'})
    h, l, c = daily.high, daily.low, daily.close
    p = (h+l+c)/3
    frame = pd.DataFrame({'P':p, 'R1':2*p-l, 'S1':2*p-h, 'R2':p+h-l, 'S2':p-h+l,
                          'R3':h+2*(p-l), 'S3':l-2*(h-p)})
    frame.index += pd.Timedelta(days=1)
    # Exact previous calendar day, never forward fill across missing days.
    out = frame.reindex(bars.index.tz_convert('UTC').normalize())
    out.index = bars.index
    return out

def floor_pivot_bands(row):
    return [LevelBand(float(row[k]), float(row[k]), float(row[k]), 'floor_pivot', 'B:'+k)
            for k in ('P','S1','S2','S3','R1','R2','R3') if k in row and pd.notna(row[k])]

def vegas_bands(row, zone_bands=('ema_fast', 'ema_slow')):
    """Selected EMA lines as point bands; the tunnel is never a zone band."""
    out = []
    for k in dict.fromkeys(zone_bands):
        if k not in ('ema_fast', 'ema_slow', 'ema_filter'):
            raise ValueError('Vegas zone bands must name EMA lines')
        if pd.notna(row[k]):
            p = float(row[k])
            out.append(LevelBand(p, p, p, 'vegas', 'vegas:' + k))
    return out

class FibonacciBands:
    def __init__(self, events, levels):
        self.events = list(events.sort_values(['confirm_pos','pivot_pos']).itertuples(index=False))
        self.levels, self.cursor, self.t, self.previous, self.pair = tuple(levels), 0, -1, None, None

    def bands(self, t_pos):
        if t_pos < self.t:
            raise ValueError('positions must be monotonic')
        self.t = t_pos
        while self.cursor < len(self.events) and self.events[self.cursor].confirm_pos <= t_pos:
            e = self.events[self.cursor]
            if self.previous is not None and e.kind != self.previous.kind:
                self.pair = (self.previous, e)
            self.previous = e
            self.cursor += 1
        if self.pair is None:
            return []
        a,b = self.pair
        hi,lo = max(a.price,b.price),min(a.price,b.price)
        out=[]
        for r in self.levels:
            p = hi-r*(hi-lo) if a.kind=='low' else lo+r*(hi-lo)
            out.append(LevelBand(p,p,p,'fibonacci',f'fib:{r:g}'))
        return out

def fib_bands(events, t_pos, levels):
    return FibonacciBands(events, levels).bands(t_pos)

class RollingVolumeProfile:
    """Global log bins; uniform volume per unit PRICE, fractional edge overlaps."""
    def __init__(self, lookback=200, bin_pct=0.001, top_pct=0.30):
        if lookback <= 0 or bin_pct <= 0 or not 0 < top_pct <= 1:
            raise ValueError('invalid profile parameters')
        self.lookback, self.width, self.top_pct = lookback, math.log1p(bin_pct), top_pct
        self.queue, self.hist = deque(), {}

    def update(self, bar):
        lo, hi, volume = float(bar['low']), float(bar['high']), float(bar['volume'])
        if not 0 < lo <= hi or volume < 0 or not all(map(math.isfinite,(lo,hi,volume))):
            raise ValueError('invalid price or volume')
        first,last = math.floor(math.log(lo)/self.width),math.floor(math.log(hi)/self.width)
        ids = np.arange(first,last+1)
        if hi == lo:
            vals = np.array([volume])
        else:
            edges = np.exp(np.arange(first,last+2)*self.width)
            vals = volume*np.maximum(0,np.minimum(edges[1:],hi)-np.maximum(edges[:-1],lo))/(hi-lo)
        contribution = [(int(k),float(v)) for k,v in zip(ids,vals) if v>0]
        self.queue.append(contribution)
        for k,v in contribution:
            self.hist[k] = self.hist.get(k,0.)+v
        if len(self.queue)>self.lookback:
            for k,v in self.queue.popleft():
                self.hist[k] -= v
                if self.hist[k] <= max(1e-12, abs(v)*1e-12):
                    del self.hist[k]
        return self

    def bands(self):
        if not self.hist:
            return []
        ranked = sorted(self.hist, key=lambda k:(-self.hist[k],k))
        def band(a,b,label):
            lo,hi = math.exp(a*self.width),math.exp((b+1)*self.width)
            return LevelBand(math.sqrt(lo*hi),lo,hi,'volume_profile',label)
        out = [band(ranked[0],ranked[0],'vp:poc')]
        chosen, cumulative, target = [],0.,sum(self.hist.values())*self.top_pct
        for k in ranked:
            chosen.append(k)
            cumulative += self.hist[k]
            if cumulative >= target:
                break
        chosen.sort()
        start=prev=chosen[0]
        for k in chosen[1:]:
            if k != prev+1:
                out.append(band(start,prev,'vp:dense'))
                start=k
            prev=k
        out.append(band(start,prev,'vp:dense'))
        return out

def volume_profile_bands(bars, t_pos, lookback=200, bin_pct=0.001, top_pct=0.30):
    if not 0 <= t_pos < len(bars):
        raise IndexError(t_pos)
    profile = RollingVolumeProfile(lookback,bin_pct,top_pct)
    for bar in bars.iloc[max(0,t_pos-lookback+1):t_pos+1].to_dict('records'):
        profile.update(bar)
    return profile.bands()

class LiquidationEstimator:
    """OI approximation, aggregated by bin/side, lazy multiplicative decay."""
    def __init__(self, cfg, oi=None, bar_ms=300_000):
        self.cfg, self.bar_ms = dict(cfg), bar_ms
        if (bar_ms <= 0 or cfg['bin_pct'] <= 0 or cfg['half_life_bars'] <= 0
                or cfg['availability_lag_bars'] < 0 or not 0 <= cfg['long_share'] <= 1
                or not 0 <= cfg['cluster_quantile'] <= 1):
            raise ValueError('invalid liquidation configuration')
        self.width = math.log1p(cfg['bin_pct'])
        self.scale, self.previous_oi, self.last_time = 1., None, None
        self.book = {}  # (side, bin) -> undecayed quantity
        self.heaps = {'long_liq': [], 'short_liq': []}
        self.oi = [] if oi is None else list(oi.sort_index()['sum_open_interest'].items())
        self.cursor = 0
        tiers = np.asarray(cfg['leverage_tiers'], dtype=float)
        weights = np.asarray(cfg['leverage_weights'],dtype=float)
        if len(tiers)!=len(weights) or np.any(tiers<=0) or np.any(weights<0) or weights.sum()<=0:
            raise ValueError('invalid leverage tiers/weights')
        self.tiers,self.weights = tiers,weights/weights.sum()

    def step(self, bar, timestamp=None, oi_value=None):
        """bar OHLC, timestamp=OPEN; oi_value is an already-available snapshot override."""
        timestamp = pd.Timestamp(timestamp if timestamp is not None else bar.name)
        if self.last_time is not None and timestamp <= self.last_time:
            raise ValueError('step timestamps must increase')
        self.last_time = timestamp
        self.scale *= 2**(-1/self.cfg['half_life_bars'])
        if self.scale < 1e-100:
            self.book = {k:v*self.scale for k,v in self.book.items()}
            self.heaps = {side:[(p,k,q*self.scale) for p,k,q in heap] for side,heap in self.heaps.items()}
            self.scale=1.
        # Exact liquidation prices; each cohort removal costs O(log N).
        for side in self.heaps:
            heap = self.heaps[side]
            while heap and ((side=='long_liq' and bar['low'] <= -heap[0][0]) or
                            (side=='short_liq' and bar['high'] >= heap[0][0])):
                _, k, q = heapq.heappop(heap)
                key = (side,k)
                remaining = self.book.get(key,0.)-q
                if remaining <= max(1e-12,abs(q)*1e-12):
                    self.book.pop(key,None)
                else:
                    self.book[key]=remaining
        cutoff = timestamp + pd.Timedelta(milliseconds=self.bar_ms*(1-self.cfg['availability_lag_bars']))
        while self.cursor<len(self.oi) and self.oi[self.cursor][0]<=cutoff:
            oi_value=self.oi[self.cursor][1]
            self.cursor+=1
        if oi_value is not None and pd.notna(oi_value):
            value=float(oi_value)
            if value<0:
                raise ValueError('OI must be nonnegative')
            delta=0. if self.previous_oi is None else value-self.previous_oi
            self.previous_oi=value
            if delta<0:
                total=sum(self.book.values())*self.scale
                factor=max(0.,1+delta/total) if total else 0.
                if factor == 0:
                    self.book.clear()
                    self.heaps = {'long_liq': [], 'short_liq': []}
                else:
                    self.scale *= factor
            elif delta>0:
                for side,share,sign in [('long_liq',self.cfg['long_share'],-1),('short_liq',1-self.cfg['long_share'],1)]:
                    prices=float(bar['close'])*(1+sign*(1/self.tiers-self.cfg['maintenance_margin']))
                    for p,w in zip(prices,self.weights):
                        if p<=0 or (side=='long_liq' and p>=bar['close']) or (side=='short_liq' and p<=bar['close']):
                            continue
                        k=math.floor(math.log(p)/self.width)
                        key=(side,k)
                        qty=float(delta*share*w/self.scale)
                        if qty>0:
                            self.book[key]=self.book.get(key,0.)+qty
                            heapq.heappush(self.heaps[side],(-float(p) if side=='long_liq' else float(p),k,qty))
        return self.bands(float(bar['close']))

    def bands(self, price):
        active=[(side,k,v*self.scale) for (side,k),v in self.book.items() if v>0]
        if not active:
            return []
        threshold=float(np.quantile([v for _,_,v in active],self.cfg['cluster_quantile']))
        out=[]
        for side,k,v in sorted(active):
            lo,hi=math.exp(k*self.width),math.exp((k+1)*self.width)
            p=math.sqrt(lo*hi)
            if v>=threshold and ((side=='long_liq' and hi<price) or (side=='short_liq' and lo>price)):
                out.append(LevelBand(p,lo,hi,'liquidation','liq:'+side,v,side))
        return out

from .trendline import TrendlineTracker
__all__ += ['TrendlineTracker']

from .ranges import RangeTracker
__all__ += ['RangeTracker']


def segment_overlay(bars_1d_or_4h, cfg, methods=('zigzag', 'chan_bi', 'dow', 'fractal')):
    """Export confirmed pivots on one supplied, already-closed source TF.

    TF comes from bars.attrs['tf'/'timeframe'], or regular timestamp spacing.
    Event timestamps retain the common bar-label (open-time) convention:
    confirm_time labels the bar whose close makes the endpoint available.
    """
    from copy import deepcopy
    from btc_confluence.indicators import pivot_events
    bars = bars_1d_or_4h
    tf = bars.attrs.get('tf', bars.attrs.get('timeframe'))
    if tf is None and len(bars) >= 2:
        spacing = bars.index.to_series().diff().dropna().min()
        tf = {pd.Timedelta(days=1): '1d', pd.Timedelta(hours=4): '4h'}.get(spacing)
    if tf not in ('1d', '4h'):
        raise ValueError("overlay requires 1d/4h bars; set bars.attrs['tf'] for short data")
    out = {}
    for method in methods:
        effective = deepcopy(cfg)
        effective.setdefault('pivots', {})['method'] = method
        events = pivot_events(bars, tf, effective)
        out[method] = [dict(time=e.pivot_time.isoformat(), price=float(e.price),
                            kind=e.kind, confirm_time=e.confirm_time.isoformat())
                       for e in events.itertuples(index=False)]
    return out


__all__ += ['segment_overlay']
