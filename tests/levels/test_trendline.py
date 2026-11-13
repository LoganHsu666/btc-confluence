from copy import deepcopy
import numpy as np
import pandas as pd
import pytest
import yaml
from btc_confluence.levels import TrendlineTracker


def fixture():
    with open('config.yaml') as f:
        cfg = yaml.safe_load(f)['trendline']
    cfg.update(tf='4h', band_half_width_atr=.1)
    bars = pd.DataFrame({'low': np.arange(12)+100., 'high': np.arange(12)+102., 'close': np.arange(12)+101.})
    events = pd.DataFrame([('low', 0, 1, 100.), ('low', 2, 4, 101.), ('low', 5, 6, 102.)],
                          columns=['kind', 'pivot_pos', 'confirm_pos', 'price'])
    return cfg, bars, events


def test_confirmation_projection_prefix_and_selection():
    cfg, bars, events = fixture()
    tracker = TrendlineTracker(events, bars, np.ones(12), cfg)
    assert tracker.bands(3) == []
    b = tracker.bands(4)[0]
    assert b.price == 102. and b.tf == '4h' and b.label == '4h:TL:up'
    assert tracker.bands(5)[0].price == 102.5
    latest = tracker.bands(6)[0]
    assert latest.price == pytest.approx(102+1/3)
    for t in range(7, 12):
        full = tracker.bands(t)
        prefix = TrendlineTracker(events[events.confirm_pos <= t], bars.iloc[:t+1], np.ones(t+1), cfg)
        assert prefix.bands(t) == full
    assert TrendlineTracker(events.sample(frac=1, random_state=4), bars, np.ones(12), cfg).bands(11) == full
    with pytest.raises(ValueError, match='monotonic'):
        tracker.bands(1)


def test_permanent_close_invalidation_and_confirmation_delay():
    cfg, bars, events = fixture()
    events = events.iloc[:2]
    # Wick through the line does not breach it.
    bars.loc[5, 'low'] = 90.
    tracker = TrendlineTracker(events, bars, np.ones(12), cfg)
    assert tracker.bands(5)
    bars.loc[6, 'close'] = 101.49  # line=103; threshold=0.5
    tracker = TrendlineTracker(events, bars, np.ones(12), cfg)
    assert tracker.bands(5)
    assert tracker.bands(6) == []
    assert tracker.bands(11) == []
    bars.loc[3, 'close'] = 99.  # already broken before the second pivot confirms
    assert TrendlineTracker(events, bars, np.ones(12), cfg).bands(4) == []


@pytest.mark.parametrize('minimum,maximum', [(0., .49), (.51, 1.)])
def test_slope_bounds(minimum, maximum):
    cfg, bars, events = fixture()
    cfg.update(slope_min_atr_per_bar=minimum, slope_max_atr_per_bar=maximum)
    assert TrendlineTracker(events.iloc[:2], bars, np.ones(12), cfg).bands(4) == []


def test_downtrend_mirror_gap_and_atr_anchor():
    cfg, bars, events = fixture()
    bars = 210-bars
    bars = bars.rename(columns={'low': 'high', 'high': 'low'})
    events = events.iloc[:2].copy()
    events['kind'], events['price'] = 'high', 210-events.price
    b = TrendlineTracker(events, bars, np.ones(12), cfg).bands(4)[0]
    assert b.label == '4h:TL:down' and b.price == 108.
    cfg['max_anchor_gap_bars'] = 1
    assert TrendlineTracker(events, bars, np.ones(12), cfg).bands(4) == []


def test_touches_and_current_atr_band_width():
    cfg, bars, events = fixture()
    events = events.iloc[:2]
    bars.loc[5, 'low'] = 102.5
    av = np.ones(12)
    av[5] = 2.
    tracker = TrendlineTracker(events, bars, av, cfg)
    before = tracker.bands(4)[0]
    after = tracker.bands(5)[0]
    assert after.weight == before.weight+1
    assert after.hi-after.price == pytest.approx(.2)
    assert after.price-after.lo == pytest.approx(.2)
