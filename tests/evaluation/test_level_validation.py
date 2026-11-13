from types import SimpleNamespace
import json
import pandas as pd
import pytest
from btc_confluence.evaluation import level_validation_study
from btc_confluence.confluence.quality import touch_outcome
from tests.confluence.test_quality import fixture


@pytest.mark.parametrize('side,path,expected', [(1, [(101, 99, 100), (102, 100, 101)], 'hold'),
    (1, [(101, 99, 100), (100, 97, 98)], 'break'),
    (1, [(101, 99, 100), (100.5, 99, 100)], 'none'),
    (1, [(101, 99, 100), (102, 97, 98)], 'break'),
    (-1, [(101, 99, 100), (100, 98, 99)], 'hold')])
def test_outcomes(side, path, expected):
    z, _, _ = fixture()
    rows = [dict(high=h, low=l, close=c) for h,l,c in path]
    assert touch_outcome(z, rows, 0, side, 1., 1., 1., 2)[0] == expected


def test_baseline_and_causal_scores():
    z, c, h = fixture()
    h.index = pd.date_range('2024-01-01', periods=len(h), freq='15min', tz='UTC')
    f = SimpleNamespace(frame=h[['atr']], zones=[[z] for _ in range(len(h))])
    cfg = dict(level_quality=c, level_validation=dict(seed=42, random_levels_per_touch=3, max_bars=2, quantiles=3))
    result = level_validation_study(h, f, cfg, h.index[0], h.index[-1]+pd.Timedelta(minutes=15))
    assert result == level_validation_study(h, f, cfg, h.index[0], h.index[-1]+pd.Timedelta(minutes=15))
    json.dumps(result, allow_nan=False)
    assert len(result['records']) == 2
    assert len(result['baseline_records']) == 6
    for r in result['baseline_records']:
        assert r['zone_hi'] < z.lo or r['zone_lo'] > z.hi
    for n in range(2, len(h)+1):
        prefix = SimpleNamespace(frame=f.frame.iloc[:n], zones=f.zones[:n])
        partial = level_validation_study(h.iloc[:n], prefix, cfg, h.index[0], h.index[n-1]+pd.Timedelta(minutes=15))
        for a, b in zip(partial['records'], result['records']):
            assert a['quality'] == b['quality']
            assert a['quality_components'] == b['quality_components']
