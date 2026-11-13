from copy import deepcopy
import json
import numpy as np
import pandas as pd
import pytest
from btc_confluence.indicators import chan_bi_points, dow_points, dow_trend, pivot_events
from btc_confluence.indicators.structure import _processed_bars, _events
from btc_confluence.levels import segment_overlay


def series(values, freq='h'):
    return pd.Series(values, index=pd.date_range('2024-01-01', periods=len(values), freq=freq, tz='UTC'), dtype=float)


def test_inclusion_direction_and_original_extremes():
    h, l = series([3, 5, 6, 7]), series([1, 3, 2, 4])
    snapshots = [(i, [b[:] for b in bars]) for i, bars in _processed_bars(h, l)]
    assert snapshots[2][1] == [[3, 1, 0, 0, 0], [6, 3, 2, 1, 2]]
    h, l = series([8, 6, 7, 5]), series([6, 4, 3, 2])
    snapshots = [(i, [b[:] for b in bars]) for i, bars in _processed_bars(h, l)]
    assert snapshots[2][1] == [[8, 6, 0, 0, 0], [6, 3, 1, 2, 2]]


def test_chan_fractals_gap_replace_and_confirmation():
    # High at 1 is replaced by the more extreme high at 3 before first bi.
    c = series([1, 5, 3, 7, 4, 2, 0, 3, 6, 8, 5, 3, 1, 4])
    events = chan_bi_points(c+.1, c-.1, {'min_bars_between': 3})
    assert list(events.kind) == ['high', 'low', 'high', 'low']
    assert list(events.pivot_pos) == [3, 6, 9, 12]
    assert list(events.confirm_pos) == [7, 7, 10, 13]
    assert (events.confirm_pos >= events.pivot_pos+1).all()
    assert chan_bi_points(c+.1, c-.1, {'min_bars_between': 20}).empty
    with pytest.raises(ValueError):
        chan_bi_points(c, c, {'min_bars_between': 0})


@pytest.mark.parametrize('method', ['chan_bi', 'dow'])
@pytest.mark.parametrize('xianduan', [False, True])
def test_structural_prefixes_and_dispatch(method, xianduan):
    rng = np.random.default_rng(42)
    c = series(100+np.cumsum(rng.normal(size=220)))
    bars = pd.DataFrame({'high': c+rng.uniform(.1, 2, len(c)),
                         'low': c-rng.uniform(.1, 2, len(c)), 'close': c})
    cfg = {'pivots': {'method': method, 'chan': {'min_bars_between': 2, 'use_xianduan': xianduan},
                       'dow': {'base_atr_mult': 1.2}, 'zigzag': {'atr_n': 3}}}
    events = pivot_events(bars, '1h', cfg)
    for k in range(1, len(c)+1):
        prefix = pivot_events(bars.iloc[:k], '1h', cfg)
        pd.testing.assert_frame_equal(prefix, events[events.confirm_pos < k].reset_index(drop=True))
    if method == 'dow':
        trend = dow_trend(bars, cfg_dow={'base_atr_mult': 1.2, 'atr_n': 3})
        for k in (1, 20, 80, 150):
            pd.testing.assert_series_equal(dow_trend(bars.iloc[:k], cfg_dow={'base_atr_mult': 1.2, 'atr_n': 3}), trend.iloc[:k])


def test_dow_first_ll_and_hh_flip_at_confirmation():
    idx = series(range(15)).index
    # Establish HH+HL; reject LH; first LL flips; first HH flips back.
    specs = [('high', 10), ('low', 5), ('high', 12), ('low', 7),
             ('high', 11), ('low', 6), ('high', 13)]
    rows = [(idx[i*2], idx[i*2+1], kind, price, i*2, i*2+1)
            for i, (kind, price) in enumerate(specs)]
    events = _events(rows, idx)
    trend = dow_trend(events, idx)
    assert list(trend.iloc[[6, 7, 10, 11, 12, 13]]) == [0, 1, 1, -1, -1, 1]
    mirrored = events.copy()
    mirrored['kind'] = events.kind.map({'high': 'low', 'low': 'high'})
    mirrored['price'] = -events.price
    pd.testing.assert_series_equal(dow_trend(mirrored, idx), -trend)


def test_overlay_schema_no_mutation_and_short_data():
    c = series(100+10*np.sin(np.arange(150)/4), '4h')
    bars = pd.DataFrame({'high': c+1, 'low': c-1, 'close': c})
    cfg = {'pivots': {'fractal_n': {'4h': 2}, 'chan': {'min_bars_between': 3}}}
    original = deepcopy(cfg)
    result = segment_overlay(bars, cfg)
    assert set(result) == {'zigzag', 'chan_bi', 'dow', 'fractal'}
    assert cfg == original
    json.dumps(result, allow_nan=False)
    for method, points in result.items():
        assert points, method
        for p in points:
            assert set(p) == {'time', 'price', 'kind', 'confirm_time'}
            assert pd.Timestamp(p['confirm_time']) >= pd.Timestamp(p['time'])
    bars.attrs['tf'] = '4h'
    assert all(not points for points in segment_overlay(bars.iloc[:0], cfg).values())


@pytest.mark.parametrize('method', ['chan_bi', 'dow'])
def test_new_events_feed_level_consumers(method):
    from btc_confluence.levels import SwingPivotBands, FibonacciBands
    c = series(100+10*np.sin(np.arange(150)/4), '4h')
    bars = pd.DataFrame({'high': c+1, 'low': c-1, 'close': c})
    cfg = {'pivots': {'method': method, 'chan': {'min_bars_between': 3}}}
    ev = pivot_events(bars, '4h', cfg)
    assert not ev.empty
    bands = SwingPivotBands(ev, {'keep_last_m': 10, 'cluster_pct': .001, 'time_decay_half_life_bars': 50})
    fib = FibonacciBands(ev, [.382, .618])
    first = int(ev.confirm_pos.iloc[0])
    assert bands.bands(first-1) == []
    assert bands.bands(first)
    assert fib.bands(len(bars)-1)


def test_xianduan_feature_confirmation_is_delayed():
    x = np.arange(500)
    c = series(100+(10+5*np.sin(x/50))*np.sin(x/4))
    cfg = {'min_bars_between': 3, 'use_xianduan': True}
    segments = chan_bi_points(c+1, c-1, cfg)
    bi = chan_bi_points(c+1, c-1, dict(cfg, use_xianduan=False))
    assert len(segments) >= 2
    assert (segments.kind != segments.kind.shift()).all()
    for e in segments.itertuples(index=False):
        base = bi.loc[bi.pivot_pos == e.pivot_pos].iloc[0]
        assert e.confirm_pos > base.confirm_pos
    for k in (80, 100, 200, 423):
        pd.testing.assert_frame_equal(chan_bi_points((c+1).iloc[:k], (c-1).iloc[:k], cfg),
                                      segments[segments.confirm_pos < k].reset_index(drop=True))
