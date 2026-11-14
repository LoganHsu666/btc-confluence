import json
import numpy as np
import pandas as pd
from btc_confluence.core import Zone
from btc_confluence.strategies import Features, MTFConfluenceStrategy
from tests.strategies.test_mtf import fixture


def sequence(closes=None):
    cfg, bars = fixture(8)
    cfg['signals']['enable_short'] = False  # This fixture isolates long patterns.
    cfg['mtf'].update(direction_rule='div_only', arbitration_tfs=[])
    cfg['timing'].update(mode='kdj_or_patterns')
    cfg['timing']['spring'].update(min_penetration_pct=.001, max_penetration_pct=.02, reclaim_within_bars=2)
    cfg['timing']['retest']['rebreak_within_bars'] = 3
    cfg['pattern_atr'].update(reclaim_within_bars=2, rebreak_within_bars=3)
    closes = closes or [100, 98, 100, 101, 103, 101, 103, 104]
    bars['close'] = closes
    bars['open'] = closes
    bars['low'] = np.array(closes)-.2
    bars['high'] = np.array(closes)+.2
    z = Zone(99., 102., 100.5, ('vegas',), ('4h:vegas:ema_fast',), 2, 0, 0.)
    frame = pd.DataFrame(dict(k=10., d=20., j=10., atr=1., bull_age=0., bear_age=100., last_low=np.nan, last_high=np.nan), index=bars.index)
    f = Features(frame, [[z] for _ in bars.index], [[z] for _ in bars.index], [[] for _ in bars.index], [[] for _ in bars.index], MTFConfluenceStrategy.features_key(cfg))
    return cfg, bars, f


def test_exact_events_stops_and_no_duplicates():
    cfg, bars, f = sequence()
    s = MTFConfluenceStrategy(cfg)
    events = s.pattern_events(bars, {}, f)
    assert list(events.type) == ['spring', 'retest']
    assert list(events.time) == [bars.index[2], bars.index[6]]
    out = s.generate_signals(bars, {}, f)
    assert list(out.index) == [bars.index[2], bars.index[6]]
    assert out.index.is_unique
    assert out.iloc[0].stop == bars.low.iloc[1]-cfg['risk']['stop_atr_mult']
    assert json.loads(out.iloc[0].detail)['timing'] == 'spring'
    for mode, count in [('kdj', 0), ('spring', 1), ('retest', 1), ('kdj_and_pattern', 0)]:
        cfg['timing']['mode'] = mode
        assert len(MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f)) == count


def test_reject_deep_late_and_prefix():
    for closes in ([100, 95, 100, 101, 101, 101, 101, 101], [100, 98, 98, 98, 100, 101, 101, 101]):
        cfg, bars, f = sequence(closes)
        assert MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).empty
    cfg, bars, f = sequence()
    strategy = MTFConfluenceStrategy(cfg)
    full = strategy.pattern_events(bars, {}, f)
    for n in range(1, len(bars)+1):
        prefix = Features(f.frame.iloc[:n], f.zones[:n], f.touches_long[:n], f.touches_short[:n], f.liquidation[:n], f.key)
        got = strategy.pattern_events(bars.iloc[:n], {}, prefix)
        pd.testing.assert_frame_equal(got, full[full.time <= bars.index[n-1]].reset_index(drop=True))
    cfg['timing']['spring']['max_penetration_pct'] = .1
    assert strategy.features_key(cfg) == f.key


def test_direction_vp_and_pair_order():
    cfg, bars, f = sequence()
    f.frame['bull_age'] = 1000.
    s = MTFConfluenceStrategy(cfg)
    assert not s.pattern_events(bars, {}, f).direction_ok.any()
    assert s.generate_signals(bars, {}, f).empty
    f.frame['bull_age'] = 0.
    cfg['timing']['mode'] = 'kdj_and_pattern'
    f.frame.loc[bars.index[3], 'k'] = 30.
    out = MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f)
    assert out.index[0] == bars.index[3]
    cfg['confluence']['require_volume_profile_confirm'] = True
    assert MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).empty


def test_mirror_disabled_patterns_and_frozen_geometry():
    cfg, bars, f = sequence()
    # Reflect all prices around 100: support spring becomes an upthrust.
    for col in ('open', 'close'):
        bars[col] = 200-bars[col]
    low, high = 200-bars.high, 200-bars.low
    bars['low'], bars['high'] = low, high
    z = Zone(98., 101., 99.5, ('vegas',), ('4h:vegas:ema_fast',), 2, 0, 0.)
    f.zones = [[z] for _ in bars.index]
    f.touches_short, f.touches_long = f.touches_long, f.touches_short
    f.frame['bear_age'] = 0.
    cfg['signals'].update(enable_long=False, enable_short=True)
    events = MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f)
    assert list(events[events.side == -1].type) == ['spring', 'retest']
    assert len(MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f)) == 2
    cfg['timing']['spring']['enabled'] = False
    assert list(MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).type) == ['retest']
    cfg['signals']['enable_short'] = False
    assert not (MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).side == -1).any()
    cfg, bars, f = sequence()
    # The starting support vanishes before reclaim; its original geometry survives.
    f.zones[2:] = [[] for _ in f.zones[2:]]
    events = MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f)
    assert list(events.type) == ['spring']
    assert events.iloc[0].zone_lo == 99.


def test_kdj_precedes_pattern_and_signal_prefix():
    cfg, bars, f = sequence()
    cfg['timing']['mode'] = 'kdj_and_pattern'
    f.frame.loc[bars.index[1], 'k'] = 30.
    strategy = MTFConfluenceStrategy(cfg)
    full = strategy.generate_signals(bars, {}, f)
    assert full.index[0] == bars.index[2]
    for n in range(1, len(bars)+1):
        prefix = Features(f.frame.iloc[:n], f.zones[:n], f.touches_long[:n], f.touches_short[:n], f.liquidation[:n], f.key)
        got = strategy.generate_signals(bars.iloc[:n], {}, prefix)
        pd.testing.assert_frame_equal(got, full.loc[full.index <= bars.index[n-1]], check_dtype=False, check_freq=False)


def test_atr_supersedes_percent_and_close_not_wick():
    cfg, bars, f = sequence([100, 98.9, 100, 101, 103.1, 101, 103, 104])
    assert MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).empty
    cfg, bars, f = sequence()
    cfg['timing']['spring'].update(min_penetration_pct=.5, max_penetration_pct=.6)
    cfg['timing']['retest']['min_breakout_pct'] = .5
    assert list(MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).type) == ['spring', 'retest']
    bars['close'] = bars['close'].astype(float)
    bars.loc[bars.index[1], 'close'] = 99.1
    bars.loc[bars.index[1], 'low'] = 95.
    assert 'spring' not in list(MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).type)


def test_quality_detail_and_filter():
    cfg, bars, f = sequence()
    strategy = MTFConfluenceStrategy(cfg)
    out = strategy.generate_signals(bars, {}, f)
    detail = json.loads(out.iloc[0].detail)
    assert 0 <= detail['quality'] <= 100
    assert len(detail['quality_components']) == 7
    cfg['level_quality']['min_quality_for_signal'] = 100
    assert MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f).empty


def test_atr_scale_and_legacy_fallback():
    cfg, bars, f = sequence()
    f.frame['atr'] = 10.
    assert MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).empty
    cfg.pop('pattern_atr')
    assert list(MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f).type) == ['spring', 'retest']
