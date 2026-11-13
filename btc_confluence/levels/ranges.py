"""Closed-source-bar consolidation boundaries and close-confirmed polarity flips."""
import numpy as np
from btc_confluence.core import LevelBand


class RangeTracker:
    """Monotonic source positions; use the latest qualifying closed window.

    The latest min_bars window suffices to test existence of a window of at
    least min_bars ending now: extending a window cannot reduce its width.
    Check breakouts against previously known bounds before updating the window.
    Keep flipped boundaries independently until their original detection expires;
    require min_bars fresh bars after breakout before detecting a new range.
    """
    def __init__(self, bars_tf, atr_tf, cfg_ranges, tf):
        self.cfg, self.tf = dict(cfg_ranges), tf
        self.n = int(self.cfg.get('min_bars', 12))
        self.age = int(self.cfg.get('max_age_bars', 500))
        self.width = float(self.cfg.get('max_width_atr', 4.))
        self.breakout = float(self.cfg.get('breakout_close_atr', .5))
        if self.n < 1 or self.age < 1 or self.width <= 0 or self.breakout < 0:
            raise ValueError('invalid range configuration')
        if not bars_tf.index.equals(atr_tf.index):
            raise ValueError('range ATR index must match bars')
        self.high = bars_tf.high.rolling(self.n).max().to_numpy(float)
        self.low = bars_tf.low.rolling(self.n).min().to_numpy(float)
        self.close = bars_tf.close.to_numpy(float)
        self.atr = atr_tf.to_numpy(float)
        self.t, self.current, self.fresh = -1, None, 0
        self.flips = {}

    def bands(self, t_pos):
        if t_pos < self.t:
            raise ValueError('positions must be monotonic')
        if not 0 <= t_pos < len(self.close):
            raise IndexError(t_pos)
        for i in range(self.t+1, t_pos+1):
            a = self.atr[i]
            self.flips = {k: r for k, r in self.flips.items() if i-r['born'] <= self.age}
            if self.current is not None and i-self.current['born'] > self.age:
                self.current = None
            if self.current is not None and np.isfinite(a) and a > 0:
                r = self.current
                if r['broken'] is None:
                    if self.close[i] > r['top'] and self.close[i]-r['top'] >= self.breakout*a:
                        r['broken'], self.fresh = 'top', i+1
                    elif self.close[i] < r['bottom'] and r['bottom']-self.close[i] >= self.breakout*a:
                        r['broken'], self.fresh = 'bottom', i+1
                if r['broken'] is not None:
                    edge = r['broken']
                    self.flips[(edge, r[edge])] = dict(r)
            if i-self.fresh+1 >= self.n:
                if np.isfinite(a) and a > 0 and self.high[i]-self.low[i] < self.width*a:
                    self.current = dict(top=self.high[i], bottom=self.low[i], born=i, broken=None)
        self.t = t_pos
        out = []
        boundaries = {}
        if self.current is not None:
            for edge in ('top', 'bottom'):
                boundaries[(edge, self.current[edge])] = self.current
        for key, r in self.flips.items():
            boundaries[key] = r
        for (edge, _), r in boundaries.items():
            flipped = r['broken'] == edge
            side = ('support' if edge == 'top' else 'resistance') if flipped else ('resistance' if edge == 'top' else 'support')
            p = float(r[edge])
            out.append(LevelBand(p, p, p, 'range', f'{self.tf}:RANGE:{edge}'+(':flipped' if flipped else ''), side=side, tf=self.tf))
        return out
