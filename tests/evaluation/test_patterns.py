import json
import pandas as pd
from btc_confluence.evaluation import pattern_event_study
from btc_confluence.strategies import MTFConfluenceStrategy
from tests.strategies.test_patterns import sequence


def test_hand_built_and_seed():
    cfg, bars, f = sequence()
    cfg['event_study'].update(horizons_bars=[1, 2], max_bars=2, random_baseline_samples=20, seed=7)
    bars.loc[:, 'open'] = 100.
    bars.loc[:, 'high'] = 102.
    bars.loc[:, 'low'] = 98.
    events = pd.DataFrame([dict(time=bars.index[1], type='spring', side=1, zone_lo=99., zone_hi=102., direction_ok=True, ltf_blocked=False, atr=1.)])
    events.attrs.update(atr=[1.]*len(bars), zone_touch_positions=[1, 2, 3])
    result = pattern_event_study(bars, events, cfg)
    assert result == pattern_event_study(bars, events, cfg)
    json.dumps(result, allow_nan=False)
    a = result['events']['spring']['all']
    assert a['n'] == 1 and a['p_plus_1r_first'] == 0.
    assert a['forward_returns_pct']['1']['mean'] == 0.
    assert a['forward_returns_pct']['2']['mean'] == 1.0000000000000009
    assert result['random_baseline']['n'] == 20
    assert result['zone_touch_baseline']['n'] == 20


def test_features_and_events_agree():
    cfg, bars, f = sequence()
    a = pattern_event_study(bars, f, cfg)
    b = pattern_event_study(bars, MTFConfluenceStrategy(cfg).pattern_events(bars, {}, f), cfg)
    assert a == b
