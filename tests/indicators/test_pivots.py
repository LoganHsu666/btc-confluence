import numpy as np
import pandas as pd
import pytest
from btc_confluence.indicators import zigzag_points, pivot_events, swing_points


def series(values):
    return pd.Series(values, index=pd.date_range('2024-01-01', periods=len(values), freq='h', tz='UTC'), dtype=float)


def test_zigzag_threshold_prefix_and_alternation():
    close = series([100, 103, 106, 105, 104, 102, 99, 100, 101, 103, 106, 104, 102])
    high, low = close+.25, close-.25
    a = series([1]*len(close))
    a.iloc[2] = 2  # threshold at the extreme is 4, even as current ATR falls
    events = zigzag_points(high, low, close, a, 'atr', 2, .04)
    assert events.iloc[1].kind == 'high'
    assert (events.iloc[1].pivot_pos, events.iloc[1].confirm_pos) == (2, 5)
    assert list(events.kind) == ['low', 'high', 'low', 'high']
    assert np.all(events.confirm_pos > events.pivot_pos)
    for k in range(1, len(close)+1):
        prefix = zigzag_points(high.iloc[:k], low.iloc[:k], close.iloc[:k], a.iloc[:k], 'atr', 2, .04)
        pd.testing.assert_frame_equal(prefix, events.loc[events.confirm_pos < k].reset_index(drop=True))


def test_pct_exact_reversal_and_no_same_bar_order_assumption():
    c = series([100, 110, 108, 99, 90, 99])
    events = zigzag_points(c, c, c, c*0, 'pct', 3, .1)
    assert events[['kind', 'pivot_pos', 'confirm_pos']].to_dict('records') == [
        dict(kind='low', pivot_pos=0, confirm_pos=1), dict(kind='high', pivot_pos=1, confirm_pos=3), dict(kind='low', pivot_pos=4, confirm_pos=5)]
    wide_high, wide_low = series([100, 120]), series([100, 80])
    assert zigzag_points(wide_high, wide_low, series([100, 100]), series([1, 1]), 'atr', 2, .1).empty


def test_large_fractal_dispatch_and_fallback():
    c = series(list(range(25))+list(range(25, -1, -1)))
    bars = pd.DataFrame(dict(high=c+1, low=c-1, close=c))
    expected = swing_points(bars.high, bars.low, 20)
    assert len(expected) == 1 and expected.iloc[0].confirm_pos == 45
    cfg = dict(pivots=dict(method='fractal', fractal_n={'1h': 20}), mtf=dict(swing_n={'1h': 3}))
    pd.testing.assert_frame_equal(pivot_events(bars, '1h', cfg), expected)
    cfg['pivots'].pop('fractal_n')
    pd.testing.assert_frame_equal(pivot_events(bars, '1h', cfg), swing_points(bars.high, bars.low, 3))
    cfg['pivots']['method'] = 'zigzag'
    assert not pivot_events(bars, '1h', cfg).empty
    cfg['pivots']['method'] = 'chan_bi'
    with pytest.raises(ValueError, match='unsupported'):
        pivot_events(bars, '1h', cfg)
