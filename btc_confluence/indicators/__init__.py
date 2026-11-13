"""Causal numpy/pandas indicators. No internal package dependencies."""
import numpy as np
import pandas as pd

__all__ = ['ema', 'macd', 'vegas', 'kdj', 'atr', 'swing_points', 'macd_divergence', 'bars_since']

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
