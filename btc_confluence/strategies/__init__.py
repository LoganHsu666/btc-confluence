"""Causal confluence strategy with reusable, parameter-scoped features."""
from copy import deepcopy
from dataclasses import dataclass
import hashlib
import json
import numpy as np
import pandas as pd
from btc_confluence.core import SIGNAL_COLUMNS, resample_closed, align_htf_to_base, tf_to_ms
from btc_confluence.indicators import vegas, macd, kdj, atr, swing_points, macd_divergence, bars_since
from btc_confluence.levels import (SwingPivotBands, FibonacciBands, RollingVolumeProfile,
                                  LiquidationEstimator, floor_pivots, floor_pivot_bands, vegas_bands)
from btc_confluence.confluence import build_zones

__all__ = ['ConfluenceStrategy', 'Features', 'features_key']


def features_key(cfg):
    """Configuration fingerprint only: callers must also scope caches to bars and aux."""
    c = deepcopy(cfg)
    indicators = c['indicators']
    indicators['divergence'].pop('validity_bars', None)
    indicators['vegas'].pop('use_filter', None)
    for k in ('oversold_k', 'overbought_k', 'strong_oversold_j'):
        indicators['kdj'].pop(k, None)
    confluence = c['confluence']
    # Weights are applied at signal time, not during expensive geometry computation.
    confluence.pop('weights', None)
    confluence.pop('require_volume_profile_confirm', None)
    liq = c['liquidation'] if c['liquidation']['enabled'] else {'enabled': False}
    liq.pop('use_as_tp_target', None)
    liq.pop('proximity_pct', None)
    liq.pop('oi_source', None)
    payload = {'indicators': indicators, 'confluence': confluence, 'liquidation': liq}
    return hashlib.sha1(json.dumps(payload, sort_keys=True).encode()).hexdigest()


@dataclass
class Features:
    frame: pd.DataFrame
    zones: list
    touches_long: list
    touches_short: list
    liquidation: list
    key: str
    bands: list | None = None


class ConfluenceStrategy:
    name = 'confluence'

    def __init__(self, cfg, reviewers=None, cache=None):
        self.cfg = deepcopy(cfg)
        self.reviewers = list(reviewers or [])
        self.cache = cache
        self.rejected = pd.DataFrame()
        self.debug = pd.DataFrame()

    @staticmethod
    def features_key(cfg):
        return features_key(cfg)

    def precompute(self, bars, aux):
        cfg, ind, co = self.cfg, self.cfg['indicators'], self.cfg['confluence']
        v = vegas(bars.close, **{k: ind['vegas'][k] for k in ('ema_fast', 'ema_slow', 'ema_filter')})
        m = macd(bars.close, **ind['macd'])
        k = kdj(bars.high, bars.low, bars.close, **{x: ind['kdj'][x] for x in ('n', 'm1', 'm2')})
        div_cfg = ind['divergence']
        div = macd_divergence(bars.close, bars.high, bars.low, m[div_cfg['source']],
                              div_cfg['swing_n'], div_cfg['max_lookback_bars'])
        frame = pd.concat([v, m, k], axis=1)
        frame['atr'] = atr(bars.high, bars.low, bars.close, **ind['atr'])
        frame['bull_age'], frame['bear_age'] = bars_since(div.bull_div), bars_since(div.bear_div)
        from btc_confluence.indicators.structure import dow_trend
        frame['dow_trend'] = dow_trend(bars)
        events = swing_points(bars.high, bars.low, ind['swing_pivot']['n'])
        for kind in ('low', 'high'):
            s = pd.Series(np.nan, index=bars.index)
            ev = events[events.kind == kind]
            s.iloc[ev.confirm_pos.to_numpy(int)] = ev.price.to_numpy()
            frame['last_'+kind] = s.ffill()
        ms = tf_to_ms(aux.get('timeframe', cfg['data']['interval']))
        for tf in ('1h', '4h'):
            if ms > tf_to_ms(tf):
                raise ValueError('strategy base timeframe must not exceed 1h')
            htf = resample_closed(bars, tf, ms)
            hv = vegas(htf.close, **{x: ind['vegas'][x] for x in ('ema_fast', 'ema_slow', 'ema_filter')})
            state = pd.DataFrame({'state': np.where(htf.close > hv.tunnel_hi, 'bull',
                                                  np.where(htf.close < hv.tunnel_lo, 'bear', 'neutral'))}, index=htf.index)
            frame['ltf_'+tf] = align_htf_to_base(state, bars.index, tf, ms)['state'].fillna('neutral')
        swing = SwingPivotBands(events, ind['swing_pivot'])
        fib = FibonacciBands(events, ind['fibonacci']['levels'])
        vp_cfg = ind['volume_profile']
        vp = RollingVolumeProfile(vp_cfg['lookback_bars'], vp_cfg['bin_pct'], vp_cfg['value_area_top_pct'])
        liq = LiquidationEstimator(cfg['liquidation'], aux.get('oi'), ms) if cfg['liquidation']['enabled'] else None
        floors = floor_pivots(bars).to_dict('records')
        # Structure geometry changes only when a swing is confirmed; decayed band weights
        # do not affect distinct-layer confluence scores.
        confirmations = set(events.confirm_pos)
        sb, fb = [], []
        all_zones, longs, shorts, liquidations = [], [], [], []
        tol = co['zone_tolerance_pct']
        tt = co.get('touch_tolerance_pct', tol)
        vrows = v.to_dict('records')
        for i, row in enumerate(bars.to_dict('records')):
            vp.update(row)
            lb = liq.step(row, bars.index[i]) if liq else []
            liquidations.append(lb)
            if i in confirmations:
                sb, fb = swing.bands(i), fib.bands(i)
            bands = vegas_bands(vrows[i], co['vegas_zone_bands']) + fb
            if 'A' in co['pivot_config']:
                bands += sb
            if 'B' in co['pivot_config']:
                bands += floor_pivot_bands({x: floors[i][x] for x in ind['floor_pivot']['levels']})
            # Only core bands define geometry; VP attaches without bridging zones.
            zones = build_zones(bands+vp.bands(), tol, core_layers=co['core_layers'],
                                confirm_layers=co['confirm_only_layers'], weights={},
                                max_zone_width_pct=co['max_zone_width_pct'])
            zones = [z for z in zones if z.core_hits >= co['min_core_hits']]
            all_zones.append(zones)
            longs.append([z for z in zones if z.center <= row['close']*(1+tt) and
                          row['low'] <= z.hi*(1+tt) and row['close'] >= z.lo*(1-tt)])
            shorts.append([z for z in zones if z.center >= row['close']*(1-tt) and
                           row['high'] >= z.lo*(1-tt) and row['close'] <= z.hi*(1+tt)])
        return Features(frame, all_zones, longs, shorts, liquidations, features_key(cfg))

    def generate_signals(self, bars, aux, features=None):
        f = features if features is not None else self.precompute(bars, aux)
        if f.key != features_key(self.cfg) or not f.frame.index.equals(bars.index):
            raise ValueError('features do not match configuration or bars index')
        cfg, co, ind, risk = self.cfg, self.cfg['confluence'], self.cfg['indicators'], self.cfg['risk']
        self.debug = f.frame[['ltf_1h', 'ltf_4h']].copy()
        output, rejected, used, episodes, active, last_touch = [], [], set(), {}, {1: set(), -1: set()}, {1: None, -1: None}
        rows = f.frame.to_dict('records')
        previous = None
        for i, (t, bar) in enumerate(zip(bars.index, bars.to_dict('records'))):
            r = rows[i]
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
                touch = last_touch[side]
                if touch is None or i-touch[0] > cfg['signals']['kdj_window_bars'] or touch[2] in used or previous is None:
                    continue
                z = touch[1]
                if co['require_volume_profile_confirm'] and 'volume_profile' not in z.layers:
                    continue
                div = r['bull_age' if side == 1 else 'bear_age'] <= ind['divergence']['validity_bars']
                rule = cfg['signals']['direction_rule']
                direction = div
                if rule == 'div_or_ema576':
                    direction = div or (ind['vegas']['use_filter'] and side*(bar['close']-r['ema_filter']) > 0)
                elif rule == 'div_or_dif_pos':
                    direction = div or side*r['dif'] > 0
                elif rule == 'dow':
                    direction = r.get('dow_trend', 0) == side
                elif rule != 'div_only':
                    raise ValueError('unknown direction_rule')
                tfs = ('1h', '4h') if cfg['timeframes']['long_tf'] == 'both' else (cfg['timeframes']['long_tf'],)
                blocked = any(r['ltf_'+tf] == ('bear' if side == 1 else 'bull') for tf in tfs)
                cross = previous['k'] <= previous['d'] and r['k'] > r['d'] and min(previous['k'], r['k']) < ind['kdj']['oversold_k'] if side == 1 else (
                    previous['k'] >= previous['d'] and r['k'] < r['d'] and max(previous['k'], r['k']) > ind['kdj']['overbought_k'])
                if not direction or blocked or not cross or not np.isfinite(r['atr']):
                    continue
                ref = bar['close']
                stop = (z.lo-risk['stop_atr_mult']*r['atr']) if side == 1 else (z.hi+risk['stop_atr_mult']*r['atr'])
                structure = r['last_low' if side == 1 else 'last_high']
                if np.isfinite(structure):
                    structural = structure*(1-side*risk['stop_structure_buffer_pct'])
                    stop = min(stop, structural) if side == 1 else max(stop, structural)
                distance = side*(ref-stop)
                if distance <= 0:
                    continue
                target_r = risk['tp_r'] if risk['take_profit'] == 'r_multiple' else risk['next_zone_fallback_r']
                tp = ref+side*target_r*distance
                if risk['take_profit'] == 'next_zone':
                    targets = [x.center for x in f.zones[i] if side*(x.center-ref) >= distance]
                    if cfg['liquidation']['enabled'] and cfg['liquidation']['use_as_tp_target']:
                        targets += [x.price for x in f.liquidation[i] if x.side == ('short_liq' if side == 1 else 'long_liq') and side*(x.price-ref) >= distance]
                    if targets:
                        tp = min(targets, key=lambda x: side*(x-ref))
                layers, labels = set(z.layers), list(z.labels)
                # Liquidation adds score after geometry; it cannot extend or create a zone.
                prox = cfg['liquidation']['proximity_pct']
                if cfg['liquidation']['enabled'] and any(x.side == ('long_liq' if side == 1 else 'short_liq') and
                    ((z.lo*(1-prox) <= x.price <= z.hi) if side == 1 else
                     (z.lo <= x.price <= z.hi*(1+prox))) for x in f.liquidation[touch[0]]):
                    layers.add('liquidation')
                weights = co['weights']
                subscores = {x: weights.get(x, 0.) for x in sorted(layers)}
                subscores['divergence'] = weights['divergence'] if div else 0.
                strong = r['j'] < ind['kdj']['strong_oversold_j'] if side == 1 else r['j'] > 100-ind['kdj']['strong_oversold_j']
                subscores['kdj_strong'] = weights['kdj_strong'] if strong else 0.
                candidate = dict(side=side, ref_price=float(ref), stop=float(stop), take_profit=float(tp),
                                 confidence=float(sum(subscores.values())), layers='|'.join(sorted(layers)),
                                 detail=json.dumps({'zone_lo': z.lo, 'zone_hi': z.hi, 'labels': labels, 'sub_scores': subscores}, sort_keys=True))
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

# Import after shared contracts and the comparison strategy are defined.
from .mtf import MTFConfluenceStrategy, mtf_features_key
__all__ += ['MTFConfluenceStrategy', 'mtf_features_key']

from .false_breakdown_reclaim import FalseBreakdownReclaimStrategy
__all__ += ['FalseBreakdownReclaimStrategy']
