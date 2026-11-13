"""Incremental, confirmed-anchor trendlines in source-timeframe bar units."""
import numpy as np
import pandas as pd
from btc_confluence.core import LevelBand


class TrendlineTracker:
    """Monotonic queries; a breached candidate is never resurrected.

    ATR at each observed bar sets touch/breach tolerances. Formation checks the
    entire interval after the later pivot, including its confirmation delay.
    ``tf`` is optional for standalone callers; MTF supplies it explicitly.
    """
    def __init__(self, events, bars_tf, atr_tf, cfg_tl):
        self.cfg = dict(cfg_tl)
        if not self.cfg.get('tf'):
            tf = bars_tf.attrs.get('timeframe', '')
            if not tf and isinstance(bars_tf.index, pd.DatetimeIndex) and bars_tf.index.freq is not None:
                minutes = bars_tf.index.freq.nanos // pd.Timedelta(minutes=1).value
                if minutes > 0:
                    tf = (f'{minutes//1440}d' if minutes % 1440 == 0 else
                          f'{minutes//60}h' if minutes % 60 == 0 else f'{minutes}m')
            self.cfg['tf'] = tf
        c = self.cfg
        if (c['max_anchor_gap_bars'] <= 0 or c['keep_per_tf'] < 0 or
                not 0 <= c['slope_min_atr_per_bar'] <= c['slope_max_atr_per_bar'] or
                any(c[k] < 0 for k in ('touch_tol_atr', 'invalidate_close_atr', 'band_half_width_atr'))):
            raise ValueError('invalid trendline configuration')
        if c.get('min_anchors', 2) != 2:
            raise ValueError('trendlines require exactly two consecutive anchors')
        self.events = list(events.sort_values(['confirm_pos', 'pivot_pos', 'kind']).itertuples(index=False))
        self.av = np.asarray(atr_tf, dtype=float)
        self.low, self.high, self.close = (bars_tf[k].to_numpy(float) for k in ('low', 'high', 'close'))
        if len(self.av) != len(bars_tf):
            raise ValueError('ATR must match bars')
        self.cursor, self.t = 0, -1
        self.previous, self.lines = {}, {1: [], -1: []}

    def _observe(self, line, side, start, end):
        a, p, slope, touches = line
        if start == end:
            price = p+slope*(start-a)
            av = self.av[start]
            if side*(self.close[start]-price) < -self.cfg['invalidate_close_atr']*av:
                return None
            extreme = self.low[start] if side == 1 else self.high[start]
            return (a, p, slope, touches+int(abs(extreme-price) <= self.cfg['touch_tol_atr']*av))
        ids = np.arange(start, end+1)
        projected = p+slope*(ids-a)
        av = self.av[start:end+1]
        if np.any(side*(self.close[start:end+1]-projected) < -self.cfg['invalidate_close_atr']*av):
            return None
        extreme = self.low[start:end+1] if side == 1 else self.high[start:end+1]
        return (a, p, slope, touches+int(np.count_nonzero(np.abs(extreme-projected) <= self.cfg['touch_tol_atr']*av)))

    def bands(self, t_pos):
        if t_pos < self.t:
            raise ValueError('positions must be monotonic')
        if not 0 <= t_pos < len(self.close):
            raise IndexError(t_pos)
        if not self.cfg.get('enabled', True):
            self.t = t_pos
            return []
        for t in range(self.t+1, t_pos+1):
            for side in (1, -1):
                self.lines[side] = [observed for line in self.lines[side]
                                    if (observed := self._observe(line, side, t, t)) is not None]
            while self.cursor < len(self.events) and self.events[self.cursor].confirm_pos <= t:
                e = self.events[self.cursor]
                self.cursor += 1
                old = self.previous.get(e.kind)
                self.previous[e.kind] = e
                if old is None:
                    continue
                side = 1 if e.kind == 'low' else -1
                gap = e.pivot_pos-old.pivot_pos
                av = self.av[e.pivot_pos]
                if not 0 < gap <= self.cfg['max_anchor_gap_bars'] or not np.isfinite(av) or av <= 0:
                    continue
                slope = (e.price-old.price)/gap
                normalized = side*slope/av
                if normalized <= 0 or not self.cfg['slope_min_atr_per_bar'] <= normalized <= self.cfg['slope_max_atr_per_bar']:
                    continue
                line = self._observe((e.pivot_pos, e.price, slope, 0), side, e.pivot_pos+1, t)
                if line is not None:
                    self.lines[side].append(line)
        self.t = t_pos
        out = []
        av = self.av[t_pos]
        if not np.isfinite(av) or av <= 0:
            return out
        half = self.cfg['band_half_width_atr']*av
        tf = self.cfg.get('tf', '')
        for side in (1, -1):
            # Retain unselected candidates: an older still-valid line may become
            # selected when a newer one breaches. Breached lines are deleted.
            selected = sorted(self.lines[side], key=lambda x: (-x[0], -x[3], x[1], x[2]))[:self.cfg['keep_per_tf']]
            for a, p, slope, touches in selected:
                price = p+slope*(t_pos-a)
                if price-half <= 0:
                    continue
                label = ('%s:' % tf if tf else '')+'TL:'+('up' if side == 1 else 'down')
                out.append(LevelBand(float(price), float(price-half), float(price+half),
                                     'trendline', label, float(2+touches), tf=tf))
        return out
