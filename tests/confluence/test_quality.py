from dataclasses import replace
import pandas as pd
import pytest
from btc_confluence.core import Zone
from btc_confluence.confluence import ZoneHistoryTracker, zone_quality


def fixture():
    z = Zone(99., 100., 99.5, ('vegas', 'floor_pivot'), ('4h:vegas:x', '1d:B:S1'), 1, 1, 0.)
    c = dict(tf_weights={'4h': .7, '1d': 1.}, reaction_max_bars=2, touch_lookback_bars=20,
             reaction_atr=1., break_atr=1., volume_spike_mult=2., recency_half_life_bars=2,
             component_weights={k: 1/6 for k in ('tf', 'prior_reactions', 'reaction_strength', 'volume', 'recency', 'layers')})
    h = pd.DataFrame(dict(close=[102., 100., 102., 103., 103., 100.],
                          low=[101., 99., 101., 102., 102., 99.],
                          high=[103., 101., 103., 103., 104., 101.],
                          atr=1., volume=[10., 30., 10., 10., 10., 10.]))
    return z, c, h


def test_components_maturity_and_prefix():
    z, c, h = fixture()
    assert zone_quality(z, h, 2, c)['components']['prior_reactions'] == 0
    q = zone_quality(z, h, 3, c)['components']
    assert q == pytest.approx(dict(tf=1., prior_reactions=1/3, reaction_strength=1., volume=1., recency=2**(-.5), layers=.4, flip=0.))
    assert zone_quality(z, h, 5, c)['components']['recency'] == pytest.approx(2**(-1.5))
    assert zone_quality(z, h, 5, c)['components']['prior_reactions'] == 1/3
    tracker = ZoneHistoryTracker(c)
    for i, row in h.iterrows():
        tracker.update(row)
        assert tracker.quality(z) == zone_quality(z, h, i, c)
        assert zone_quality(z, h.iloc[:i+1], i, c) == zone_quality(z, h, i, c)
    assert zone_quality(replace(z, labels=('4h:vegas:x',)), h, 5, c)['components']['tf'] == .7
    assert zone_quality(replace(z, lo=90., hi=91., center=90.5), h, 5, c)['components']['prior_reactions'] == 0
