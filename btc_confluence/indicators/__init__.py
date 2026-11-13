"""Causal numpy/pandas indicators. No internal package dependencies."""
import numpy as np
import pandas as pd

__all__ = ['ema', 'macd', 'vegas', 'kdj', 'atr', 'swing_points', 'zigzag_points', 'pivot_events', 'macd_divergence', 'bars_since']

def _positive(n):
    if int(n) != n or n <= 0:
        raise ValueError('period must be a positive integer')

def ema(s, n):
    _positive(n)
    return s.ewm(span=n, adjust=False).mean()

def macd(close, fast, slow, signal):
    dif = ema(close, fast) - ema(close, slow)
    dea = ema(dif, signal)
    return pd.DataFrame({'dif': dif, 'dea': dea, 'hist': 2 * (dif - dea)})

def vegas(close, ema_fast=144, ema_slow=169, ema_filter=576):
    a, b = ema(close, ema_fast), ema(close, ema_slow)
    return pd.DataFrame({'ema_fast': a, 'ema_slow': b, 'ema_filter': ema(close, ema_filter),
                         'tunnel_hi': np.maximum(a, b), 'tunnel_lo': np.minimum(a, b)})

def kdj(high, low, close, n=9, m1=3, m2=3):
    for p in (n, m1, m2):
        _positive(p)
    lo, hi = low.rolling(n, min_periods=1).min(), high.rolling(n, min_periods=1).max()
    rsv = ((close - lo) / (hi - lo) * 100).where(hi != lo, 50)
    # Prepend the explicit Chinese-style seed rather than using first RSV as seed.
    def smooth(s, m):
        values = pd.Series(np.r_[50., s.to_numpy()]).ewm(alpha=1/m, adjust=False).mean()
        return pd.Series(values.to_numpy()[1:], index=s.index)
    k = smooth(rsv, m1)
    d = smooth(k, m2)
    return pd.DataFrame({'k': k, 'd': d, 'j': 3*k-2*d})

def atr(high, low, close, n=14):
    _positive(n)
    tr = pd.concat([high-low, (high-close.shift()).abs(), (low-close.shift()).abs()], axis=1).max(axis=1)
    # Wilder: seed with the first n true ranges' arithmetic mean.
    seed = tr.copy() * np.nan
    if len(tr) >= n:
        seed.iloc[n-1] = tr.iloc[:n].mean()
        seed.iloc[n:] = tr.iloc[n:]
    return seed.ewm(alpha=1/n, adjust=False).mean().rename('atr')

def swing_points(high, low, n):
    _positive(n)
    rows = []
    for kind, s in [('high', high), ('low', low)]:
        left = s.shift().rolling(n).max() if kind == 'high' else s.shift().rolling(n).min()
        rev = s.iloc[::-1].shift().rolling(n)
        right = (rev.max() if kind == 'high' else rev.min()).iloc[::-1]
        mask = (s > left) & (s >= right) if kind == 'high' else (s < left) & (s <= right)
        for i in np.flatnonzero(mask.to_numpy()):
            rows.append((s.index[i], s.index[i+n], kind, float(s.iloc[i]), int(i), int(i+n)))
    cols = ['pivot_time', 'confirm_time', 'kind', 'price', 'pivot_pos', 'confirm_pos']
    return pd.DataFrame(rows, columns=cols).sort_values(['confirm_pos', 'pivot_pos', 'kind'], ignore_index=True)

def macd_divergence(close, high, low, macd_series, swing_n=3, max_lookback_bars=288):
    out = pd.DataFrame(False, index=close.index, columns=['bull_div', 'bear_div'])
    previous = {}
    for e in swing_points(high, low, swing_n).itertuples(index=False):
        old = previous.get(e.kind)
        if old is not None and e.pivot_pos-old.pivot_pos <= max_lookback_bars:
            a, b = macd_series.iloc[old.pivot_pos], macd_series.iloc[e.pivot_pos]
            ok = e.price < old.price and b > a if e.kind == 'low' else e.price > old.price and b < a
            if ok:
                out.iloc[e.confirm_pos, 0 if e.kind == 'low' else 1] = True
        previous[e.kind] = e
    return out

def bars_since(flag):
    positions = np.arange(len(flag))
    last = np.maximum.accumulate(np.where(flag.fillna(False).to_numpy(dtype=bool), positions, -1))
    return pd.Series(np.where(last >= 0, positions-last, np.nan), index=flag.index, name='bars_since')


def zigzag_points(high, low, close, atr, threshold_type='atr', atr_mult=3., pct=0.04):
    """Confirmed alternating extremes; thresholds are frozen at the extreme bar.

    Reversal uses the opposite wick on a later bar. A bar extending the running
    extreme cannot also confirm it: OHLC does not reveal intrabar ordering.
    The first qualifying high/low reversal initializes direction (high wins ties).
    """
    if threshold_type not in ('atr', 'pct'):
        raise ValueError('unknown zigzag threshold_type')
    if not np.isfinite(atr_mult) or atr_mult <= 0 or not np.isfinite(pct) or pct <= 0:
        raise ValueError('zigzag thresholds must be positive and finite')
    if not all(close.index.equals(s.index) for s in (high, low, atr)):
        raise ValueError('zigzag inputs must have identical indices')
    columns = ['pivot_time', 'confirm_time', 'kind', 'price', 'pivot_pos', 'confirm_pos']
    rows, direction = [], None
    hi = lo = None
    hv, lv, av = high.to_numpy(float), low.to_numpy(float), atr.to_numpy(float)
    def threshold(pos, price):
        return atr_mult*av[pos] if threshold_type == 'atr' else pct*abs(price)
    for i in range(len(close)):
        if not np.isfinite(hv[i]) or not np.isfinite(lv[i]):
            continue
        if hi is None or hv[i] > hv[hi]:
            hi = i
        if lo is None or lv[i] < lv[lo]:
            lo = i
        high_reversed = i > hi and np.isfinite(threshold(hi, hv[hi])) and threshold(hi, hv[hi]) > 0 and hv[hi]-lv[i] >= threshold(hi, hv[hi])
        low_reversed = i > lo and np.isfinite(threshold(lo, lv[lo])) and threshold(lo, lv[lo]) > 0 and hv[i]-lv[lo] >= threshold(lo, lv[lo])
        kind = ('high' if high_reversed else 'low' if low_reversed else None) if direction is None else (
            'high' if direction == 'high' and high_reversed else 'low' if direction == 'low' and low_reversed else None)
        if kind is None:
            continue
        pos = hi if kind == 'high' else lo
        price = hv[pos] if kind == 'high' else lv[pos]
        rows.append((close.index[pos], close.index[i], kind, float(price), int(pos), i))
        direction = 'low' if kind == 'high' else 'high'
        hi = lo = i
    result = pd.DataFrame(rows, columns=columns)
    # Empty prefixes carry the same dtypes as nonempty event streams.
    for column in ('pivot_time', 'confirm_time'):
        result[column] = result[column].astype(close.index.dtype)
    return result.astype({'kind': 'str', 'price': 'float64', 'pivot_pos': 'int64', 'confirm_pos': 'int64'})


def pivot_events(bars_tf, tf, cfg):
    """Dispatch structural pivots independently of divergence/entry stop pivots."""
    p = cfg.get('pivots', {})
    method = p.get('method', 'zigzag')
    if method == 'fractal':
        n = p.get('fractal_n', {}).get(tf)
        if n is None:
            n = cfg['mtf']['swing_n'][tf]
        return swing_points(bars_tf.high, bars_tf.low, n)
    if method == 'zigzag':
        z = p.get('zigzag', {})
        volatility = atr(bars_tf.high, bars_tf.low, bars_tf.close, z.get('atr_n', 14))
        return zigzag_points(bars_tf.high, bars_tf.low, bars_tf.close, volatility,
                             z.get('threshold_type', 'atr'), z.get('atr_mult', 3.), z.get('pct', .04))
    if method == 'chan_bi':
        return chan_bi_points(bars_tf.high, bars_tf.low, p.get('chan', {}))
    if method == 'dow':
        d = p.get('dow', {})
        volatility = atr(bars_tf.high, bars_tf.low, bars_tf.close,
                         d.get('atr_n', p.get('zigzag', {}).get('atr_n', 14)))
        return dow_points(bars_tf.high, bars_tf.low, bars_tf.close, volatility, d)
    raise ValueError('unsupported pivot method: '+str(method))

from .structure import chan_bi_points, dow_points, dow_trend
__all__ += ['chan_bi_points', 'dow_points', 'dow_trend']
