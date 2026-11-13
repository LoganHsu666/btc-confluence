"""Causal price-area history. Full windows must mature before inclusion."""
import numpy as np


def touch_outcome(zone, rows, u, side, atr, reaction_atr, break_atr, max_bars):
    """Future bars only; ambiguous same-bar events conservatively break first."""
    if not np.isfinite(atr) or atr <= 0:
        return 'none', 0., u
    close = rows[u]['close']
    strength, result, resolved = 0., 'none', min(len(rows)-1, u+max_bars)
    for j in range(u+1, min(len(rows), u+max_bars+1)):
        r = rows[j]
        broken = r['close'] <= zone.lo-break_atr*atr if side == 1 else r['close'] >= zone.hi+break_atr*atr
        if broken:
            if result == 'none':
                result, resolved = 'break', j
            break
        excursion = (r['high']-close)/atr if side == 1 else (close-r['low'])/atr
        strength = max(strength, excursion)
        if result == 'none' and strength >= reaction_atr:
            result, resolved = 'hold', j
    return result, strength, resolved


class ZoneHistoryTracker:
    """Append-only history; queries scan only bounded lookback and reaction windows."""
    def __init__(self, cfg_lq):
        self.cfg = cfg_lq
        self.rows, self.atrs, self.medians = [], [], []

    def update(self, bar, atr=None):
        row = dict(bar)
        self.rows.append(row)
        self.atrs.append(float(row.get('atr', np.nan) if atr is None else atr))
        volumes = [r.get('volume', 0.) for r in self.rows[max(0, len(self.rows)-97):-1]]
        self.medians.append(float(np.median(volumes)) if volumes else np.nan)
        return self

    def quality(self, zone, t_pos=None, side=None):
        t = len(self.rows)-1 if t_pos is None else t_pos
        if t >= len(self.rows) or t < 0:
            raise IndexError(t)
        c = self.cfg
        side = side or (1 if zone.center <= self.rows[t]['close'] else -1)
        horizon = c.get('reaction_max_bars', 48)
        start = max(0, t-c.get('touch_lookback_bars', 960))
        holds, spikes, touches = [], [], 0
        active = bool(start > 0 and self.rows[start-1]['low'] <= zone.hi and self.rows[start-1]['high'] >= zone.lo)
        for u in range(start, t-horizon+1):
            r = self.rows[u]
            entered = r['low'] <= zone.hi and r['high'] >= zone.lo
            new = entered and not active
            active = entered
            if not new or not np.isfinite(self.atrs[u]) or self.atrs[u] <= 0:
                continue
            touches += 1
            median = self.medians[u]
            spikes.append(bool(np.isfinite(median) and median > 0 and r.get('volume', 0) >= c.get('volume_spike_mult', 2)*median))
            outcome, strength, resolved = touch_outcome(zone, self.rows, u, side, self.atrs[u], c.get('reaction_atr', 1), c.get('break_atr', 1), horizon)
            if outcome == 'hold':
                holds.append((strength, resolved))
        components = dict(tf=min(1., max((c.get('tf_weights', {}).get(label.split(':')[0], 0.) for label in zone.labels), default=0.)),
                          prior_reactions=min(1., len(holds)/3),
                          reaction_strength=min(1., np.mean([x[0] for x in holds])/3) if holds else 0.,
                          volume=float(np.mean(spikes)) if touches else 0.,
                          recency=0.5**((t-max(x[1] for x in holds))/c.get('recency_half_life_bars', 480)) if holds else 0.,
                          layers=min(1., len(set(zone.layers))/5))
        components['flip'] = float(c.get('flip_quality_bonus', 0.)) if any(label.endswith(':flipped') for label in zone.labels) else 0.
        weights = c.get('component_weights', {})
        return {'score': float(np.clip(100*(sum(weights.get(k, 0)*v for k, v in components.items() if k != 'flip') + components['flip']), 0, 100)),
                'components': {k: float(v) for k, v in components.items()}}


def zone_quality(zone, history, t_pos, cfg_lq):
    """history is an OHLCV DataFrame with an `atr` column, or a tracker."""
    if isinstance(history, ZoneHistoryTracker):
        return history.quality(zone, t_pos)
    tracker = ZoneHistoryTracker(cfg_lq)
    for row in history.iloc[:t_pos+1].to_dict('records'):
        tracker.update(row)
    return tracker.quality(zone)
