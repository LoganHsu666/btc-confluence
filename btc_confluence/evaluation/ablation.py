"""Research-only source/trigger/filter combinations with one feature precompute."""
from copy import deepcopy
from dataclasses import replace
from itertools import combinations
from statistics import NormalDist
import math
import numpy as np
import pandas as pd
from btc_confluence.confluence import build_zones
from btc_confluence.core import Zone
from btc_confluence.strategies import Features
from btc_confluence.strategies.patterns import pattern_occurrences, kdj_cross


class _MappedSequence:
    """Sequential view; cache only the currently queried research geometry."""
    def __init__(self, size, get):
        self.size, self.get = size, get

    def __len__(self):
        return self.size

    def __getitem__(self, i):
        if not 0 <= i < self.size:
            raise IndexError(i)
        return self.get(i)


def ablation_study(bars, aux, cfg, start, end, strategy_cls):
    """Event study, [start, end); warmup precedes start, outcomes stop at end.

    Unresolved complete windows count as losses; incomplete unresolved events
    are censored. ATR is observed on the trigger close, before next-open entry.
    All cheap research triggers are unique bars, without episode suppression.
    Full/LOO triggers use production signal generation and episode rules.
    """
    ac, ec = cfg['ablation'], cfg['event_study']
    cap = int(ac['max_combos'])
    maximum, mult = int(ec['max_bars']), float(ec['r_mult'])
    horizons = list(ec['horizons_bars'])
    samples = int(ec['random_baseline_samples'])
    if cap < 0 or maximum <= 0 or mult <= 0 or samples < 0 or any(h <= 0 for h in horizons):
        raise ValueError('invalid ablation/event_study parameters')
    if pd.Timestamp(start) >= pd.Timestamp(end):
        raise ValueError('invalid window')
    if not ac.get('enabled', True) or cap == 0:
        return dict(rows=[], n_variants_tested=0, multiple_testing_note='No variants tested.', bonferroni_z_threshold=None)
    bars = bars.loc[bars.index < pd.Timestamp(end)]
    if bars.empty:
        raise ValueError('no bars before end')
    levels = list(dict.fromkeys(ac['level_sources']))
    timings = list(dict.fromkeys(ac['timing_triggers']))
    directions = list(dict.fromkeys(ac['direction_filters']))
    if set(timings)-{'kdj', 'spring', 'retest'} or set(directions)-{'none', 'macd_divergence', 'ema_trend'}:
        raise ValueError('unknown ablation trigger/filter')
    allcfg = deepcopy(cfg)
    allcfg['mtf']['level_layers_per_tf'] = sorted(set(levels) | set(cfg['mtf']['level_layers_per_tf']))
    allcfg['confluence']['pivot_config'] = 'A+B'
    allcfg['trendline']['enabled'] = True
    allcfg['liquidation']['enabled'] = True
    base = strategy_cls(allcfg).precompute(bars, aux)
    if base.bands is None:
        raise ValueError('ablation requires source-tagged MTF Features.bands')
    n = len(bars)
    frame = base.frame
    av = frame.atr.to_numpy(float)
    op, hi, lo, cl = (bars[k].to_numpy(float) for k in ('open', 'high', 'low', 'close'))
    # Calculate each future outcome once; no pandas slicing inside variants.
    entry = np.r_[op[1:], np.nan]
    unit = av*mult
    eligible = (bars.index >= pd.Timestamp(start)) & np.isfinite(unit) & (unit > 0) & np.isfinite(entry)
    resolved, wins = np.zeros(n, bool), np.zeros(n, bool)
    short_resolved, short_wins = np.zeros(n, bool), np.zeros(n, bool)
    for offset in range(1, min(maximum, n-1)+1):
        size = n-offset
        loss = lo[offset:] <= entry[:size]-unit[:size]
        win = hi[offset:] >= entry[:size]+unit[:size]
        fresh = ~resolved[:size] & (loss | win)
        wins[:size] |= fresh & win & ~loss
        resolved[:size] |= fresh
        short_loss = hi[offset:] >= entry[:size]+unit[:size]
        short_win = lo[offset:] <= entry[:size]-unit[:size]
        short_fresh = ~short_resolved[:size] & (short_loss | short_win)
        short_wins[:size] |= short_fresh & short_win & ~short_loss
        short_resolved[:size] |= short_fresh
    complete = np.arange(n)+maximum < n
    future = {}
    for h in horizons:
        values = np.full(n, np.nan)
        if h < n:
            values[:n-h] = (cl[h:]/entry[:n-h]-1)*100
        future[str(h)] = values

    def metrics(mask):
        side = np.ones(n, dtype=int)
        if isinstance(mask, tuple):
            mask, side = mask
        usable = eligible & (np.where(side == 1, resolved, short_resolved) | complete)
        selected = mask & usable
        count = int(selected.sum())
        w = int(np.where(side == 1, wins, short_wins)[selected].sum())
        p = w/count if count else None
        ci = None
        if count:
            den = 1+1.96**2/count
            center = (p+1.96**2/(2*count))/den
            half = 1.96*math.sqrt(p*(1-p)/count+1.96**2/(4*count**2))/den
            ci = [max(0., center-half), min(1., center+half)]
        returns = {}
        for h, values in future.items():
            v = (values*side)[mask & eligible & np.isfinite(values)]
            returns[h] = float(v.mean()) if len(v) else None
        return dict(n=count, wins=w, p_win=p, ci95=ci, mean_fwd_returns_pct=returns,
                    censored=int((mask & eligible & ~usable).sum()))

    rng = np.random.default_rng(ec.get('seed', 42))
    population = np.flatnonzero(eligible)
    random_mask = np.zeros(n, bool)
    if len(population) and samples:
        random_mask[rng.choice(population, min(samples, len(population)), replace=False)] = True
    baseline = metrics(random_mask)
    raw = base.bands
    research_cfg = deepcopy(allcfg)
    research_cfg['confluence'].update(min_core_hits=1, require_volume_profile_confirm=False)
    research_cfg['signals']['enable_short'] = False
    for kind in ('spring', 'retest'):
        research_cfg['timing'][kind]['enabled'] = True
    geometry_cache = {}
    production_geometry = {}

    def geometry(sources, production_cfg=None):
        sources = frozenset(sources)
        key = (tuple(sorted(sources)), production_cfg is not None)
        if production_cfg is None and key in geometry_cache:
            return geometry_cache[key]
        c = production_cfg or research_cfg
        if production_cfg is not None and key in production_geometry:
            return replace(production_geometry[key], key=strategy_cls.features_key(c))
        co = c['confluence']
        last_key, zs = None, []
        tt = co.get('touch_tolerance_pct', 0.)

        def zones_at(i):
            nonlocal last_key, zs
            bands = raw[i]
            liquidations = base.liquidation[i] if 'liquidation' in sources and production_cfg is None else ()
            signature = (id(bands), id(liquidations) if liquidations else 0)
            if signature != last_key:
                selected = [b for b in bands if b.layer in sources]
                selected += list(liquidations)
                if production_cfg is None and len(sources) == 1 and next(iter(sources)) in co['confirm_only_layers']:
                    # Confirm-only bands are zones in their own right in research.
                    zs = [Zone(b.lo, b.hi, b.price, (b.layer,), (b.label,), 1, 0, 0.) for b in selected]
                else:
                    zs = build_zones(selected, co['zone_tolerance_pct'],
                                     max_zone_width_pct=co['max_zone_width_pct'],
                                     core_layers=(list(co['core_layers']) + (['range'] if c.get('ranges', {}).get('enabled', False) else [])) if production_cfg else sources,
                                     confirm_layers=co['confirm_only_layers'] if production_cfg else [], weights={})
                    zs = [z for z in zs if z.core_hits >= co['min_core_hits']]
                if production_cfg is None and len(sources) > 1:
                    # ANY-zone timing includes wide confirm-only bands too.
                    zs += [Zone(b.lo, b.hi, b.price, (b.layer,), (b.label,), 1, 0, 0.)
                           for b in selected if b.layer in co['confirm_only_layers']]
                last_key = signature
            return zs

        if production_cfg is None:
            # Liquidation can change every entry bar. Do not retain millions of
            # per-variant Zone objects: research consumers only need one pass.
            zones = _MappedSequence(n, zones_at)
            longs = _MappedSequence(n, lambda i: [z for z in zones[i] if lo[i] <= z.hi and hi[i] >= z.lo])
            shorts = _MappedSequence(n, lambda i: [])
        else:
            zones, longs, shorts = [], [], []
            for i in range(n):
                current = zones_at(i)
                zones.append(current)
                longs.append([z for z in current if z.center <= cl[i]*(1+tt) and lo[i] <= z.hi*(1+tt) and cl[i] >= z.lo*(1-tt)])
                shorts.append([z for z in current if z.center >= cl[i]*(1-tt) and hi[i] >= z.lo*(1-tt) and cl[i] <= z.hi*(1+tt)])
        f = Features(frame, zones, longs, shorts, base.liquidation, strategy_cls.features_key(c), raw)
        if production_cfg is None and (len(sources) == 1 or sources == set(levels)):
            geometry_cache[key] = f
        if production_cfg is not None and not production_geometry:
            production_geometry[key] = f
        return f

    records = frame.to_dict('records')
    kdj = np.array([kdj_cross(records[i-1] if i else None, r, 1, cfg) for i, r in enumerate(records)])
    direction = {'none': np.ones(n, bool),
                 'macd_divergence': (frame.bull_age <= cfg['mtf']['divergence_validity_bars']).to_numpy(),
                 'ema_trend': (frame.direction_close > frame.tunnel_hi).to_numpy()}
    timing_cache = {}

    def timing_masks(sources):
        key = tuple(sorted(sources))
        if key not in timing_cache:
            f = geometry(sources)
            masks = {kind: np.zeros(n, bool) for kind in ('spring', 'retest')}
            for e in pattern_occurrences(bars, f, research_cfg):
                masks[e['type']][e['pos']] = True
            masks['kdj'] = kdj
            timing_cache[key] = masks
        return timing_cache[key]

    production_masks = {}

    def production(drop_level=None, drop_timing=None, drop_direction=None):
        c = deepcopy(cfg)
        sources = set(c['mtf']['level_layers_per_tf']) | {'floor_pivot'}
        if c.get('ranges', {}).get('enabled', False):
            sources.add('range')
        if 'A' not in c['confluence']['pivot_config']:
            sources.discard('swing_pivot')
        if 'B' not in c['confluence']['pivot_config']:
            sources.discard('floor_pivot')
        if not c.get('trendline', {}).get('enabled', False):
            sources.discard('trendline')
        if drop_level:
            sources.discard(drop_level)
            if drop_level == 'volume_profile':
                c['confluence']['require_volume_profile_confirm'] = False
            if drop_level == 'liquidation':
                c['liquidation']['enabled'] = False
        c['_ablation_drop_timing'] = [drop_timing] if drop_timing else []
        c['_ablation_drop_direction'] = [drop_direction] if drop_direction else []
        effective_timing = drop_timing
        mode = c.get('timing', {}).get('mode', 'kdj')
        if mode in ('kdj', 'spring', 'retest') and mode != drop_timing:
            effective_timing = None
        effective_direction = drop_direction
        if drop_direction == 'ema_trend' and c['mtf']['direction_rule'] != 'div_or_vegas':
            effective_direction = None
        signature = (tuple(sorted(sources)), effective_timing, effective_direction,
                     c['liquidation']['enabled'], c['confluence']['require_volume_profile_confirm'])
        if signature in production_masks:
            return production_masks[signature]
        f = geometry(sources, c)
        signals = strategy_cls(c).generate_signals(bars, aux, features=f)
        mask = np.zeros(n, bool)
        mask[bars.index.get_indexer(signals.index)] = True
        side = np.ones(n, dtype=int)
        if len(signals):
            side[bars.index.get_indexer(signals.index)] = signals.side.to_numpy(int)
        production_masks[signature] = (mask, side)
        return mask, side

    rows = []

    def add(name, group, make_mask):
        if len(rows) >= cap:
            return
        result = metrics(make_mask())
        p, q = result['p_win'], baseline['p_win']
        diff = p-q if p is not None and q is not None else None
        z = None
        if result['n'] and baseline['n']:
            pooled = (result['wins']+baseline['wins'])/(result['n']+baseline['n'])
            se = math.sqrt(pooled*(1-pooled)*(1/result['n']+1/baseline['n']))
            z = diff/se if se else None
        rows.append(dict(name=name, group=group, **result, diff_vs_random=diff, z=z))

    # Prioritize the production reference and requested single components under a cap.
    add('full', 'full', production)
    for source in levels:
        add('level:'+source, 'single_level', lambda s=source: np.array([bool(z) for z in geometry([s]).touches_long]))
    for kind in timings:
        add('timing:'+kind, 'single_timing', lambda k=kind: kdj if k == 'kdj' else timing_masks(levels)[k])
    for kind in directions:
        add('direction:'+kind, 'single_direction', lambda k=kind: direction[k])
    if ac.get('leave_one_out', True):
        for source in levels:
            add('full-level:'+source, 'leave_one_out', lambda s=source: production(drop_level=s))
        for kind in timings:
            add('full-timing:'+kind, 'leave_one_out', lambda k=kind: production(drop_timing=k))
        for kind in directions:
            if kind != 'none':
                add('full-direction:'+kind, 'leave_one_out', lambda k=kind: production(drop_direction=k))
    if ac.get('pairwise', True):
        for source in levels:
            for kind in timings:
                add('level:'+source+'×timing:'+kind, 'level_timing',
                    lambda s=source, k=kind: (kdj & np.array([bool(z) for z in geometry([s]).touches_long])) if k == 'kdj' else timing_masks([s])[k])
        for a, b in combinations(levels, 2):
            add('level:'+a+'×level:'+b, 'level_level',
                lambda a=a, b=b: np.array([any(a in z.layers and b in z.layers for z in zs) for zs in geometry([a, b]).touches_long]))
        for kind in timings:
            for d in directions:
                add('timing:'+kind+'×direction:'+d, 'timing_direction', lambda k=kind, d=d: (kdj if k == 'kdj' else timing_masks(levels)[k]) & direction[d])
    count = len(rows)
    alpha = .05/count if count else None
    return dict(rows=rows, random_baseline=baseline, n_variants_tested=count,
                bonferroni_alpha=alpha,
                bonferroni_z_threshold=NormalDist().inv_cdf(1-alpha/2) if alpha else None,
                multiple_testing_note='Exploratory correlated/overlapping events; pooled two-proportion z is descriptive, not an independence guarantee. Two-sided familywise alpha=0.05, Bonferroni across tested variants.',
                assumptions=dict(entry='next_open', atr='entry-TF ATR at trigger close', research_side='long', production_side='signal direction', baseline_side='long',
                                 ties='loss', unresolved_complete='loss', incomplete_unresolved='censored',
                                 baseline='seeded uniform bars without replacement in the same window',
                                 window='[start,end); outcomes must precede end',
                                 cap_order='full, singles, leave-one-out, pairs',
                                 inactive_leave_one_out='removing an inactive production component leaves triggers unchanged'))
