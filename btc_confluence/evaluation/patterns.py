"""Offline next-open pattern outcomes and reproducible control populations."""
import math
import numpy as np
import pandas as pd
from btc_confluence.indicators import atr


def pattern_event_study(bars, features_or_events, cfg):
    """Accept MTF Features or pattern_events output; return strict JSON data.

    Event DataFrames can carry attrs['atr'] and attrs['zone_touch_positions'];
    alternatively pass attrs['features'] for an exact zone-touch population.
    Missing zone metadata produces an empty zone baseline, never a price proxy.
    """
    from btc_confluence.strategies import MTFConfluenceStrategy
    options = cfg.get('event_study', {})
    horizons = options.get('horizons_bars', [4, 16, 48])
    maximum = options.get('max_bars', 96)
    mult = options.get('r_mult', 1.)
    samples = options.get('random_baseline_samples', 5000)
    if maximum <= 0 or mult <= 0 or samples < 0 or any(h <= 0 for h in horizons):
        raise ValueError('invalid event_study parameters')
    if isinstance(features_or_events, pd.DataFrame):
        events = features_or_events
        features = events.attrs.get('features')
    else:
        features = features_or_events
        events = MTFConfluenceStrategy(cfg).pattern_events(bars, {}, features)
    av = np.asarray(events.attrs.get('atr', atr(bars.high, bars.low, bars.close, **cfg['indicators']['atr'])), dtype=float)
    if len(av) != len(bars):
        raise ValueError('ATR metadata must match bars')
    touch = events.attrs.get('zone_touch_positions')
    if features is not None:
        touch = [i for i, zs in enumerate(features.touches_long) if zs]
    valid = np.array([i for i in range(len(bars)-1) if np.isfinite(av[i]) and av[i] > 0 and np.isfinite(bars.open.iloc[i+1])], dtype=int)
    population = set(valid.tolist())
    rng = np.random.default_rng(options.get('seed', 42))

    def metrics(entries):
        wins, n, censored = 0, 0, 0
        returns = {str(h): [] for h in horizons}
        for i, side, unit in entries:
            if i not in population or not np.isfinite(unit) or unit <= 0:
                continue
            entry = float(bars.open.iloc[i+1])
            path = bars.iloc[i+1:i+1+maximum]
            hit = None
            for row in path.itertuples():
                loss = row.low <= entry-unit if side == 1 else row.high >= entry+unit
                win = row.high >= entry+unit if side == 1 else row.low <= entry-unit
                if loss or win:
                    hit = bool(win and not loss)
                    break
            # Unresolved events need a complete window to enter the probability denominator.
            if hit is not None or len(path) == maximum:
                n += 1
                wins += int(hit is True)
            else:
                censored += 1
            for h in horizons:
                if i+h < len(bars):
                    returns[str(h)].append(float(side*(bars.close.iloc[i+h]/entry-1)*100))
        p = wins/n if n else None
        # Wilson interval remains meaningful at probabilities zero and one.
        ci = None
        if n:
            denom = 1+1.96**2/n
            center = (p+1.96**2/(2*n))/denom
            half = 1.96*math.sqrt(p*(1-p)/n+1.96**2/(4*n*n))/denom
            ci = [max(0., center-half), min(1., center+half)]
        return dict(n=n, wins=wins, censored=censored, p_plus_1r_first=p, ci95=ci,
                    forward_returns_pct={h: dict(n=len(v), mean=float(np.mean(v)) if v else None,
                                                 median=float(np.median(v)) if v else None) for h, v in returns.items()})

    def baseline(positions):
        positions = np.array([i for i in positions if i in population], dtype=int)
        drawn = rng.choice(positions, size=samples, replace=True) if len(positions) and samples else []
        return metrics((int(i), 1, mult*av[i]) for i in drawn)

    random = baseline(valid)
    zone = baseline(touch or [])

    def compare(result, control):
        n, m = result['n'], control['n']
        if not n or not m:
            return dict(z_score=None, difference_ci95=None)
        p, q = result['p_plus_1r_first'], control['p_plus_1r_first']
        pooled = (result['wins']+control['wins'])/(n+m)
        se = math.sqrt(pooled*(1-pooled)*(1/n+1/m))
        error = 1.96*math.sqrt(p*(1-p)/n+q*(1-q)/m)
        return dict(z_score=(p-q)/se if se else None,
                    difference_ci95=[max(-1., p-q-error), min(1., p-q+error)])

    output = {}
    for kind in ('spring', 'retest', 'kdj_cross_in_zone'):
        group = events[events.type == kind]
        subsets = {}
        for label, subset in [('all', group), ('direction_ok_not_blocked', group[group.direction_ok & ~group.ltf_blocked])]:
            entries = []
            for row in subset.itertuples():
                i = bars.index.get_indexer([row.time])[0]
                unit = getattr(row, 'atr', av[i] if i >= 0 else float('nan'))
                entries.append((i, getattr(row, 'side', 1), mult*unit))
            result = metrics(entries)
            result['vs_random'] = compare(result, random)
            result['vs_zone_touch'] = compare(result, zone)
            subsets[label] = result
        output[kind] = subsets
    return dict(events=output, random_baseline=random, zone_touch_baseline=zone,
                assumptions=dict(entry='next_open', ties='loss', unresolved_full_window='loss',
                                 incomplete_unresolved='excluded', baseline_side='long', sampling='with_replacement',
                                 zone_population_available=touch is not None))
