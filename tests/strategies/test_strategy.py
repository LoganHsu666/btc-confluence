from copy import deepcopy
import json
import numpy as np
import pandas as pd
import pytest
import yaml
from btc_confluence.strategies import ConfluenceStrategy, Features, features_key
from btc_confluence.core import Zone, LevelBand
from btc_confluence.evaluation import lookahead_check


class PassThroughReviewer:
    name = 'pass'
    def review(self, candidate, context):
        assert context['recent_bars'].index[-1].isoformat() == candidate['time']
        return {'approve': True, 'reason': 'test'}


def fixture(n=400):
    with open('config.yaml') as f:
        cfg = yaml.safe_load(f)
    idx = pd.date_range('2024-01-01', periods=n, freq='5min', tz='UTC')
    close = 100+np.sin(np.arange(n)/7)*4+np.sin(np.arange(n)/2)
    bars = pd.DataFrame({'open': close, 'high': close+1, 'low': close-1, 'close': close, 'volume': 10.}, index=idx)
    return cfg, bars


def controlled():
    cfg, b = fixture(8)
    cfg['signals'].update(direction_rule='div_only', kdj_window_bars=6)
    z = Zone(95, 99, 97, ('vegas', 'fibonacci', 'volume_profile'), ('a', 'b'), 2, 1, 0)
    frame = pd.DataFrame({'k': [10, 30, 10, 30, 10, 30, 10, 30], 'd': 20., 'j': -1.,
                          'atr': 1., 'bull_age': 0., 'bear_age': np.nan, 'last_low': 94., 'last_high': 110.,
                          'ltf_1h': 'neutral', 'ltf_4h': 'neutral'}, index=b.index)
    f = Features(frame, [[z]]*8, [[z]]*8, [[]]*8, [[]]*8, features_key(cfg))
    return cfg, b, f


def test_no_duplicate_and_arbitration_and_vp():
    cfg, b, f = controlled()
    s = ConfluenceStrategy(cfg)
    assert len(s.generate_signals(b, {}, f)) == 1
    f.frame['ltf_1h'] = 'bear'
    assert s.generate_signals(b, {}, f).empty
    f.frame['ltf_1h'] = 'neutral'
    z = Zone(95, 99, 97, ('vegas', 'fibonacci'), ('a', 'b'), 2, 0, 0)
    f.touches_long = [[z]]*8
    assert s.generate_signals(b, {}, f).empty


def test_liquidation_only_adds_score():
    cfg, b, f = controlled()
    base = ConfluenceStrategy(cfg).generate_signals(b, {}, f)
    liq = LevelBand(96, 96, 96, 'liquidation', 'liq:long', 1, 'long_liq')
    f.liquidation = [[liq]]*8
    augmented = ConfluenceStrategy(cfg).generate_signals(b, {}, f)
    assert augmented.iloc[0].confidence == base.iloc[0].confidence+cfg['confluence']['weights']['liquidation']
    assert json.loads(base.iloc[0].detail)['zone_lo'] == json.loads(augmented.iloc[0].detail)['zone_lo']
    f.touches_long = [[]]*8
    assert ConfluenceStrategy(cfg).generate_signals(b, {}, f).empty


def test_review_cache_and_rejection():
    cfg, b, f = controlled()
    class Cache(dict):
        def put(self, key, value): self[key] = value
    cache = Cache()
    assert len(ConfluenceStrategy(cfg, [PassThroughReviewer()], cache).generate_signals(b, {}, f)) == 1
    class Reject:
        name = 'reject'
        def review(self, candidate, context): return {'approve': False, 'reason': 'test rejection'}
    s = ConfluenceStrategy(cfg, [Reject()], cache)
    assert s.generate_signals(b, {}, f).empty
    assert len(s.rejected) == 1
    assert len(cache) == 2
    class CachedReject(Reject):
        def review(self, candidate, context): raise AssertionError('must reuse cache')
    assert ConfluenceStrategy(cfg, [CachedReject()], cache).generate_signals(b, {}, f).empty


def test_feature_key_and_causality():
    cfg, b = fixture()
    other = deepcopy(cfg)
    other['signals'].update(direction_rule='div_only', kdj_window_bars=12)
    other['risk'].update(tp_r=3, take_profit='next_zone')
    other['indicators']['divergence']['validity_bars'] = 96
    other['timeframes']['long_tf'] = 'both'
    assert features_key(cfg) == features_key(other)
    other['confluence']['pivot_config'] = 'B'
    assert features_key(cfg) != features_key(other)
    s = ConfluenceStrategy(cfg)
    assert lookahead_check(s, b, {}, [100, 201, 350]) == []
    f = s.precompute(b, {})
    assert {'ltf_1h', 'ltf_4h'} <= set(f.frame.columns)
    for k in (100, 201, 350):
        prefix = s.precompute(b.iloc[:k], {})
        pd.testing.assert_frame_equal(prefix.frame, f.frame.iloc[:k])
        assert prefix.zones == f.zones[:k]


def test_nonempty_signal_prefix_causality():
    cfg, b = fixture(1000)
    cfg['confluence'].update(min_core_hits=1, require_volume_profile_confirm=False)
    cfg['indicators']['kdj']['oversold_k'] = 100
    cfg['signals'].update(direction_rule='div_or_dif_pos', kdj_window_bars=12)
    s = ConfluenceStrategy(cfg)
    assert not s.generate_signals(b, {}).empty
    assert lookahead_check(s, b, {}, [300, 600, 900]) == []


def test_zone_geometry_configuration_changes_features():
    cfg, bars = fixture()
    for key, value in [('max_zone_width_pct', .001), ('vegas_zone_bands', ['ema_slow'])]:
        other = deepcopy(cfg)
        other['confluence'][key] = value
        assert features_key(other) != features_key(cfg)
    cfg['confluence'].update(max_zone_width_pct=.001, min_core_hits=1,
                             core_layers=['vegas'], vegas_zone_bands=['ema_slow'])
    features = ConfluenceStrategy(cfg).precompute(bars, {})
    assert any(features.zones)
    for zones in features.zones:
        for z in zones:
            assert z.lo == z.hi
            assert 'vegas:ema_slow' in z.labels
            assert 'vegas:ema_fast' not in z.labels
            assert 'vegas:tunnel' not in z.labels


@pytest.mark.parametrize('side', ['long', 'short'])
def test_touch_tolerance_is_separate_from_zone_tolerance(monkeypatch, side):
    cfg, bars = fixture()
    cfg['confluence'].update(zone_tolerance_pct=.003, touch_tolerance_pct=0.)
    z = Zone(99., 100., 99.5, ('vegas', 'fibonacci'), ('a', 'b'), 2, 0, 0)
    monkeypatch.setattr('btc_confluence.strategies.build_zones', lambda *args, **kwargs: [z])
    if side == 'long':
        bars.loc[bars.index[-1], ['open', 'high', 'low', 'close']] = [100.2, 100.4, 100.1, 100.2]
    else:
        bars.loc[bars.index[-1], ['open', 'high', 'low', 'close']] = [98.8, 98.9, 98.6, 98.8]

    def touches(config):
        features = ConfluenceStrategy(config).precompute(bars, {})
        assert features.zones == [[z]] * len(bars)
        return getattr(features, 'touches_' + side)[-1]

    assert touches(cfg) == []
    relaxed = deepcopy(cfg)
    relaxed['confluence']['touch_tolerance_pct'] = .003
    assert features_key(relaxed) != features_key(cfg)
    assert touches(relaxed) == [z]
    del relaxed['confluence']['touch_tolerance_pct']
    assert touches(relaxed) == [z]
