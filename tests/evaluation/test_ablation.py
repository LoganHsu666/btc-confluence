from copy import deepcopy
import json
import numpy as np
from tests.strategies.test_mtf import fixture
from btc_confluence.strategies import MTFConfluenceStrategy
from btc_confluence.evaluation import ablation_study


def test_ablation_seed_cap_one_precompute_and_json():
    cfg, bars = fixture(650)
    cfg['ablation'].update(max_combos=120, level_sources=['vegas', 'volume_profile', 'trendline'])
    class Count(MTFConfluenceStrategy):
        calls = 0
        def precompute(self, bars, aux):
            Count.calls += 1
            return super().precompute(bars, aux)
    original = deepcopy(cfg)
    args = (bars, {}, cfg, bars.index[50], bars.index[-1], Count)
    a = ablation_study(*args)
    assert Count.calls == 1
    assert a == ablation_study(*args)
    assert cfg == original
    json.dumps(a, allow_nan=False)
    assert {'full', 'single_level', 'single_timing', 'single_direction', 'leave_one_out', 'level_timing', 'level_level', 'timing_direction'} == {r['group'] for r in a['rows']}
    assert a['bonferroni_z_threshold'] > 1.96
    full = MTFConfluenceStrategy(cfg).generate_signals(bars.iloc[:-1], {})
    assert a['rows'][0]['n'] <= len(full.loc[full.index >= bars.index[50]])
    cfg['ablation']['max_combos'] = 4
    capped = ablation_study(*args)
    assert capped['n_variants_tested'] == 4
    assert capped['rows'] == a['rows'][:4]


def test_trendline_feature_key_and_core_prefix():
    cfg, bars = fixture(1800)
    cfg['ranges']['enabled'] = False
    cfg['mtf'].update(level_tfs=['1h'], level_layers_per_tf=['trendline'])
    cfg['confluence']['pivot_config'] = 'A'
    cfg['trendline']['slope_max_atr_per_bar'] = 2.
    s = MTFConfluenceStrategy(cfg)
    full = s.precompute(bars, {})
    assert any(full.zones)
    assert all(z.layers == ('trendline',) for zs in full.zones for z in zs)
    prefix = s.precompute(bars.iloc[:1301], {})
    assert prefix.zones == full.zones[:1301]
    other = deepcopy(cfg)
    other['trendline']['band_half_width_atr'] *= 2
    assert s.features_key(cfg) != s.features_key(other)
    other['trendline']['enabled'] = False
    assert not any(MTFConfluenceStrategy(other).precompute(bars, {}).zones)


def test_next_open_same_bar_tie_and_end_window():
    import pandas as pd
    cfg, bars = fixture(100)
    bars.loc[:, 'open'] = 100.
    bars.loc[:, 'close'] = 100.
    bars.loc[:, 'high'] = 101.
    bars.loc[:, 'low'] = 99.
    cfg['ablation']['max_combos'] = 1
    cfg['event_study'].update(max_bars=2, horizons_bars=[1])
    class EveryBar(MTFConfluenceStrategy):
        def precompute(self, bars, aux):
            f = super().precompute(bars, aux)
            f.frame['atr'] = 1.
            return f
        def generate_signals(self, bars, aux, features=None):
            return pd.DataFrame({'side': 1}, index=bars.index)
    out = ablation_study(bars, {}, cfg, bars.index[10], bars.index[80], EveryBar)
    row = out['rows'][0]
    assert row['n'] == 69  # trigger 79 has no next open before end
    assert row['p_win'] == 0.
    assert row['mean_fwd_returns_pct'] == {'1': 0.}
    assert row['z'] is None
    # +1R lies at exactly one ATR; a larger multiplier produces unresolved losses
    # in complete windows, and excludes the final incomplete unresolved event.
    cfg['event_study']['r_mult'] = 2.
    row = ablation_study(bars, {}, cfg, bars.index[10], bars.index[80], EveryBar)['rows'][0]
    assert row['n'] == 68 and row['censored'] == 1


def test_leave_out_only_timing_relaxes_gate():
    from tests.strategies.test_mtf import controlled
    cfg, bars, f = controlled()
    f.frame['k'], f.frame['d'] = 50., 20.
    assert MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f).empty
    cfg['_ablation_drop_timing'] = ['kdj']
    assert not MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f).empty


def test_full_row_reuses_exact_production_geometry():
    import pandas as pd
    cfg, bars = fixture(1800)
    cfg['confluence']['pivot_config'] = 'A'
    cfg['mtf']['level_layers_per_tf'] = ['vegas', 'trendline']
    cfg['trendline']['enabled'] = False
    cfg['ablation']['max_combos'] = 1
    expected = MTFConfluenceStrategy(cfg).generate_signals(bars, {})
    assert not expected.empty
    class Audit(MTFConfluenceStrategy):
        def generate_signals(self, bars, aux, features=None):
            actual = super().generate_signals(bars, aux, features)
            pd.testing.assert_frame_equal(actual, expected)
            return actual
    ablation_study(bars, {}, cfg, bars.index[0], bars.index[-1]+pd.Timedelta(minutes=15), Audit)
