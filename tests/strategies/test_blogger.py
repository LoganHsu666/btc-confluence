import pandas as pd
import numpy as np
from btc_confluence.core.config import load_config, override
from btc_confluence.strategies.blogger import funding_frame, source_frame
from btc_confluence.strategies.mtf import MTFConfluenceStrategy


def config():
    c = load_config()
    return override(c, c['presets']['yanchibit_rules'])


def test_funding_settlement_point_in_time():
    c = config()
    idx = pd.date_range('2024-01-01 07:59', periods=2, freq='min', tz='UTC')
    funding = pd.DataFrame({'funding_rate': [.0002]}, index=idx[1:])
    f = funding_frame(idx, c, {'funding': funding})
    assert np.isnan(f.iloc[0].funding_rate)
    assert f.iloc[1].funding_rate == .0002


def test_failed_breakout_and_source_prefix():
    c = config()
    c['ranges'].update(min_bars=3, max_width_atr=10.)
    idx = pd.date_range('2024-01-01', periods=40, freq='4h', tz='UTC')
    b = pd.DataFrame(dict(open=100., high=102., low=98., close=100., volume=1.), index=idx)
    b.loc[idx[25], 'high'] = 105
    f = source_frame(b, '4h', c)
    assert f.loc[idx[25], 'veto_event']
    pd.testing.assert_frame_equal(f.iloc[:30], source_frame(b.iloc[:30], '4h', c))


def test_preset_end_to_end_prefix():
    c = config()
    c['mtf'].update(entry_tf='1h', level_tfs=['4h'], arbitration_tfs=[], direction_tf='4h')
    c['tiers']['big']['tfs'] = ['4h']
    c['ranges'].update(tfs=['4h'], min_bars=3, max_width_atr=20.)
    c['blogger']['funding_filter']['enabled'] = False
    idx = pd.date_range('2024-01-01', periods=400, freq='h', tz='UTC')
    x = 100+np.sin(np.arange(400)/9)*4+np.arange(400)*.01
    b = pd.DataFrame(dict(open=x, high=x+1, low=x-1, close=x, volume=1.), index=idx)
    st = MTFConfluenceStrategy(c)
    full = st.generate_signals(b, {})
    prefix = st.generate_signals(b.iloc[:300], {})
    pd.testing.assert_frame_equal(full.loc[full.index < idx[300]], prefix)
    assert 'blogger_veto' in st.debug


def test_range_edge_macd_and_filters():
    from tests.strategies.test_mtf import controlled
    from btc_confluence.strategies.mtf import mtf_features_key
    from btc_confluence.core import Zone
    c, b, f = controlled()
    preset = config()
    c['blogger'] = preset['blogger']
    c['blogger']['funding_filter']['enabled'] = True
    c['mtf']['direction_rule'] = 'macd_zero_trendline'
    c['timing']['mode'] = 'blogger'
    c['tiers']['big']['tfs'] = ['4h']
    b.loc[:, 'close'] = 100.
    f.frame['4h_range_bottom'] = 99.
    f.frame['4h_range_top'] = 110.
    f.frame['4h_flip_top'] = np.nan
    f.frame['dif'] = 1.
    f.frame['trendline_broken'] = False
    f.frame['blogger_veto'] = False
    f.frame['funding_rate'] = 0.
    f.frame['funding_bonus'] = .5
    z = Zone(98., 100., 99., ('range',), ('4h:RANGE:bottom',), 1, 0, 1.)
    f.zones = [[z] for _ in range(len(b))]
    f.touches_long = [[z] for _ in range(len(b))]
    f.key = mtf_features_key(c)
    st = MTFConfluenceStrategy(c)
    signals = st.generate_signals(b, {}, f)
    assert len(signals) > 0
    import json
    assert json.loads(signals.iloc[0].detail)['timing'] == 'range_edge'
    assert 'no_reentry_zone_id' in signals
    for field, value in [('dif', -1.), ('trendline_broken', True), ('blogger_veto', True), ('funding_rate', .001)]:
        original = f.frame[field].copy()
        f.frame[field] = value
        assert st.generate_signals(b, {}, f).empty
        f.frame[field] = original
