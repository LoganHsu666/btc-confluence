"""Causal Chan and Dow segment endpoints (immutable confirmed events)."""
import numpy as np
import pandas as pd

COLUMNS = ['pivot_time', 'confirm_time', 'kind', 'price', 'pivot_pos', 'confirm_pos']


def _events(rows, index):
    out = pd.DataFrame(rows, columns=COLUMNS)
    for col in ('pivot_time', 'confirm_time'):
        out[col] = out[col].astype(index.dtype)
    return out.astype({'kind': 'str', 'price': 'float64', 'pivot_pos': 'int64', 'confirm_pos': 'int64'})


def _processed_bars(high, low):
    """Yield snapshots after every close; only the last processed bar is mutable.

    Unknown initial direction defaults up; equal extremes retain the earlier
    original position. Each record is [high, low, high_pos, low_pos, last_pos].
    """
    if not high.index.equals(low.index):
        raise ValueError('Chan inputs must have identical indices')
    bars, direction = [], 1
    for i, (h, l) in enumerate(zip(high.to_numpy(float), low.to_numpy(float))):
        if not np.isfinite(h) or not np.isfinite(l):
            continue
        if h < l:
            raise ValueError('high must be >= low')
        if bars and ((h <= bars[-1][0] and l >= bars[-1][1]) or
                     (h >= bars[-1][0] and l <= bars[-1][1])):
            b = bars[-1]
            for j, value in enumerate((h, l)):
                if (value > b[j] if direction == 1 else value < b[j]):
                    b[j], b[j+2] = value, i
            b[4] = i
        else:
            if bars:
                direction = 1 if h > bars[-1][0] else -1
            bars.append([h, l, i, i, i])
        yield i, bars


def chan_bi_points(high, low, cfg_chan=None):
    """Inclusion → strict three-bar fractals → alternating confirmed bi.

    Middle positions must differ by >= min_bars_between (default 4).
    The first endpoint stays provisional until an eligible opposite fractal;
    both endpoints then confirm together. Confirmed endpoints never move.
    Later same-kind candidates are ignored, since their bi is already sealed.
    Xianduan is a simplified feature-sequence fractal: three successive
    same-kind bi endpoints define a strict extreme, sealed by the third one.
    It omits recursive feature inclusion and gap/second-sequence rules.
    """
    cfg = cfg_chan or {}
    gap = cfg.get('min_bars_between', 4)
    if int(gap) != gap or gap < 1:
        raise ValueError('min_bars_between must be a positive integer')
    rows, pending, last, seen = [], None, None, -1
    for now, bars in _processed_bars(high, low):
        if len(bars) < 3:
            continue
        middle = len(bars)-2
        if middle == seen:
            continue
        # A right bar can subsequently merge only in its existing direction;
        # strict fractal inequalities therefore cannot be undone by inclusion.
        a, b, c = bars[-3:]
        kind = ('high' if b[0] > max(a[0], c[0]) and b[1] > max(a[1], c[1]) else
                'low' if b[0] < min(a[0], c[0]) and b[1] < min(a[1], c[1]) else None)
        if kind is None:
            continue
        seen = middle
        j = 0 if kind == 'high' else 1
        candidate = (kind, b[j], b[j+2], middle)
        if last is None:
            if pending is None or (pending[0] == kind and
                    (candidate[1] > pending[1] if kind == 'high' else candidate[1] < pending[1])):
                pending = candidate
            elif pending[0] != kind and middle-pending[3] >= gap:
                for k, price, pos, _ in (pending, candidate):
                    rows.append((high.index[pos], high.index[now], k, price, pos, now))
                last = candidate
        elif kind != last[0] and middle-last[3] >= gap:
            rows.append((high.index[candidate[2]], high.index[now], kind, candidate[1], candidate[2], now))
            last = candidate
    bi = _events(rows, high.index)
    if not cfg.get('use_xianduan', False):
        return bi
    features, segment, output = {'high': [], 'low': []}, None, []
    for e in bi.itertuples(index=False):
        seq = features[e.kind]
        seq.append(e)
        if len(seq) < 3:
            continue
        a, b, c = seq[-3:]
        extreme = b.price > max(a.price, c.price) if e.kind == 'high' else b.price < min(a.price, c.price)
        if extreme and (segment is None or segment != b.kind):
            output.append((b.pivot_time, e.confirm_time, b.kind, b.price, b.pivot_pos, e.confirm_pos))
            segment = b.kind
    return _events(output, high.index)


def _dow_structure(events):
    """Classify against accepted structural extremes; equality is neutral."""
    previous, labels, trend = {}, {}, 0
    for e in events.sort_values(['confirm_pos', 'pivot_pos']).itertuples(index=False):
        old = previous.get(e.kind)
        label = None if old is None or e.price == old else (
            ('HH' if e.price > old else 'LH') if e.kind == 'high' else ('HL' if e.price > old else 'LL'))
        accept = not ((trend == 1 and label == 'LH') or (trend == -1 and label == 'HL'))
        if accept:
            previous[e.kind] = e.price
            labels[e.kind] = label
            if trend == 1 and label == 'LL':
                trend = -1
            elif trend == -1 and label == 'HH':
                trend = 1
            elif trend == 0:
                if labels.get('high') == 'HH' and labels.get('low') == 'HL':
                    trend = 1
                elif labels.get('high') == 'LH' and labels.get('low') == 'LL':
                    trend = -1
            yield e, trend


def dow_points(high, low, close, atr, cfg_dow=None):
    """ATR base swings filtered to structural HH/HL or LH/LL plus first break.

    Startup swings are retained; rejected countertrend pivots never rewrite
    history. Comparisons use the last accepted same-kind structural endpoint.
    """
    from . import zigzag_points
    cfg = cfg_dow or {}
    base = zigzag_points(high, low, close, atr, 'atr', cfg.get('base_atr_mult', 1.5))
    return _events([tuple(e) for e, _ in _dow_structure(base)], close.index)


def dow_trend(events_or_bars, index=None, cfg_dow=None):
    """Return +1/-1/0 at confirmation closes, forward-filled on index.

    Accept six-column events plus an explicit bar index, or OHLC bars (ATR14
    by default). Event-only calls return values on unique confirmation times.
    """
    data = events_or_bars
    if 'confirm_time' not in data.columns:
        from . import atr
        cfg = cfg_dow or {}
        events = dow_points(data.high, data.low, data.close,
                            atr(data.high, data.low, data.close, cfg.get('atr_n', 14)), cfg)
        index = data.index if index is None else index
    else:
        events = data
        if index is None:
            index = pd.Index(events.confirm_time.drop_duplicates())
    changes = {e.confirm_time: trend for e, trend in _dow_structure(events)}
    values = pd.Series(changes, dtype='int64').sort_index()
    return values.reindex(values.index.union(index)).ffill().reindex(index).fillna(0).astype('int64').rename('dow_trend')
