"""颜驰Bit transcript rules; all state advances only on closed source bars."""
import warnings
import numpy as np
import pandas as pd
from btc_confluence.core.config import resolve
from btc_confluence.core import align_htf_to_base
from btc_confluence.indicators import atr, pivot_events
from btc_confluence.levels import RangeTracker, TrendlineTracker


def funding_frame(index, cfg, aux):
    fc = cfg['blogger'].get('funding_filter', {})
    out = pd.DataFrame({'funding_rate': np.nan, 'funding_bonus': 0.}, index=index)
    if not fc.get('enabled', False):
        return out
    funding = aux.get('funding')
    if funding is None:
        path = resolve(cfg['data']['funding_path'])
        if not path.exists():
            warnings.warn(f'funding filter disabled: missing {path}', RuntimeWarning)
            return out
        funding = pd.read_parquet(path)
    funding = funding.copy()
    if 'calc_time' in funding:
        v = funding.pop('calc_time')
        funding.index = pd.to_datetime(v, unit='ms', utc=True) if pd.api.types.is_numeric_dtype(v) else pd.to_datetime(v, utc=True)
    funding = funding.sort_index().loc[lambda x: ~x.index.duplicated(keep='last')]
    n = int(fc.get('falling_lookback', 3))
    funding['funding_bonus'] = (funding.funding_rate.diff().lt(0).rolling(n).sum().eq(n).astype(float)*fc.get('falling_bonus', .5))
    # Funding is visible at its settlement timestamp, never at the preceding label.
    return funding[['funding_rate', 'funding_bonus']].reindex(index, method='ffill')


def source_frame(h, tf, cfg):
    a = atr(h.high, h.low, h.close, **cfg['indicators']['atr'])
    events = pivot_events(h, tf, cfg)
    rc = dict(cfg.get('ranges', {}))
    rc['breakout_close_atr'] = cfg['blogger'].get('range_trading', {}).get('breakout_close_atr', rc.get('breakout_close_atr', .5))
    ranges = RangeTracker(h, a, rc, tf)
    tl = TrendlineTracker(events, h, a, dict(cfg['trendline'], tf=tf))
    vc = cfg['blogger'].get('failed_breakout_veto', {})
    highs = {}
    for e in events.itertuples():
        if e.kind == 'high':
            highs[int(e.confirm_pos)] = e.price
    last_high, pokes, last_break = np.nan, [], -1000000
    rows = []
    for i, bar in enumerate(h.itertuples()):
        previous = sorted(tl.lines[1], key=lambda x: -x[0])[:1]
        tl.bands(i)
        if previous and previous[0] not in tl.lines[1]:
            line = previous[0]
            if bar.close < line[1]+line[2]*(i-line[0])-cfg['trendline']['invalidate_close_atr']*a.iloc[i]:
                last_break = i
        old = ranges.current
        levels = [last_high] + ([old['top']] if old and old['broken'] is None else [])
        pokes = [(j, level) for j, level in pokes if i-j <= vc.get('close_back_within_bars', 3)]
        if vc.get('enabled', False):
            pokes += [(i, level) for level in levels if np.isfinite(level) and bar.high-level >= vc.get('poke_min_atr', .1)*a.iloc[i]]
        veto = any(bar.close < level for _, level in pokes)
        if veto:
            pokes = []
        ranges.bands(i)
        r = ranges.current if rc.get('enabled', False) else None
        flips = [v['top'] for (edge, _), v in ranges.flips.items() if edge == 'top'] if rc.get('enabled', False) else []
        rows.append(dict(range_bottom=r['bottom'] if r and r['broken'] is None else np.nan,
                         range_top=r['top'] if r and r['broken'] is None else np.nan,
                         flip_top=flips[-1] if flips else np.nan, veto_event=veto,
                         trendline_broken=i-last_break < cfg['blogger'].get('trendline_break_lookback', 20)))
        last_high = highs.get(i, last_high)
    return pd.DataFrame(rows, index=h.index, columns=['range_bottom', 'range_top', 'flip_top', 'veto_event', 'trendline_broken'])


def enrich(bars, higher, cfg, aux, ms):
    result = funding_frame(bars.index, cfg, aux)
    big = cfg.get('tiers', {}).get('big', {}).get('tfs', cfg['mtf']['level_tfs'])
    veto = np.zeros(len(bars), bool)
    for tf in set(big) | {cfg['mtf']['direction_tf']}:
        source = source_frame(higher[tf], tf, cfg)
        aligned = align_htf_to_base(source, bars.index, tf, ms)
        for col in ('range_bottom', 'range_top', 'flip_top'):
            if tf in big:
                result[tf+'_'+col] = aligned[col]
        if tf == cfg['mtf']['direction_tf']:
            result['trendline_broken'] = aligned.trendline_broken.fillna(False)
        # A confirmation is a pulse, not a forward-filled veto event.
        pulses = source[['veto_event']].copy()
        pulses['source_id'] = np.arange(len(source))
        ids = align_htf_to_base(pulses, bars.index, tf, ms)
        pulse = ids.veto_event.fillna(False) & ids.source_id.ne(ids.source_id.shift())
        veto |= pulse.rolling(cfg['blogger'].get('failed_breakout_veto', {}).get('veto_bars_entry_tf', 96), min_periods=1).max().astype(bool).to_numpy()
    result['blogger_veto'] = veto
    return result
