from copy import deepcopy
import json
import pandas as pd
from tests.strategies.test_mtf import fixture
from btc_confluence.evaluation import level_method_comparison, select_level_method
from btc_confluence.strategies import MTFConfluenceStrategy


def test_comparison_deterministic_one_precompute_and_no_mutation(monkeypatch):
    cfg, bars = fixture(400)
    cfg['mtf'].update(level_tfs=['1h'], level_layers_per_tf=['swing_pivot', 'vegas'])
    cfg['level_quality'].update(touch_lookback_bars=24, reaction_max_bars=4)
    cfg['level_validation'].update(max_bars=4, random_levels_per_touch=1, quantiles=3)
    variants = [dict(name='fractal', **{'pivots.method': 'fractal', 'pivots.fractal_n': {'1h': 8}, 'ranges.enabled': False}),
                dict(name='zigzag', **{'pivots.method': 'zigzag', 'pivots.zigzag.atr_mult': 2., 'ranges.enabled': False}),
                dict(name='ranges', **{'pivots.method': 'zigzag', 'ranges.enabled': True}),
                dict(name='unsupported', **{'pivots.method': 'unknown'})]
    cfg['level_validation_grid']['variants'] = variants
    original = deepcopy(cfg)
    calls = []
    precompute = MTFConfluenceStrategy.precompute
    def counted(self, b, aux):
        calls.append(len(b))
        assert not self.cfg['liquidation']['enabled']
        return precompute(self, b, aux)
    monkeypatch.setattr(MTFConfluenceStrategy, 'precompute', counted)
    args = (bars, {}, cfg, bars.index[70], bars.index[-10])
    results = level_method_comparison(*args)
    assert calls == [390]*3
    assert results == level_method_comparison(*args)
    assert cfg == original
    json.dumps(results, allow_nan=False)
    assert results['unsupported']['status'] == 'unsupported'
    assert results['ranges']['n_touches'] > 0
    for r in list(results.values())[:3]:
        assert r['n_touches'] == r['support']['n_touches'] + r['resistance']['n_touches']
        assert len(r['quality_quantiles']) == 3
        assert r['hold_rate_minus_random'] == r['hold_rate']-r['random_baseline_hold_rate']
    selected = select_level_method(results)
    assert selected['hold_rate_minus_random'] == max(r['hold_rate_minus_random'] for r in list(results.values())[:3])
    # Tail prices beyond end cannot influence study or selected variant.
    altered = bars.copy()
    altered.iloc[-10:, altered.columns.get_indexer(['open', 'high', 'low', 'close'])] *= 2
    assert level_method_comparison(altered, {}, cfg, args[3], args[4]) == results
    assert select_level_method({}) is None


def test_mtf_range_core_independent_tf_and_pivot_cache():
    cfg, bars = fixture(500)
    cfg['mtf'].update(level_tfs=['4h'], level_layers_per_tf=['vegas'])
    cfg['ranges'].update(enabled=True, tfs=['1h'], min_bars=3, max_width_atr=4)
    strategy = MTFConfluenceStrategy(cfg)
    f = strategy.precompute(bars, {})
    assert any('range' in z.layers for zs in f.zones for z in zs)
    assert 'range' not in cfg['confluence']['core_layers']
    assert any(b.tf == '1h' and b.layer == 'range' for bs in f.bands for b in bs)
    prefix = strategy.precompute(bars.iloc[:377], {})
    assert prefix.zones == f.zones[:377]
    key = strategy.features_key(cfg)
    other = deepcopy(cfg)
    other['pivots']['zigzag']['atr_mult'] += 1
    assert key != strategy.features_key(other)
    other = deepcopy(cfg)
    other['ranges']['enabled'] = False
    assert key != strategy.features_key(other)


def test_chan_and_dow_validation_variants():
    cfg, bars = fixture(500)
    cfg['mtf'].update(level_tfs=['1h'], level_layers_per_tf=['swing_pivot', 'fibonacci', 'trendline'])
    cfg['pivots']['chan']['min_bars_between'] = 2
    variants = [dict(name=m, **{'pivots.method': m, 'ranges.enabled': False}) for m in ('chan_bi', 'dow')]
    variants.append(dict(name='chan_bi+ranges', **{'pivots.method': 'chan_bi', 'ranges.enabled': True}))
    results = level_method_comparison(bars, {}, cfg, bars.index[100], bars.index[-1], variants)
    assert all(r['status'] == 'ok' for r in results.values())
    json.dumps(results, allow_nan=False)
