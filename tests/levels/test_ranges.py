from dataclasses import replace
import pandas as pd
import pytest
from btc_confluence.levels import RangeTracker
from btc_confluence.core import Zone
from btc_confluence.confluence import zone_quality, build_zones


def fixture():
    idx = pd.date_range('2024-01-01', periods=9, freq='4h', tz='UTC')
    bars = pd.DataFrame(dict(high=[101,101,101,106,104,107,110,113,116],
                             low=[99,99,99,99,102,104,107,110,113],
                             close=[100,100,100,100,103,106,109,112,115]), index=idx)
    cfg = dict(min_bars=3, max_width_atr=3, breakout_close_atr=.5, max_age_bars=4)
    return bars, pd.Series(1., index=idx), cfg


@pytest.mark.parametrize('mirror', [False, True])
def test_range_close_flip_tf_expiration_and_prefix(mirror):
    bars, a, cfg = fixture()
    edge, side = 'top', 'support'
    if mirror:
        bars = pd.DataFrame(dict(high=200-bars.low, low=200-bars.high, close=200-bars.close), index=bars.index)
        edge, side = 'bottom', 'resistance'
    tracker = RangeTracker(bars, a, cfg, '4h')
    assert tracker.bands(1) == []
    bands = tracker.bands(2)
    assert {b.label for b in bands} == {'4h:RANGE:top', '4h:RANGE:bottom'}
    assert all(b.tf == '4h' and b.layer == 'range' for b in bands)
    assert not any(b.label.endswith(':flipped') for b in tracker.bands(3))  # wick only
    flipped = [b for b in tracker.bands(4) if b.label.endswith(':flipped')]
    assert len(flipped) == 1 and flipped[0].label == f'4h:RANGE:{edge}:flipped'
    assert flipped[0].side == side
    full = RangeTracker(bars, a, cfg, '4h')
    for i in range(len(bars)):
        expected = full.bands(i)
        assert RangeTracker(bars.iloc[:i+1], a.iloc[:i+1], cfg, '4h').bands(i) == expected
    assert full.bands(8) == []
    with pytest.raises(ValueError, match='monotonic'):
        full.bands(4)


def test_flip_bonus_is_fifteen_points_and_range_core_weight():
    bars, a, cfg = fixture()
    band = RangeTracker(bars, a, cfg, '4h').bands(4)[0]
    z = Zone(101, 101, 101, ('range',), ('4h:RANGE:top:flipped',), 1, 0, 1.)
    history = bars.assign(atr=a, volume=10)
    c = dict(flip_quality_bonus=.15)
    q = zone_quality(z, history, 4, c)
    assert q['score'] == 15 and q['components']['flip'] == .15
    assert zone_quality(replace(z, labels=('4h:RANGE:top',)), history, 4, c)['score'] == 0
    zone = build_zones([band], core_layers=['range'], confirm_layers=[], weights={})[0]
    assert zone.core_hits == 1 and zone.score == 1
