"""Offline level validation with matched-time, seeded random price areas."""
from collections import Counter
from dataclasses import replace
import math
import numpy as np
import pandas as pd
from btc_confluence.confluence import ZoneHistoryTracker
from btc_confluence.confluence.quality import touch_outcome


def _rate(records):
    n = len(records)
    h = sum(r['outcome'] == 'hold' for r in records)
    if not n:
        return dict(touches=0, holds=0, hold_rate=None, ci95=[None, None])
    p, z = h/n, 1.959963984540054
    d = 1+z*z/n
    mid = (p+z*z/(2*n))/d
    half = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return dict(touches=n, holds=h, hold_rate=p, ci95=[mid-half, mid+half])


def _summary(records, quantiles, edges):
    result = dict(overall=_rate(records), quality_quantiles=[], component_bins={})
    for k in range(quantiles):
        lo, hi = edges[k:k+2]
        subset = [r for r in records if lo <= r['quality'] and (r['quality'] < hi or k == quantiles-1 and r['quality'] <= hi)]
        result['quality_quantiles'].append(dict(lo=float(lo), hi=float(hi), **_rate(subset)))
    for component in ('tf', 'prior_reactions', 'reaction_strength', 'volume', 'recency', 'layers'):
        result['component_bins'][component] = [dict(lo=k/5, hi=(k+1)/5, **_rate([r for r in records if min(4, int(r['quality_components'][component]*5)) == k])) for k in range(5)]
    result['touches_per_tf'] = dict(Counter(tf for r in records for tf in r['tfs']))
    result['touches_per_layer'] = dict(Counter(layer for r in records for layer in r['layers']))
    return result


def _differences(real, random):
    a, b = real['hold_rate'], random['hold_rate']
    return a-b if a is not None and b is not None else None


def level_validation_study(bars, features, cfg, start, end):
    """Touch times in [start,end); outcomes also censored at end.

    Random controls are matched-time placebo areas, not conditioned on a touch.
    Geometry/source provenance is retained; history components are rescored.
    """
    if not features.frame.index.equals(bars.index):
        raise ValueError('features index must match bars')
    c = cfg['level_validation']
    nquant = int(c.get('quantiles', 5))
    if nquant < 1:
        raise ValueError('quantiles must be positive')
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    rows = bars.loc[bars.index < end].to_dict('records')
    tracker = ZoneHistoryTracker(cfg['level_quality'])
    rng = np.random.default_rng(c.get('seed', 42))
    records, baseline, skipped = [], [], 0
    active = set()
    for i, row in enumerate(rows):
        a = float(features.frame.iloc[i]['atr'])
        tracker.update(row, a)
        current = set()
        for zone in features.zones[i]:
            if row['low'] > zone.hi or row['high'] < zone.lo:
                continue
            # Approach determines support/resistance; freeze direction for outcome.
            price = rows[i-1]['close'] if i else row['close']
            side = 1 if zone.center <= price else -1
            identity = zone.labels
            current.add(identity)
            if identity in active or bars.index[i] < start or not np.isfinite(a) or a <= 0:
                continue
            def record(z):
                layers = set(z.layers)
                liq_cfg = cfg.get('liquidation', {})
                if liq_cfg.get('enabled', False) and hasattr(features, 'liquidation'):
                    prox = liq_cfg.get('proximity_pct', 0.)
                    if any(b.side == ('long_liq' if side == 1 else 'short_liq') and
                           (z.lo*(1-prox) <= b.price <= z.hi if side == 1 else z.lo <= b.price <= z.hi*(1+prox))
                           for b in features.liquidation[i]):
                        layers.add('liquidation')
                z = replace(z, layers=tuple(sorted(layers)))
                q = tracker.quality(z, side=side)
                outcome, _, resolved = touch_outcome(z, rows, i, side, a, c.get('reaction_atr', 1), c.get('break_atr', 1), c.get('max_bars', 96))
                return dict(time=bars.index[i].isoformat(), pos=i, side='support' if side == 1 else 'resistance',
                            zone_lo=float(z.lo), zone_hi=float(z.hi), outcome=outcome,
                            censored=bool(outcome == 'none' and i+c.get('max_bars', 96) >= len(rows)),
                            quality=q['score'], quality_components=q['components'],
                            tfs=sorted({label.split(':')[0] for label in z.labels}), layers=list(z.layers))
            records.append(record(zone))
            # Sample uniformly over admissible center intervals; no rejection bias/cap.
            intervals = [(row['close']-3*a, row['close']+3*a)]
            half = (zone.hi-zone.lo)/2
            for real in features.zones[i]:
                left, right = real.lo-half, real.hi+half
                intervals = [(x, y) for lo, hi in intervals for x, y in ((lo, min(hi, left)), (max(lo, right), hi)) if y > x]
            lengths = np.array([hi-lo for lo, hi in intervals])
            for _ in range(c.get('random_levels_per_touch', 3)):
                if not len(lengths):
                    skipped += 1
                    continue
                offset = rng.uniform(0, lengths.sum())
                j = min(int(np.searchsorted(np.cumsum(lengths), offset, side='right')), len(intervals)-1)
                center = intervals[j][0]+offset-lengths[:j].sum()
                fake = replace(zone, lo=float(center-half), hi=float(center+half), center=float(center))
                baseline.append(record(fake))
        active = current
    output = dict(records=records, baseline_records=baseline, baseline_skipped=skipped,
                  assumptions=dict(ci='Wilson binomial 95%; correlated episodes are not independent',
                                   same_bar_tie='break', baseline='matched-time placebo, not touch-conditioned',
                                   none_in_denominator=True, outcome_censored_at_end=True))
    for name, side in (('overall', None), ('support', 'support'), ('resistance', 'resistance')):
        real = [r for r in records if side is None or r['side'] == side]
        random = [r for r in baseline if side is None or r['side'] == side]
        edges = np.quantile([r['quality'] for r in real], np.linspace(0, 1, nquant+1)) if real else np.linspace(0, 100, nquant+1)
        edges[0], edges[-1] = 0., 100.
        rs, bs = _summary(real, nquant, edges), _summary(random, nquant, edges)
        rs['overall']['difference_vs_baseline'] = _differences(rs['overall'], bs['overall'])
        for x, y in zip(rs['quality_quantiles'], bs['quality_quantiles']):
            x['difference_vs_baseline'] = _differences(x, y)
        for key in rs['component_bins']:
            for x, y in zip(rs['component_bins'][key], bs['component_bins'][key]):
                x['difference_vs_baseline'] = _differences(x, y)
        output[name] = dict(real=rs, baseline=bs)
    return output
