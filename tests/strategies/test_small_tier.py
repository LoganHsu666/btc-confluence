from copy import deepcopy
import json

import pandas as pd
import pytest

from btc_confluence.strategies import MTFConfluenceStrategy
from btc_confluence.strategies.mtf import small_structure_frame
from tests.strategies.test_mtf import controlled, fixture


@pytest.mark.parametrize('kind', ['small_reclaim', 'small_break', 'structure_shift'])
def test_small_requires_big_touch_and_window(kind):
    cfg, bars, f = controlled()
    cfg['tiers']['small']['triggers'] = [kind]
    cfg['timing']['mode'] = 'small_structure'
    cfg['mtf']['kdj_window_bars'] = 2
    z = f.touches_long[0][0]
    bars.loc[:, 'close'] = 100.
    bars.iloc[4, bars.columns.get_loc('close')] = 98.
    bars.iloc[5:, bars.columns.get_loc('close')] = 102.
    f.frame['small_low'] = 99.
    f.frame['small_high'] = 101.
    f.frame['small_shift_low'] = 1.
    f.frame['small_shift_high'] = 0.
    f.touches_long = [[] for _ in range(len(bars))]
    strategy = MTFConfluenceStrategy(cfg)
    assert strategy._small_events(bars, f, f.frame) == []
    f.touches_long[2] = [z]  # expired at bar 5
    assert strategy._small_events(bars, f, f.frame) == []
    f.touches_long[3] = [z]
    events = strategy._small_events(bars, f, f.frame)
    assert len(events) == 1 and events[0]['pos'] == 5
    signals = strategy.generate_signals(bars, {}, f)
    assert len(signals) == 1
    assert signals.index.is_unique
    assert json.loads(signals.iloc[0].detail)['timing'] == kind
    assert 'timing:'+kind in signals.iloc[0].layers
    assert signals.iloc[0].stop <= z.lo-cfg['risk']['stop_atr_mult']
    f.frame['bull_age'] = float('inf')
    assert strategy.generate_signals(bars, {}, f).empty


def test_small_pivots_prefix_and_signal_only_cache():
    cfg, bars = fixture(700)
    full = small_structure_frame(bars, cfg)
    assert full.small_low.notna().any() and full.small_high.notna().any()
    for n in (93, 231, 599):
        pd.testing.assert_frame_equal(small_structure_frame(bars.iloc[:n], cfg), full.iloc[:n])
    key = MTFConfluenceStrategy.features_key(cfg)
    other = deepcopy(cfg)
    other['tiers']['small'].update(enabled=False, triggers=['small_break'], must_be_inside_big_zone=False)
    other['timing']['mode'] = 'kdj_or_small'
    assert MTFConfluenceStrategy.features_key(other) == key
    other['tiers']['small']['zigzag_atr_mult'] = 3.5
    assert MTFConfluenceStrategy.features_key(other) != key
    a = MTFConfluenceStrategy(cfg).precompute(bars, {})
    b = MTFConfluenceStrategy(other).precompute(bars, {})
    assert a.zones == b.zones and a.bands == b.bands


@pytest.mark.parametrize('mode', ['small_structure', 'kdj_or_small'])
def test_small_signal_prefix_and_no_duplicate_episode(mode):
    cfg, bars, f = controlled()
    cfg['timing']['mode'] = mode
    cfg['tiers']['small']['triggers'] = ['small_break', 'structure_shift']
    bars.loc[:, 'close'] = [100. if i % 2 == 0 else 102. for i in range(len(bars))]
    f.frame['small_low'] = 99.
    f.frame['small_high'] = 101.
    f.frame['small_shift_low'] = 1.
    f.frame['small_shift_high'] = 0.
    s = MTFConfluenceStrategy(cfg)
    signals = s.generate_signals(bars, {}, f)
    assert len(signals) == 1 and signals.index.is_unique
    for n in (3, 81, 199):
        prefix = deepcopy(f)
        prefix.frame = f.frame.iloc[:n]
        for name in ('zones', 'touches_long', 'touches_short', 'liquidation'):
            setattr(prefix, name, getattr(f, name)[:n])
        pd.testing.assert_frame_equal(s.generate_signals(bars.iloc[:n], {}, prefix),
                                      signals.loc[signals.index < bars.index[n]])
    cfg['tiers']['small']['enabled'] = False
    assert MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f).empty


@pytest.mark.parametrize('mode', ['small_structure', 'kdj_or_small'])
def test_small_real_pipeline_prefix(mode):
    from btc_confluence.evaluation import lookahead_check
    cfg, bars = fixture(1600)
    cfg['timing']['mode'] = mode
    assert lookahead_check(MTFConfluenceStrategy(cfg), bars, {}, [703, 1231, 1593]) == []
