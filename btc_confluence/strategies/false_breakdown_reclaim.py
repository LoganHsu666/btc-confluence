"""Causal higher-timeframe false-break reclaim; decisions at close, fills next open."""
import json
import pandas as pd
from ..core.bars import resample_closed, period_end, align_htf_to_base, tf_to_ms
from ..indicators import atr, zigzag_points
from ..indicators.structure import dow_trend


class FalseBreakdownReclaimStrategy:
    name = 'false_breakdown_reclaim'

    def __init__(self, cfg):
        self.cfg = dict(cfg.get(self.name, cfg))
        if self.cfg['entry_tf'] not in ('15m', '1h', '4h'):
            raise ValueError('false_breakdown_reclaim entry_tf must be 15m, 1h or 4h')
        if any(tf_to_ms(t) < tf_to_ms(self.cfg['entry_tf']) for t in self.cfg['level_tfs']):
            raise ValueError('level timeframes must not be shorter than entry_tf')
        if not 0 < self.cfg['tp1_fraction'] < 1:
            raise ValueError('tp1_fraction must be between zero and one')

    def precompute(self, bars, aux=None):
        c = self.cfg
        tf = c['entry_tf']
        if c.get('level_generator', 'legacy') == 'v2':
            from ..levels.key_levels_v2 import key_level_snapshots
            b = resample_closed(bars, c['direction_tf'], tf_to_ms(tf), allow_partial_if_ended=False)
            trend = align_htf_to_base(dow_trend(b).to_frame(), bars.index, c['direction_tf'], tf_to_ms(tf)).fillna(0).dow_trend
            return key_level_snapshots(bars, tf, c.get('min_tests', 2)), trend
        levels = []
        for htf in c['level_tfs']:
            b = resample_closed(bars, htf, tf_to_ms(tf), allow_partial_if_ended=False)
            a = atr(b.high, b.low, b.close, c['atr_n'])
            events = zigzag_points(b.high, b.low, b.close, a, 'atr', c['swing_atr_mult'])
            for e in events.itertuples():
                available = period_end(pd.DatetimeIndex([e.confirm_time]), htf)[0]
                # Quality is a fixed, causal prominence/TF score, not future performance.
                quality = min(100., 20*c['swing_atr_mult'] + (20 if htf == '1d' else 10 if htf == '4h' else 0))
                levels.append((available, e.price, htf, quality))
        htf = c['direction_tf']
        b = resample_closed(bars, htf, tf_to_ms(tf), allow_partial_if_ended=False)
        trend = align_htf_to_base(dow_trend(b).to_frame(), bars.index, htf, tf_to_ms(tf)).fillna(0).dow_trend
        return sorted(levels), trend

    def generate_signals(self, bars, aux=None, features=None):
        c = self.cfg
        events, trend = features if features is not None else self.precompute(bars, aux)
        pending, active, rows, j = {}, [], [], 0
        attempts = {}
        ends = period_end(bars.index, c['entry_tf'])
        previous = None
        v2 = c.get('level_generator', 'legacy') == 'v2'
        zones = {}
        roles = {}
        for i, r in enumerate(bars.itertuples()):
            while j < len(events) and events[j][0] <= ends[i]:
                if v2:
                    zones = {z.identity: z for z in events[j][1]}
                    for z in zones.values():
                        roles.setdefault(z.identity, z.role)
                    active = [(z.identity, (events[j][0], z.price, '1d+4h', 100.)) for z in zones.values()]
                else:
                    active.append((j, events[j]))
                j += 1
            if not v2:
                active = active[-c['max_levels']:]
            emitted = False
            for key, p in list(pending.items()):
                side, lo, hi, extreme, started, quality = p
                extreme = min(extreme, r.low) if side == 1 else max(extreme, r.high)
                pending[key][3] = extreme
                if i-started > c['reclaim_bars']:
                    del pending[key]; continue
                reclaimed = r.close > hi if side == 1 else r.close < lo
                if not reclaimed:
                    continue
                del pending[key]  # consume first reclaim, even when filters reject it
                attempts[key] = attempts.get(key, 0) + 1
                if emitted or (c['direction_filter'] and trend.iloc[i] != side):
                    continue
                stop = extreme*(1-side*c['stop_buffer_pct'])
                if abs(r.close-stop)/r.close < c['min_stop_pct']:
                    continue
                targets = sorted({e[1] for _, e in active if side*(e[1]-r.close) > 0}, reverse=side == -1)
                if len(targets) < 2:
                    continue
                rows.append(dict(time=r.Index, side=side, ref_price=r.close, stop=stop, take_profit=targets[0],
                                 runner_target=targets[1], min_stop_pct=c['min_stop_pct'],
                                 partial_tp={'enabled': True, 'tp1_fraction': c['tp1_fraction']},
                                 breakeven={'enabled': False}, confidence=quality/100,
                                 layers=['swing', 'false_breakdown_reclaim'],
                                 detail=json.dumps({'zone_lo': lo, 'zone_hi': hi, 'quality': quality,
                                     'level_id': key[0], 'level_tf': '1d+4h' if v2 else events[key[0]][2],
                                     'break_time': bars.index[started].isoformat(),
                                     'break_price': float(bars.close.iloc[started]),
                                     'reclaim_price': float(r.close), 'extreme': float(extreme),
                                     'attempt': attempts[key]})))
                emitted = True
            if previous is not None:
                for identity, e in active:
                    _, price, _, quality = e
                    if quality < c['min_quality']:
                        continue
                    lo, hi = price*(1-c['zone_half_width_pct']), price*(1+c['zone_half_width_pct'])
                    if v2:
                        lo, hi = zones[identity].lo, zones[identity].hi
                    for side in (1, -1):
                        if v2 and roles[identity] != side:
                            continue
                        key = (identity, side)
                        cross = previous >= lo and r.close < lo if side == 1 else previous <= hi and r.close > hi
                        if cross and key not in pending:
                            pending[key] = [side, lo, hi, r.low if side == 1 else r.high, i, quality]
            if v2:
                for identity, z in zones.items():
                    if r.close > z.hi:
                        roles[identity] = 1
                    elif r.close < z.lo:
                        roles[identity] = -1
            previous = r.close
        columns = ['side', 'ref_price', 'stop', 'take_profit', 'runner_target', 'min_stop_pct', 'partial_tp', 'breakeven', 'confidence', 'layers', 'detail']
        return pd.DataFrame(rows).set_index('time') if rows else pd.DataFrame(columns=columns, index=bars.index[:0])
