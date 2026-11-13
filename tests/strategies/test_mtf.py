from copy import deepcopy
import json
import numpy as np
import pandas as pd
import pytest
import yaml
from btc_confluence.strategies import MTFConfluenceStrategy
from btc_confluence.core import LevelBand, Zone, resample_closed, align_htf_to_base
from btc_confluence.indicators import swing_points
from btc_confluence.confluence import build_zones
from btc_confluence.evaluation import lookahead_check


def fixture(n=4200):
    with open('config.yaml') as file:
        cfg = yaml.safe_load(file)
    cfg['indicators']['vegas'].update(ema_fast=3, ema_slow=5, ema_filter=8)
    cfg['indicators']['macd'].update(fast=3, slow=6, signal=2)
    cfg['indicators']['divergence']['swing_n'] = 1
    cfg['mtf']['swing_n'] = {'1h': 1, '4h': 1, '1d': 1}
    cfg['mtf']['vp_lookback_bars'] = {'1h': 8, '4h': 8, '1d': 8}
    cfg['confluence'].update(min_core_hits=1, require_volume_profile_confirm=False)
    cfg['indicators']['kdj']['oversold_k'] = 100
    cfg['mtf'].update(direction_rule='div_or_dif_pos', kdj_window_bars=12)
    cfg['liquidation']['enabled'] = False
    idx = pd.date_range('2024-01-01', periods=n, freq='15min', tz='UTC')
    x = np.arange(n)
    close = 100+5*np.sin(x/37)+2*np.sin(x/7)+.0005*x
    bars = pd.DataFrame({'open': close, 'high': close+.8, 'low': close-.8,
                         'close': close, 'volume': 10.}, index=idx)
    return cfg, bars


def test_prefix_and_lookahead():
    cfg, bars = fixture()  # > 43 days
    strategy = MTFConfluenceStrategy(cfg)
    aux = {'timeframe': '15m'}
    assert not strategy.generate_signals(bars, aux).empty
    assert lookahead_check(strategy, bars, aux, [1600, 3001, 4193]) == []
    full = strategy.precompute(bars, aux)
    for k in (1600, 3001, 4193):
        prefix = strategy.precompute(bars.iloc[:k], aux)
        pd.testing.assert_frame_equal(prefix.frame, full.frame.iloc[:k])
        assert prefix.zones == full.zones[:k]
        assert prefix.touches_long == full.touches_long[:k]


def test_htf_pivot_confirmation():
    cfg, bars = fixture(1600)
    cfg['pivots'] = {'method': 'fractal', 'fractal_n': {'4h': 2}}
    cfg['ranges']['enabled'] = False
    cfg['mtf'].update(level_tfs=['4h'], level_layers_per_tf=['swing_pivot'], swing_n={'4h': 2})
    cfg['confluence'].update(pivot_config='A', max_zone_width_pct=.1)
    htf = resample_closed(bars, '4h', 900000)
    events = swing_points(htf.high, htf.low, 2)
    event = events.iloc[0]
    available = event.confirm_time+pd.Timedelta(hours=4)-pd.Timedelta(minutes=15)
    f = MTFConfluenceStrategy(cfg).precompute(bars, {'timeframe': '15m'})
    pos = bars.index.get_loc(available)
    assert all(not zones for zones in f.zones[:pos])
    assert f.zones[pos]
    assert all(label.startswith('4h:A:') for z in f.zones[pos] for label in z.labels)


@pytest.mark.parametrize('tf', ['4h', '1d'])
def test_no_forming_bars(tf):
    cfg, bars = fixture(550)
    cfg['ranges']['enabled'] = False
    cfg['mtf'].update(level_tfs=[tf], level_layers_per_tf=['vegas'], direction_tf=tf)
    cfg['confluence']['pivot_config'] = 'A'
    s = MTFConfluenceStrategy(cfg)
    f = s.precompute(bars, {})
    htf = resample_closed(bars, tf, 900000)
    expected = align_htf_to_base(pd.DataFrame({'direction_close': htf.close}), bars.index, tf, 900000)
    pd.testing.assert_series_equal(f.frame.direction_close, expected.direction_close)
    count = int(pd.Timedelta(tf)/pd.Timedelta(minutes=15))
    assert all(not z for z in f.zones[:count-1])
    first = f.zones[count-1]
    assert first
    assert f.zones[count] is first  # reuse geometry until the next source close
    altered = bars.copy()
    start = (len(bars)//count)*count
    altered.iloc[start:, altered.columns.get_indexer(['open', 'high', 'low', 'close'])] *= 1.2
    changed = s.precompute(altered, {})
    pd.testing.assert_frame_equal(f.frame.drop(columns=['k','d','j','atr','last_low','last_high','small_low','small_high','small_shift_low','small_shift_high']),
                                  changed.frame.drop(columns=['k','d','j','atr','last_low','last_high','small_low','small_high','small_shift_low','small_shift_high']))
    assert f.zones == changed.zones


def test_tf_scores_and_distinct_layers():
    bands = [LevelBand(100, 100, 100, 'vegas', tf+':vegas:ema_fast', tf=tf) for tf in ('1h','4h','1d')]
    kwargs = dict(core_layers=['vegas'], confirm_layers=[], weights={'vegas': 2.})
    old = build_zones(bands, **kwargs)[0]
    new = build_zones(bands, **kwargs, tf_weights={'1h': 1., '4h': 1.5, '1d': 2.})[0]
    assert old.score == 2 and new.score == 4 and new.core_hits == 1
    cfg, bars = fixture(800)
    f = MTFConfluenceStrategy(cfg).precompute(bars, {})
    assert any(f.zones)
    assert all(label.split(':')[0] in {'1h', '4h', '1d'} for zs in f.zones for z in zs for label in z.labels)


def controlled():
    cfg, bars = fixture(300)
    cfg['mtf'].update(direction_rule='div_only', arbitration_tfs=[])
    s = MTFConfluenceStrategy(cfg)
    f = s.precompute(bars, {})
    f.frame['bull_age'] = 0.
    f.frame['last_low'] = 40.
    f.frame['k'] = np.tile([10., 30.], len(bars)//2)
    f.frame['d'], f.frame['j'], f.frame['atr'] = 20., -1., 1.
    z = Zone(95., 99., 97., ('vegas', 'fibonacci'),
             ('4h:vegas:ema_fast', '1d:fib:0.618'), 2, 0, 0.)
    f.touches_long = [[z]]*len(bars)
    f.touches_short = [[]]*len(bars)
    return cfg, bars, f


def test_episodes_arbitration_weight_reuse_and_review():
    cfg, bars, f = controlled()
    out = MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f)
    assert len(out) == 1 and out.index.is_unique
    detail = json.loads(out.iloc[0].detail)
    assert detail['tfs'] == ['1d','4h']
    assert detail['sub_scores']['vegas'] == 1.5
    assert detail['sub_scores']['fibonacci'] == 2.
    # Adding a new arbitration TF reuses features, and a closed bearish day blocks.
    cfg['mtf']['arbitration_tfs'] = ['1d']
    bars.loc[:, ['open','high','low','close']] -= np.arange(len(bars))[:, None]*.1
    # No touches before the second day; it is strictly below the daily tunnel.
    f.touches_long[:192] = [[] for _ in range(192)]
    s = MTFConfluenceStrategy(cfg)
    assert s.generate_signals(bars, {}, f).empty
    assert (s.debug['ltf_1d'].iloc[192:] == 'bear').all()
    cfg['mtf']['arbitration_tfs'] = []
    assert not MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f).empty
    class Reject:
        name = 'reject'
        def review(self, candidate, context):
            assert context['recent_bars'].index[-1].isoformat() == candidate['time']
            return {'approve': False, 'reason': 'test'}
    s = MTFConfluenceStrategy(cfg, [Reject()])
    assert s.generate_signals(bars, {}, f).empty
    assert len(s.rejected) == 1


def test_feature_keys():
    cfg, bars = fixture(30)
    key = MTFConfluenceStrategy.features_key(cfg)
    other = deepcopy(cfg)
    other['mtf'].update(divergence_validity_bars=12, direction_rule='div_only',
                         arbitration_tfs=['1d','4h','1h'], kdj_window_bars=0,
                         level_tf_weights={'1d': 4.})
    other['risk']['take_profit'] = 'next_zone'
    assert MTFConfluenceStrategy.features_key(other) == key
    for name, value in [('entry_tf', '1h'), ('level_tfs', ['1d']), ('direction_tf', '1d'),
                        ('swing_n', {'1d': 5}), ('vp_lookback_bars', {'1d': 10}),
                        ('level_layers_per_tf', ['vegas'])]:
        other = deepcopy(cfg)
        other['mtf'][name] = value
        assert MTFConfluenceStrategy.features_key(other) != key
    with pytest.raises(ValueError, match='entry_tf'):
        MTFConfluenceStrategy(cfg).precompute(bars, {'timeframe': '5m'})


def test_dow_direction_alignment_prefix_and_cache():
    from copy import deepcopy
    from btc_confluence.indicators import dow_trend
    from btc_confluence.core import align_htf_to_base
    cfg, bars = fixture(1600)
    cfg['pivots']['dow']['base_atr_mult'] = 1.
    old = deepcopy(cfg)
    cfg['mtf']['direction_rule'] = 'dow'
    strategy = MTFConfluenceStrategy(cfg)
    f = strategy.precompute(bars, {})
    assert strategy.features_key(cfg) != strategy.features_key(old)
    h = resample_closed(bars, cfg['mtf']['direction_tf'], 900000)
    dcfg = dict(cfg['pivots']['dow'], atr_n=cfg['pivots']['zigzag']['atr_n'])
    expected = align_htf_to_base(dow_trend(h, cfg_dow=dcfg).to_frame(), bars.index, cfg['mtf']['direction_tf'], 900000)
    pd.testing.assert_series_equal(f.frame.dow_trend, expected.dow_trend)
    prefix = strategy.precompute(bars.iloc[:1231], {})
    pd.testing.assert_frame_equal(prefix.frame, f.frame.iloc[:1231])
    strategy.generate_signals(bars, {}, features=f)
    occurrences = strategy.pattern_events(bars, {}, features=f)
    if len(occurrences):
        for row in occurrences.itertuples():
            assert row.direction_ok == (f.frame.loc[row.time, 'dow_trend'] == row.side)


@pytest.mark.parametrize('side', [1, -1])
@pytest.mark.parametrize('level', [.786, 1.2])
def test_fib_exits_farther_stop_and_one_r(side, level):
    cfg, bars, f = controlled()
    cfg['risk'].update(stop_mode='fib_retracement', fib_stop_level=level,
                       take_profit='fib_extension', fib_tp_levels=[1.1, 2., 3.])
    cfg['signals']['enable_short'] = side == -1
    cfg['signals']['enable_long'] = side == 1
    if side == -1:
        f.touches_short, f.touches_long = f.touches_long, f.touches_short
        f.frame['bear_age'] = 0.
        f.frame['k'] = np.tile([90., 70.], len(bars)//2)
        f.frame['d'] = 80.
    tf = max(cfg['mtf']['level_tfs'], key=lambda tf: cfg['mtf']['level_tf_weights'].get(tf, 1.))
    prefix = 'swing_'+tf+('_up_' if side == 1 else '_down_')
    f.frame[prefix+'low'], f.frame[prefix+'high'] = 80., 120.
    out = MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f)
    assert len(out) == 1
    row = out.iloc[0]
    retrace = 80+(1-level)*40 if side == 1 else 120-(1-level)*40
    expected = (min(80, retrace) if side == 1 else max(120, retrace))-side*cfg['risk']['stop_atr_mult']
    assert row.stop == pytest.approx(expected)
    targets = [80+e*40 if side == 1 else 120-e*40 for e in cfg['risk']['fib_tp_levels']]
    eligible = [x for x in targets if side*(x-row.ref_price) >= side*(row.ref_price-row.stop)]
    assert row.take_profit == pytest.approx(min(eligible, key=lambda x: side*(x-row.ref_price)))
    detail = json.loads(row.detail)
    assert detail['stop_method'] == 'fib_retracement'
    assert detail['tp_method'] == 'fib_extension'
    assert MTFConfluenceStrategy.features_key(cfg) == f.key


def test_fib_exit_missing_swing_and_no_eligible_extension():
    cfg, bars, f = controlled()
    cfg['risk'].update(stop_mode='fib_retracement', take_profit='fib_extension')
    for col in f.frame.columns:
        if col.startswith('swing_'):
            f.frame[col] = np.nan
    row = MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f).iloc[0]
    assert json.loads(row.detail)['stop_method'] == 'zone'
    assert json.loads(row.detail)['tp_method'] == 'next_zone_fallback_r'
    assert row.take_profit == pytest.approx(row.ref_price+cfg['risk']['next_zone_fallback_r']*(row.ref_price-row.stop))
    for tf in cfg['mtf']['level_tfs']:
        f.frame['swing_'+tf+'_up_low'] = 80.
        f.frame['swing_'+tf+'_up_high'] = 90.
    cfg['risk']['fib_tp_levels'] = [1.01]
    row = MTFConfluenceStrategy(cfg).generate_signals(bars, {}, f).iloc[0]
    assert json.loads(row.detail)['tp_method'] == 'next_zone_fallback_r'


def test_fib_preset_end_to_end_prefix_and_excluded_bands():
    cfg, bars = fixture(4200)
    for path, value in cfg['presets']['blogger_dow_vegas_fib'].items():
        section, key = path.split('.')
        cfg[section][key] = value
    strategy = MTFConfluenceStrategy(cfg)
    f = strategy.precompute(bars, {})
    assert all(b.layer != 'fibonacci' for bands in f.bands for b in bands)
    out = strategy.generate_signals(bars, {}, f)
    assert not out.empty
    assert list(out.columns) == ['side', 'ref_price', 'stop', 'take_profit', 'confidence', 'layers', 'detail']
    for k in (1600, 3001, 4193):
        prefix = strategy.precompute(bars.iloc[:k], {})
        pd.testing.assert_frame_equal(prefix.frame, f.frame.iloc[:k])
        expected = out.loc[out.index < bars.index[k]]
        pd.testing.assert_frame_equal(strategy.generate_signals(bars.iloc[:k], {}, prefix), expected,
                                      check_freq=False, check_dtype=False)


def test_completed_swings_only_adjacent_confirmed_pairs():
    from btc_confluence.strategies.mtf import completed_swings
    index = pd.date_range('2024-01-01', periods=8, freq='h', tz='UTC')
    events = pd.DataFrame(dict(kind=['low', 'low', 'high', 'low'],
                               price=[70., 80., 120., 90.],
                               pivot_pos=[0, 1, 3, 5], confirm_pos=[1, 2, 4, 7]))
    swings = completed_swings(events, index)
    assert swings.iloc[:4].isna().all().all()
    assert swings.iloc[4].up_low == 80.
    assert swings.iloc[4].up_high == 120.
    assert np.isnan(swings.iloc[6].down_low)
    assert swings.iloc[7].down_low == 90.
    assert swings.iloc[7].down_high == 120.
