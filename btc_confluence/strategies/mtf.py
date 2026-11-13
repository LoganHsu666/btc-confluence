"""Closed-bar multi-timeframe direction, position and entry timing."""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import numpy as np
import pandas as pd
from btc_confluence.core import SIGNAL_COLUMNS, resample_closed, align_htf_to_base, tf_to_ms, tf_to_rule
from btc_confluence.indicators import vegas, macd, kdj, atr, swing_points, pivot_events, dow_trend, macd_divergence, bars_since
from btc_confluence.levels import (SwingPivotBands, FibonacciBands, RollingVolumeProfile,
                                  LiquidationEstimator, floor_pivot_bands, vegas_bands, TrendlineTracker, RangeTracker)
from btc_confluence.confluence import build_zones, ZoneHistoryTracker
from .patterns import pattern_occurrences, kdj_cross
from . import Features, ConfluenceStrategy, features_key as single_features_key


def mtf_features_key(cfg):
    """Feature geometry fingerprint; cache owners must additionally scope bars and aux."""
    mtf = deepcopy(cfg['mtf'])
    for key in ('level_tf_weights', 'divergence_validity_bars', 'direction_rule',
                'arbitration_tfs', 'kdj_window_bars', 'warmup_days'):
        mtf.pop(key, None)
    payload = {'base': single_features_key(cfg), 'mtf': mtf, 'trendline': cfg.get('trendline', {}),
               'pivots': cfg.get('pivots', {}), 'ranges': cfg.get('ranges', {}),
               'small_pivots': small_pivot_config(cfg)['pivots'],
               'blogger': cfg.get('blogger', {}), 'funding_path': cfg.get('data', {}).get('funding_path'),
               'dow_direction': cfg['mtf'].get('direction_rule') == 'dow'}
    return hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def small_pivot_config(cfg):
    """Geometry only; enablement, trigger selection and zone gating are signal-time."""
    out = deepcopy(cfg)
    small = cfg.get('tiers', {}).get('small', {})
    p = out.setdefault('pivots', {})
    p['method'] = small.get('pivot_method', p.get('method', 'zigzag'))
    p.setdefault('zigzag', {}).update(threshold_type='atr', atr_mult=small.get('zigzag_atr_mult', 2.))
    tf = cfg['mtf']['entry_tf']
    p.setdefault('fractal_n', {}).setdefault(tf, cfg['indicators']['swing_pivot']['n'])
    return out


def small_structure_frame(bars, cfg):
    """Expose confirmed entry-TF pivots only, never price bands or zones."""
    events = pivot_events(bars, cfg['mtf']['entry_tf'], small_pivot_config(cfg))
    frame = pd.DataFrame(index=bars.index)
    for kind in ('low', 'high'):
        values = pd.Series(np.nan, index=bars.index)
        shift = pd.Series(np.nan, index=bars.index)
        history = []
        for e in events[events.kind == kind].itertuples():
            values.iloc[int(e.confirm_pos)] = e.price
            history.append(e.price)
            # Long LL -> HL; short HH -> LH. Reset on each new same-side pivot.
            shift.iloc[int(e.confirm_pos)] = float(len(history) >= 3 and
                ((history[-2] < history[-3] and history[-1] > history[-2]) if kind == 'low'
                 else (history[-2] > history[-3] and history[-1] < history[-2])))
        frame['small_'+kind] = values.ffill()
        frame['small_shift_'+kind] = shift.ffill().fillna(0.)
    return frame


def completed_swings(events, index):
    """Last completed directional adjacent pair, visible at confirmation close."""
    frame = pd.DataFrame(np.nan, index=index,
                         columns=['up_low', 'up_high', 'down_low', 'down_high'])
    previous = None
    for e in events.sort_values(['confirm_pos', 'pivot_pos']).itertuples():
        if previous is not None and e.kind != previous.kind:
            low, high = sorted((previous.price, e.price))
            if high > low and ((previous.kind == 'low' and e.price > previous.price) or
                               (previous.kind == 'high' and e.price < previous.price)):
                prefix = 'up' if previous.kind == 'low' else 'down'
                frame.loc[index[int(e.confirm_pos)], [prefix+'_low', prefix+'_high']] = [low, high]
        previous = e
    return frame.ffill()


def vegas_params(ind):
    return {k: ind['vegas'][k] for k in ('ema_fast', 'ema_slow', 'ema_filter')}


def closed_bars(bars, tf, ms):
    if tf_to_ms(tf) < ms or tf_to_ms(tf) % ms:
        raise ValueError('MTF source timeframe must be an integer multiple of entry_tf')
    return resample_closed(bars, tf_to_rule(tf), ms)


def tag(bands, tf):
    return [b if b.tf == tf else replace(b, tf=tf, label=tf+':'+b.label) for b in bands]


def zone_multipliers(zone, tf_weights):
    aliases = {'A': 'swing_pivot', 'B': 'floor_pivot', 'fib': 'fibonacci',
               'vegas': 'vegas', 'vp': 'volume_profile', 'TL': 'trendline', 'RANGE': 'range'}
    out = {}
    for label in zone.labels:
        tf, kind, *_ = label.split(':')
        layer = aliases.get(kind)
        if layer is not None:
            out[layer] = max(out.get(layer, -np.inf), tf_weights.get(tf, 1.))
    return out


class MTFConfluenceStrategy(ConfluenceStrategy):
    name = 'mtf_confluence'
    features_key = staticmethod(mtf_features_key)

    def precompute(self, bars, aux):
        cfg, ind, co, mtf = self.cfg, self.cfg['indicators'], self.cfg['confluence'], self.cfg['mtf']
        if aux.get('timeframe', mtf['entry_tf']) != mtf['entry_tf']:
            raise ValueError('bars must use mtf.entry_tf')
        ms = tf_to_ms(mtf['entry_tf'])
        rc = cfg.get('ranges', {})
        range_tfs = set(rc.get('tfs', [])) if rc.get('enabled', False) else set()
        blogger = cfg.get('blogger', {}).get('enabled', False)
        if blogger and rc.get('enabled', False):
            range_tfs |= set(cfg.get('tiers', {}).get('big', {}).get('tfs', mtf['level_tfs']))
        core_layers = co['core_layers'] if blogger else list(dict.fromkeys(co['core_layers'] + (['range'] if rc.get('enabled', False) else [])))
        range_tfs = {t for t in range_tfs if tf_to_ms(t) >= ms and tf_to_ms(t) % ms == 0}   # range TFs below the entry TF are skipped
        tfs = range_tfs | set(mtf['level_tfs']) | {mtf['direction_tf'], '1d'} | set(mtf['arbitration_tfs'])
        if blogger:
            tfs |= set(cfg.get('tiers', {}).get('big', {}).get('tfs', mtf['level_tfs']))
        higher = {tf: closed_bars(bars, tf, ms) for tf in tfs}
        tunnels = {tf: vegas(h.close, **vegas_params(ind)) for tf, h in higher.items()}
        h = higher[mtf['direction_tf']]
        m = macd(h.close, **(dict(ind['macd'], fast=12, slow=26) if blogger else ind['macd']))
        dc = ind['divergence']
        div = macd_divergence(h.close, h.high, h.low, m[dc['source']],
                              dc['swing_n'], dc['max_lookback_bars'])
        direction = pd.concat([tunnels[mtf['direction_tf']], m], axis=1)
        direction['direction_close'] = h.close
        direction['bull_age'] = bars_since(div.bull_div)
        direction['bear_age'] = bars_since(div.bear_div)
        if mtf['direction_rule'] == 'dow':
            dcfg = dict(cfg.get('pivots', {}).get('dow', {}))
            dcfg.setdefault('atr_n', cfg.get('pivots', {}).get('zigzag', {}).get('atr_n', 14))
            direction['dow_trend'] = dow_trend(h, cfg_dow=dcfg)
        frame = align_htf_to_base(direction, bars.index, mtf['direction_tf'], ms)
        timing = kdj(bars.high, bars.low, bars.close, **{k: ind['kdj'][k] for k in ('n', 'm1', 'm2')})
        frame = pd.concat([frame, timing], axis=1)
        frame['atr'] = atr(bars.high, bars.low, bars.close, **ind['atr'])
        events = swing_points(bars.high, bars.low, ind['swing_pivot']['n'])
        for kind in ('low', 'high'):
            values = pd.Series(np.nan, index=bars.index)
            ev = events[events.kind == kind]
            values.iloc[ev.confirm_pos.to_numpy(int)] = ev.price.to_numpy(float)
            frame['last_'+kind] = values.ffill()

        frame = pd.concat([frame, small_structure_frame(bars, cfg)], axis=1)
        if blogger:
            from .blogger import enrich
            frame = pd.concat([frame, enrich(bars, higher, cfg, aux, ms)], axis=1)

        # Each set is built once per source bar, including decay in SOURCE bar units.
        # Only aligned integer IDs are mapped; no object reindexing or forming values.
        band_sets, positions = {}, {}
        enabled_layers = set(mtf['level_layers_per_tf'])
        for tf in dict.fromkeys(list(mtf['level_tfs']) + sorted(range_tfs)):
            h = higher[tf]
            tf_layers = enabled_layers if tf in mtf['level_tfs'] else set()
            events = (pivot_events(h, tf, cfg) if tf in mtf['level_tfs'] or tf_layers & {'swing_pivot', 'fibonacci', 'trendline'}
                      else swing_points(h.high.iloc[:0], h.low.iloc[:0], 1))
            if tf in mtf['level_tfs']:
                swings = align_htf_to_base(completed_swings(events, h.index), bars.index, tf, ms)
                frame = pd.concat([frame, swings.add_prefix('swing_'+tf+'_')], axis=1)
            range_tracker = RangeTracker(h, atr(h.high, h.low, h.close, **ind['atr']), rc, tf) if tf in range_tfs else None
            swing = SwingPivotBands(events, ind['swing_pivot'])
            fib = FibonacciBands(events, ind['fibonacci']['levels'])
            vc = ind['volume_profile']
            vp = RollingVolumeProfile(mtf['vp_lookback_bars'].get(tf, vc['lookback_bars']), vc['bin_pct'], vc['value_area_top_pct'])
            tl_cfg = cfg.get('trendline', {})
            tl = (TrendlineTracker(events, h, atr(h.high, h.low, h.close, **ind['atr']), dict(tl_cfg, tf=tf))
                  if tl_cfg.get('enabled', False) and tf in tl_cfg.get('tfs', []) and 'trendline' in tf_layers else None)
            sets = []
            vrows = tunnels[tf].to_dict('records')
            for j, row in enumerate(h.to_dict('records')):
                bands = []
                if 'swing_pivot' in tf_layers and 'A' in co['pivot_config']:
                    bands += swing.bands(j)
                if 'fibonacci' in tf_layers and 'fibonacci' in set(core_layers + co['confirm_only_layers']):
                    bands += fib.bands(j)
                if 'vegas' in tf_layers:
                    bands += vegas_bands(vrows[j], co['vegas_zone_bands'])
                if 'volume_profile' in tf_layers:
                    vp.update(row)
                    bands += vp.bands()
                if tl is not None:
                    bands += tl.bands(j)
                if range_tracker is not None:
                    rb = range_tracker.bands(j)
                    if blogger:
                        rb = [replace(b, layer='flip') if ':flipped' in b.label else b for b in rb]
                    bands += rb
                sets.append(tag(bands, tf))
            band_sets[tf] = sets
            ids = pd.DataFrame({'pos': np.arange(len(h))}, index=h.index)
            positions[tf] = align_htf_to_base(ids, bars.index, tf, ms)['pos'].fillna(-1).to_numpy(int)

        # A daily close makes the previous UTC day's pivots available immediately.
        # Expire them on missing days rather than carrying an older day's pivots.
        daily = higher['1d']
        p = (daily.high+daily.low+daily.close)/3
        floors = pd.DataFrame({'P': p, 'R1': 2*p-daily.low, 'S1': 2*p-daily.high,
                               'R2': p+daily.high-daily.low, 'S2': p-daily.high+daily.low,
                               'R3': daily.high+2*(p-daily.low),
                               'S3': daily.low-2*(daily.high-p)}, index=daily.index)
        floor_sets = [tag(floor_pivot_bands({k: row[k] for k in ind['floor_pivot']['levels']}), '1d')
                      for row in floors.to_dict('records')]
        daily_ids = pd.DataFrame({'pos': np.arange(len(daily))}, index=daily.index)
        daily_pos = align_htf_to_base(daily_ids, bars.index, '1d', ms)['pos'].fillna(-1).to_numpy(int)
        liq = LiquidationEstimator(cfg['liquidation'], aux.get('oi'), ms) if cfg['liquidation']['enabled'] else None
        all_zones, longs, shorts, liquidations = [], [], [], []
        raw_bands = []
        bands = []
        previous_signature, zones = None, []
        tt = co.get('touch_tolerance_pct', co['zone_tolerance_pct'])
        source_tfs = list(band_sets)
        source_positions = [positions[tf] for tf in source_tfs]
        for i, row in enumerate(bars.to_dict('records')):
            lb = tag(liq.step(row, bars.index[i]), mtf['entry_tf']) if liq else []
            liquidations.append(lb)
            day_pos = daily_pos[i]
            floor_pos = day_pos
            if day_pos >= 0:
                decision_day = (bars.index[i]+pd.Timedelta(milliseconds=ms)).normalize()
                if daily.index[day_pos].normalize()+pd.Timedelta(days=1) != decision_day:
                    floor_pos = -1
            signature = tuple(pos[i] for pos in source_positions) + (floor_pos,)
            if signature != previous_signature:
                bands = [b for tf, j in zip(source_tfs, signature) if j >= 0 for b in band_sets[tf][j]]
                if 'B' in co['pivot_config'] and floor_pos >= 0:
                    bands += floor_sets[floor_pos]
                zones = build_zones(bands, co['zone_tolerance_pct'], core_layers=core_layers,
                                    confirm_layers=co['confirm_only_layers'], weights={},
                                    max_zone_width_pct=co['max_zone_width_pct'])
                zones = [z for z in zones if z.core_hits >= co['min_core_hits']]
                previous_signature = signature
            raw_bands.append(bands)
            all_zones.append(zones)
            longs.append([z for z in zones if z.center <= row['close']*(1+tt) and
                          row['low'] <= z.hi*(1+tt) and row['close'] >= z.lo*(1-tt)])
            shorts.append([z for z in zones if z.center >= row['close']*(1-tt) and
                           row['high'] >= z.lo*(1-tt) and row['close'] <= z.hi*(1+tt)])
        return Features(frame, all_zones, longs, shorts, liquidations, mtf_features_key(cfg), raw_bands)

    def _timing_frame(self, bars, f):
        cfg, ind = self.cfg, self.cfg['indicators']
        frame = f.frame.copy()
        ms = tf_to_ms(cfg['mtf']['entry_tf'])
        for tf in cfg['mtf']['arbitration_tfs']:
            htf = closed_bars(bars, tf, ms)
            v = vegas(htf.close, **vegas_params(ind))
            state = pd.DataFrame({'state': np.where(htf.close > v.tunnel_hi, 'bull',
                                  np.where(htf.close < v.tunnel_lo, 'bear', 'neutral'))}, index=htf.index)
            frame['ltf_'+tf] = align_htf_to_base(state, bars.index, tf, ms)['state'].fillna('neutral')
        return frame

    def _events(self, bars, f, frame):
        events = [e for e in pattern_occurrences(bars, f, self.cfg)
                  if e['type'] not in self.cfg.get('_ablation_drop_timing', [])]
        rows = frame.to_dict('records')
        last = {1: {}, -1: {}}
        active, episodes = {1: set(), -1: set()}, {}
        for i, r in enumerate(rows):
            for side, touches in ((1, f.touches_long[i]), (-1, f.touches_short[i])):
                if side == -1 and not self.cfg['signals'].get('enable_short', False):
                    continue
                current = {(side, z.labels) for z in touches}
                for z in touches:
                    identity = (side, z.labels)
                    if identity not in active[side]:
                        episodes[identity] = i
                    last[side][identity] = (i, z, episodes[identity])
                active[side] = current
                last[side] = {key: value for key, value in last[side].items() if i-value[0] <= self.cfg['mtf']['kdj_window_bars']}
                if 'kdj' not in self.cfg.get('_ablation_drop_timing', []) and kdj_cross(rows[i-1] if i else None, r, side, self.cfg):
                    for touch in last[side].values():
                        events.append(dict(pos=i, type='kdj_cross_in_zone', side=side, zone=touch[1], start=touch[2]))
        events += self._small_events(bars, f, frame)
        return sorted((e for e in events if not self.cfg['confluence']['require_volume_profile_confirm'] or 'volume_profile' in e['zone'].layers), key=lambda e: e['pos'])

    def _small_events(self, bars, f, frame):
        small = self.cfg.get('tiers', {}).get('small', {})
        if not small.get('enabled', False):
            return []
        enabled = set(small.get('triggers', [])) - set(self.cfg.get('_ablation_drop_timing', []))
        if 'small_low' not in frame:
            frame = pd.concat([frame, small_structure_frame(bars, self.cfg)], axis=1)
        rows = frame.to_dict('records')
        closes = bars.close.to_numpy()
        active, episodes, recent, consumed = {1: set(), -1: set()}, {}, {1: {}, -1: {}}, set()
        out = []
        for i, r in enumerate(rows):
            for side, touches in ((1, f.touches_long[i]), (-1, f.touches_short[i])):
                if side == -1 and not self.cfg['signals'].get('enable_short', False):
                    continue
                identities = {z.labels for z in touches}
                for z in touches:
                    if z.labels not in active[side]:
                        episodes[side, z.labels] = i
                    recent[side][z.labels] = (i, z, episodes[side, z.labels])
                active[side] = identities
                recent[side] = {k: v for k, v in recent[side].items()
                                if i-v[0] <= self.cfg['mtf']['kdj_window_bars']}
                if not i:
                    continue
                low = r['small_low' if side == 1 else 'small_high']
                high = r['small_high' if side == 1 else 'small_low']
                reclaim = side*(closes[i-1]-low) < 0 < side*(closes[i]-low)
                broken = side*(closes[i-1]-high) <= 0 < side*(closes[i]-high)
                kinds = []
                if reclaim:
                    kinds.append('small_reclaim')
                if broken:
                    kinds.append('small_break')
                    if r['small_shift_low' if side == 1 else 'small_shift_high']:
                        kinds.append('structure_shift')
                for touched, z, start in recent[side].values():
                    for kind in kinds:
                        key = (side, z.labels, start, kind)
                        if kind in enabled and key not in consumed:
                            consumed.add(key)
                            out.append(dict(pos=i, type=kind, side=side, zone=z, start=start,
                                            structure=low))
        return out

    def _blogger_events(self, bars, f, frame):
        """Close confirmations only; no left-side/limit orders are emitted."""
        events = self._events(bars, f, frame)
        out = [e for e in events if e['type'] in ('spring', 'retest')]
        by_pos = {}
        for e in events:
            by_pos.setdefault(e['pos'], []).append(e)
        rc = self.cfg['blogger'].get('range_trading', {})
        if not rc.get('enabled', True):
            return out
        big = self.cfg.get('tiers', {}).get('big', {}).get('tfs', self.cfg['mtf']['level_tfs'])
        rows = frame.to_dict('records')
        for i, bar in enumerate(bars.itertuples()):
            r = rows[i]
            confirms = [e['type'] for e in by_pos.get(i, []) if e['side'] == 1 and e['type'] in ('kdj_cross_in_zone', 'spring', 'structure_shift')]
            if kdj_cross(rows[i-1] if i else None, r, 1, self.cfg):
                confirms.append('kdj_cross')
            for tf in big:
                bottom, top, flip = (r.get(tf+'_'+c, np.nan) for c in ('range_bottom', 'range_top', 'flip_top'))
                edge = bottom <= bar.close <= top and bar.close-bottom <= rc.get('edge_frac', .2)*(top-bottom)
                kind = None
                if edge and (confirms or not rc.get('right_side_confirm', True)):
                    kind = 'range_edge'
                elif np.isfinite(flip) and i and rows[i-1].get(tf+'_flip_top') == flip and bar.low <= flip < bar.close:
                    kind = 'range_breakout'
                if kind:
                    price = bottom if kind == 'range_edge' else flip
                    zones = [z for z in f.zones[i] if z.lo <= price <= z.hi]
                    if zones:
                        z = min(zones, key=lambda z: abs(z.center-price))
                        out.append(dict(pos=i, start=i, type=kind, side=1, zone=z,
                                        triggers=[kind]+confirms, range_id='%s:RANGE:%.6f' % (tf, price)))
        return sorted(out, key=lambda e: e['pos'])

    def pattern_events(self, bars, aux, features=None):
        """Every key-zone occurrence, including direction/arbitration failures."""
        f = features if features is not None else self.precompute(bars, aux)
        if aux.get('timeframe', self.cfg['mtf']['entry_tf']) != self.cfg['mtf']['entry_tf']:
            raise ValueError('bars must use mtf.entry_tf')
        if f.key != mtf_features_key(self.cfg) or not f.frame.index.equals(bars.index):
            raise ValueError('features do not match configuration or bars index')
        frame = self._timing_frame(bars, f)
        rows, output = frame.to_dict('records'), []
        for e in self._events(bars, f, frame):
            r, side = rows[e['pos']], e['side']
            div = r['bull_age' if side == 1 else 'bear_age'] <= self.cfg['mtf']['divergence_validity_bars']
            rule = self.cfg['mtf']['direction_rule']
            direction = div
            if rule == 'div_or_vegas':
                direction = div or (r['direction_close'] > r['tunnel_hi'] if side == 1 else r['direction_close'] < r['tunnel_lo'])
            elif rule == 'div_or_dif_pos':
                direction = div or side*r['dif'] > 0
            elif rule == 'dow':
                direction = r['dow_trend'] == side
            elif rule == 'macd_zero_trendline' and self.cfg.get('blogger', {}).get('enabled', False):
                direction = side*r['dif'] > 0 and not r.get('trendline_broken', False)
            elif rule != 'div_only':
                raise ValueError('unknown direction_rule')
            blocked = any(r['ltf_'+tf] == ('bear' if side == 1 else 'bull') for tf in self.cfg['mtf']['arbitration_tfs'])
            output.append(dict(time=bars.index[e['pos']], type=e['type'], zone_lo=e['zone'].lo,
                               zone_hi=e['zone'].hi, side=side, direction_ok=bool(direction),
                               ltf_blocked=bool(blocked), atr=r['atr']))
        result = pd.DataFrame(output, columns=['time', 'type', 'zone_lo', 'zone_hi', 'side', 'direction_ok', 'ltf_blocked', 'atr'])
        result = result.astype({'time': bars.index.dtype, 'type': 'str', 'zone_lo': float, 'zone_hi': float, 'side': int, 'direction_ok': bool, 'ltf_blocked': bool, 'atr': float})
        result.attrs['zone_touch_positions'] = [i for i, zs in enumerate(f.touches_long) if zs]
        result.attrs['atr'] = frame['atr'].tolist()
        return result

    def generate_signals(self, bars, aux, features=None):
        if aux.get('timeframe', self.cfg['mtf']['entry_tf']) != self.cfg['mtf']['entry_tf']:
            raise ValueError('bars must use mtf.entry_tf')
        f = features if features is not None else self.precompute(bars, aux)
        if f.key != mtf_features_key(self.cfg) or not f.frame.index.equals(bars.index):
            raise ValueError('features do not match configuration or bars index')
        cfg, co, ind, risk = self.cfg, self.cfg['confluence'], self.cfg['indicators'], self.cfg['risk']
        frame = self._timing_frame(bars, f)
        mode = cfg.get('timing', {}).get('mode', 'kdj')
        if mode not in ('kdj', 'spring', 'retest', 'kdj_or_patterns', 'kdj_and_pattern', 'small_structure', 'kdj_or_small', 'blogger'):
            raise ValueError('unknown timing.mode')
        dropped = set(cfg.get('_ablation_drop_timing', []))
        if dropped:
            patterns = [kind for kind in ('spring', 'retest')
                        if kind not in dropped and cfg.get('timing', {}).get(kind, {}).get('enabled', True)]
            if mode in ('kdj', 'spring', 'retest') and mode in dropped:
                mode = 'touch'
            elif mode == 'kdj_and_pattern':
                if 'kdj' in dropped:
                    mode = 'kdj_or_patterns' if patterns else 'touch'
                elif not patterns:
                    mode = 'kdj'
            elif mode == 'kdj_or_patterns' and 'kdj' in dropped and not patterns:
                mode = 'touch'
        choices = {}
        if mode not in ('kdj', 'touch'):
            history = {1: [], -1: []}
            paired = set()
            window = cfg.get('timing', {}).get('kdj_and_pattern_window_bars', 4)
            for e in (self._blogger_events(bars, f, frame) if mode == 'blogger' else self._events(bars, f, frame)):
                kind, side, i = e['type'], e['side'], e['pos']
                if kind.startswith('small_') or kind == 'structure_shift':
                    if mode not in ('small_structure', 'kdj_or_small', 'blogger'):
                        continue
                elif mode == 'small_structure' or (mode == 'kdj_or_small' and kind != 'kdj_cross_in_zone'):
                    continue
                if mode == 'kdj_or_small' and kind == 'kdj_cross_in_zone' and 'kdj' not in cfg.get('tiers', {}).get('small', {}).get('triggers', ['kdj']):
                    continue
                candidate = e
                if mode == 'kdj_and_pattern':
                    candidate = None
                    for old in reversed(history[side]):
                        if i-old['pos'] > window:
                            break
                        if (kind == 'kdj_cross_in_zone') != (old['type'] == 'kdj_cross_in_zone') and max(e['zone'].lo, old['zone'].lo) <= min(e['zone'].hi, old['zone'].hi):
                            pattern = old if kind == 'kdj_cross_in_zone' else e
                            identity = (side, pattern['type'], pattern['start'], pattern['zone'].labels)
                            if identity not in paired:
                                paired.add(identity)
                                candidate = dict(pattern, pos=i, end=pattern['pos'])
                                break
                    history[side].append(e)
                elif mode in ('spring', 'retest') and kind != mode:
                    candidate = None
                if candidate is not None:
                    choices.setdefault((i, side), candidate)
        self.debug = frame.copy()
        self.diagnostics = {'vetoes': int(frame.get('blogger_veto', pd.Series(dtype=bool)).sum()), 'funding_blocked': 0}
        output, rejected, used, episodes, active, last_touch = [], [], set(), {}, {1: set(), -1: set()}, {1: None, -1: None}
        rows = frame.to_dict('records')
        previous = None
        quality_tracker = ZoneHistoryTracker(dict(cfg.get('level_quality', {}), flip_quality_bonus=cfg.get('ranges', {}).get('flip_quality_bonus', 0.)))
        for i, (t, bar) in enumerate(zip(bars.index, bars.to_dict('records'))):
            r = rows[i]
            quality_tracker.update(bar, r['atr'])
            emitted = False
            for side, touches in ((1, f.touches_long[i]), (-1, f.touches_short[i])):
                current = set()
                for z in touches:
                    # Labels identify a structural zone; bounds move with core EMA lines.
                    identity = (side, z.labels)
                    current.add(identity)
                    if identity not in active[side]:
                        episodes[identity] = i
                    last_touch[side] = (i, z, (identity, episodes[identity]))
                active[side] = current
                if emitted or not cfg['signals'].get('enable_long' if side == 1 else 'enable_short', side == 1):
                    continue
                event = choices.get((i, side)) if mode not in ('kdj', 'touch') else None
                touch = last_touch[side]
                if mode not in ('kdj', 'touch'):
                    if event is None:
                        continue
                    touch = (event['start'], event['zone'], ('timing', side, event['type'], event['start'], event['zone'].labels))
                if event is not None and mode in ('small_structure', 'kdj_or_small'):
                    touch = (event['start'], event['zone'], ('small_episode', side, event['start'], event['zone'].labels))
                if mode == 'touch' and not touches:
                    continue
                if touch is None or (mode == 'kdj' and i-touch[0] > cfg['mtf']['kdj_window_bars']) or touch[2] in used or previous is None:
                    continue
                z = touch[1]
                if co['require_volume_profile_confirm'] and 'volume_profile' not in z.layers:
                    continue
                div = r['bull_age' if side == 1 else 'bear_age'] <= cfg['mtf']['divergence_validity_bars']
                rule = cfg['mtf']['direction_rule']
                direction = div
                if rule == 'div_or_vegas':
                    direction = div or (r['direction_close'] > r['tunnel_hi'] if side == 1 else r['direction_close'] < r['tunnel_lo'])
                elif rule == 'div_or_dif_pos':
                    direction = div or side*r['dif'] > 0
                elif rule == 'dow':
                    direction = r['dow_trend'] == side
                elif rule == 'macd_zero_trendline' and cfg.get('blogger', {}).get('enabled', False):
                    direction = side*r['dif'] > 0 and not r.get('trendline_broken', False)
                elif rule != 'div_only':
                    raise ValueError('unknown direction_rule')
                disabled = set(cfg.get('_ablation_drop_direction', []))
                if disabled:
                    components = []
                    if 'macd_divergence' not in disabled:
                        components.append(bool(div))
                    if 'ema_trend' not in disabled and rule == 'div_or_vegas':
                        components.append(bool(r['direction_close'] > r['tunnel_hi'] if side == 1 else r['direction_close'] < r['tunnel_lo']))
                    elif rule == 'div_or_dif_pos':
                        components.append(bool(side*r['dif'] > 0))
                    direction = any(components) if components else True
                tfs = cfg['mtf']['arbitration_tfs']
                blocked = any(r['ltf_'+tf] == ('bear' if side == 1 else 'bull') for tf in tfs)
                cross = previous['k'] <= previous['d'] and r['k'] > r['d'] and min(previous['k'], r['k']) < ind['kdj']['oversold_k'] if side == 1 else (
                    previous['k'] >= previous['d'] and r['k'] < r['d'] and max(previous['k'], r['k']) > ind['kdj']['overbought_k'])
                if not direction or blocked or (mode == 'kdj' and not cross) or not np.isfinite(r['atr']):
                    continue
                if cfg.get('blogger', {}).get('enabled', False) and side == 1:
                    if r.get('blogger_veto', False):
                        continue
                    fc = cfg['blogger'].get('funding_filter', {})
                    if fc.get('enabled', False) and fc.get('mode', 'block') == 'block' and r.get('funding_rate', np.nan) >= fc.get('high_threshold', .0001):
                        self.diagnostics['funding_blocked'] += 1
                        continue
                ref = bar['close']
                stop = (z.lo-risk['stop_atr_mult']*r['atr']) if side == 1 else (z.hi+risk['stop_atr_mult']*r['atr'])
                stop_method = 'zone'
                pattern_type = event['type'] if event is not None else mode
                if event is not None and pattern_type != 'kdj_cross_in_zone' and (pattern_type in ('small_reclaim', 'small_break', 'structure_shift') or cfg.get('timing', {}).get('stop_for_patterns', 'pattern_low') == 'pattern_low'):
                    extreme = bars.iloc[event['start']:event.get('end', i)+1]['low' if side == 1 else 'high']
                    pattern_stop = (extreme.min()-risk['stop_atr_mult']*r['atr']) if side == 1 else (extreme.max()+risk['stop_atr_mult']*r['atr'])
                    if pattern_type in ('small_reclaim', 'small_break', 'structure_shift'):
                        stop = min(stop, pattern_stop) if side == 1 else max(stop, pattern_stop)
                    else:
                        stop = pattern_stop
                if event is not None and 'structure' in event and np.isfinite(event['structure']):
                    structural_stop = event['structure']-side*risk['stop_atr_mult']*r['atr']
                    stop = min(stop, structural_stop) if side == 1 else max(stop, structural_stop)
                structure = r['last_low' if side == 1 else 'last_high']
                if np.isfinite(structure):
                    structural = structure*(1-side*risk['stop_structure_buffer_pct'])
                    stop = min(stop, structural) if side == 1 else max(stop, structural)
                # TF weights are signal parameters; keep all TF swing geometry reusable.
                available = [tf for tf in cfg['mtf']['level_tfs']
                             if np.isfinite(r.get('swing_'+tf+('_up_low' if side == 1 else '_down_low'), np.nan))]
                swing = None
                if available:
                    tf = max(available, key=lambda tf: cfg['mtf']['level_tf_weights'].get(tf, 1.))
                    prefix = 'swing_'+tf+('_up_' if side == 1 else '_down_')
                    swing = (r[prefix+'low'], r[prefix+'high'])
                if risk.get('stop_mode', 'zone') == 'fib_retracement' and swing is not None:
                    low, high = swing
                    retracement = (low+(1-risk['fib_stop_level'])*(high-low) if side == 1
                                   else high-(1-risk['fib_stop_level'])*(high-low))
                    stop = (min(low, retracement) if side == 1 else max(high, retracement))-side*risk['stop_atr_mult']*r['atr']
                    stop_method = 'fib_retracement'
                distance = side*(ref-stop)
                if distance <= 0:
                    continue
                target_r = risk['tp_r'] if risk['take_profit'] == 'r_multiple' else risk['next_zone_fallback_r']
                tp = ref+side*target_r*distance
                tp_method = 'r_multiple' if risk['take_profit'] == 'r_multiple' else 'next_zone_fallback_r'
                if risk['take_profit'] == 'fib_extension' and swing is not None:
                    low, high = swing
                    targets = [(low+e*(high-low) if side == 1 else high-e*(high-low))
                               for e in risk['fib_tp_levels']]
                    targets = [x for x in targets if side*(x-ref) >= distance]
                    if targets:
                        tp = min(targets, key=lambda x: side*(x-ref))
                        tp_method = 'fib_extension'
                if risk['take_profit'] == 'next_zone':
                    targets = [x.center for x in f.zones[i] if side*(x.center-ref) >= distance]
                    if cfg['liquidation']['enabled'] and cfg['liquidation']['use_as_tp_target']:
                        targets += [x.price for x in f.liquidation[i] if x.side == ('short_liq' if side == 1 else 'long_liq') and side*(x.price-ref) >= distance]
                    if targets:
                        tp = min(targets, key=lambda x: side*(x-ref))
                        tp_method = 'next_zone'
                layers, labels = set(z.layers), list(z.labels)
                # Liquidation adds score after geometry; it cannot extend or create a zone.
                prox = cfg['liquidation']['proximity_pct']
                if cfg['liquidation']['enabled'] and any(x.side == ('long_liq' if side == 1 else 'short_liq') and
                    ((z.lo*(1-prox) <= x.price <= z.hi) if side == 1 else
                     (z.lo <= x.price <= z.hi*(1+prox))) for x in f.liquidation[touch[0]]):
                    layers.add('liquidation')
                weights = co['weights']
                multipliers = zone_multipliers(z, cfg['mtf']['level_tf_weights'])
                subscores = {x: weights.get(x, 1. if x == 'range' else 0.) * multipliers.get(x, 1.) for x in sorted(layers)}
                subscores['divergence'] = weights['divergence'] if div else 0.
                strong = r['j'] < ind['kdj']['strong_oversold_j'] if side == 1 else r['j'] > 100-ind['kdj']['strong_oversold_j']
                subscores['kdj_strong'] = weights['kdj_strong'] if strong else 0.
                if cfg.get('blogger', {}).get('enabled', False):
                    subscores['funding_falling'] = float(r.get('funding_bonus', 0.)) if pd.notna(r.get('funding_bonus')) else 0.
                quality = quality_tracker.quality(replace(z, layers=tuple(sorted(layers))), side=side)
                if cfg.get('level_quality', {}).get('enabled', True) and quality['score'] < cfg.get('level_quality', {}).get('min_quality_for_signal', 0):
                    continue
                candidate = dict(side=side, ref_price=float(ref), stop=float(stop), take_profit=float(tp),
                                 confidence=float(sum(subscores.values())), layers='|'.join(sorted(layers)),
                                 detail=json.dumps({'zone_lo': z.lo, 'zone_hi': z.hi, 'labels': labels, 'sub_scores': subscores, 'tfs': sorted({label.split(':', 1)[0] for label in labels})}, sort_keys=True))
                candidate['layers'] += '|timing:'+pattern_type
                detail = json.loads(candidate['detail'])
                detail['quality'] = quality['score']
                detail['quality_components'] = quality['components']
                detail['timing'] = pattern_type
                detail['stop_method'] = stop_method
                detail['tp_method'] = tp_method
                if cfg.get('blogger', {}).get('enabled', False):
                    zone_id = event.get('range_id') if event is not None else None
                    zone_id = zone_id or ('%s:%.6f' % ('|'.join(z.labels), z.center))
                    detail.update(triggers_fired=event.get('triggers', [pattern_type]) if event else [pattern_type],
                                  funding_rate=float(r['funding_rate']) if pd.notna(r.get('funding_rate')) else None,
                                  veto_status=bool(r.get('blogger_veto', False)), range_id=zone_id)
                    if cfg['blogger'].get('no_reentry_after_target', False):
                        candidate['no_reentry_zone_id'] = zone_id
                candidate['detail'] = json.dumps(detail, sort_keys=True)
                used.add(touch[2])
                approved = True
                for reviewer in self.reviewers:
                    payload = dict(candidate, time=t.isoformat(), reviewer=reviewer.name)
                    key = hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()
                    response = self.cache.get(key) if self.cache is not None else None
                    if response is None:
                        context = {'recent_bars': bars.iloc[max(0, i-cfg.get('reviewer', {}).get('window_bars', 100)+1):i+1].copy(),
                                   'indicators': dict(r)}
                        if aux.get('chart_image_path'):
                            context['chart_image_path'] = aux['chart_image_path']
                        response = reviewer.review(dict(payload), context)
                        if not isinstance(response.get('approve'), bool) or not isinstance(response.get('reason'), str):
                            raise ValueError('review must return approve: bool and reason: str')
                        if self.cache is not None:
                            self.cache.put(key, response)
                    if not response['approve']:
                        rejected.append(dict(candidate, time=t, reviewer=reviewer.name, reason=response['reason']))
                        approved = False
                        break
                if approved:
                    output.append(dict(candidate, time=t))
                    emitted = True
            previous = r
        self.rejected = pd.DataFrame(rejected)
        if not output:
            return pd.DataFrame(columns=SIGNAL_COLUMNS, index=bars.index[:0])
        return pd.DataFrame(output).set_index('time').rename_axis(bars.index.name)
