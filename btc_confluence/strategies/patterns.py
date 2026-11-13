"""Causal timing occurrences, retaining the initiating zone geometry."""


def pattern_occurrences(bars, features, cfg):
    timing = cfg.get('timing', {})
    spring = timing.get('spring', {})
    retest = timing.get('retest', {})
    pending, out = {}, []
    records = bars.to_dict('records')
    for i, bar in enumerate(records):
        for key, state in list(pending.items()):
            kind, side, _ = key
            b, z, touched = state
            limit = spring.get('reclaim_within_bars', 6) if kind == 'spring' else retest.get('rebreak_within_bars', 12)
            if i-b > limit:
                del pending[key]
                continue
            edge = z.lo if side == 1 else z.hi
            if kind == 'spring':
                threshold = z.center if spring.get('reclaim_close_above', 'lo') == 'center' else edge
                complete = side*(bar['close']-threshold) > 0
                # An excessive subsequent penetration invalidates the entire attempt.
                maximum = spring.get('max_penetration_pct', .02)
                if side*(bar['close']-edge)/edge < -maximum:
                    del pending[key]
                    continue
            else:
                edge = z.hi if side == 1 else z.lo
                complete = touched and side*(bar['close']-edge) > 0
                if not touched:
                    depth = retest.get('retest_depth', 'into_zone')
                    touched = (bar['low'] <= z.hi if side == 1 else bar['high'] >= z.lo) if depth == 'into_zone' else (bar['close'] < z.lo if side == 1 else bar['close'] > z.hi)
                    pending[key] = (b, z, touched)
            if complete:
                out.append(dict(pos=i, type=kind, side=side, zone=z, start=b,
                                pattern_low=min(x['low'] for x in records[b:i+1]),
                                pattern_high=max(x['high'] for x in records[b:i+1])))
                del pending[key]
        if i == 0:
            continue
        prev = records[i-1]['close']
        for z in features.zones[i]:
            if z.core_hits < cfg['confluence']['min_core_hits']:
                continue
            for side in (1, -1):
                if side == -1 and not cfg['signals'].get('enable_short', False):
                    continue
                edge = z.lo if side == 1 else z.hi
                penetration = -side*(bar['close']-edge)/edge
                if spring.get('enabled', True) and side*(prev-edge) >= 0 and spring.get('min_penetration_pct', .001) < penetration <= spring.get('max_penetration_pct', .02):
                    pending.setdefault(('spring', side, z.labels), (i, z, False))
                edge = z.hi if side == 1 else z.lo
                if retest.get('enabled', True) and side*(prev-edge) <= 0 and side*(bar['close']-edge)/edge > retest.get('min_breakout_pct', .001):
                    pending.setdefault(('retest', side, z.labels), (i, z, False))
    return out


def kdj_cross(previous, row, side, cfg):
    if previous is None:
        return False
    k = cfg['indicators']['kdj']
    return (previous['k'] <= previous['d'] and row['k'] > row['d'] and min(previous['k'], row['k']) < k['oversold_k']) if side == 1 else (previous['k'] >= previous['d'] and row['k'] < row['d'] and max(previous['k'], row['k']) > k['overbought_k'])
