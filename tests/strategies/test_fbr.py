import numpy as np
import pandas as pd
import pytest
from btc_confluence.core.config import load_config
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy
from btc_confluence.backtest import run_backtest


def setup(side=1):
    c = load_config()['false_breakdown_reclaim']
    idx = pd.date_range('2024-01-01', periods=6, freq='15min', tz='UTC')
    close = np.array([102, 98, 97, 102, 104, 105.])
    if side == -1:
        close = 200-close
    b = pd.DataFrame(dict(open=close, close=close, high=close+1, low=close-1, volume=1.), index=idx)
    prices = [100, 110, 120] if side == 1 else [100, 90, 80]
    levels = [(idx[0], p, '4h', 80.) for p in prices]
    return c, b, (levels, pd.Series(side, index=idx))


@pytest.mark.parametrize('side', [1, -1])
def test_reclaim_mirror_next_open(side):
    c, b, f = setup(side)
    s = FalseBreakdownReclaimStrategy(c).generate_signals(b, features=f)
    assert list(s.index) == [b.index[3]]
    assert s.iloc[0].side == side
    assert s.iloc[0].stop == pytest.approx(96*(1-.0005) if side == 1 else 104*(1+.0005))
    assert s.iloc[0].runner_target == (120 if side == 1 else 80)
    risk = dict(initial_capital=1000., fee_rate=.001, slippage_rate=.0005, sizing='risk_pct', risk_pct=.01)
    t = run_backtest(b, s, risk).trades.iloc[0]
    assert t.entry_time == b.index[4]
    assert t.entry == pytest.approx(b.open.iloc[4]*(1+side*.0005))


def test_guards_and_consumption():
    c, b, f = setup()
    for updates in [dict(min_stop_pct=.1), dict(direction_filter=True), dict(min_quality=90), dict(reclaim_bars=1)]:
        trend = (f[0], -f[1]) if 'direction_filter' in updates else f
        assert FalseBreakdownReclaimStrategy(dict(c, **updates)).generate_signals(b, features=trend).empty
    assert FalseBreakdownReclaimStrategy(c).generate_signals(b, features=(f[0][:2], f[1])).empty


def test_wick_alone_does_not_break():
    c, b, f = setup()
    b['close'] = 102.
    assert FalseBreakdownReclaimStrategy(c).generate_signals(b, features=f).empty


def test_prefix_invariance():
    c = load_config()['false_breakdown_reclaim']
    idx = pd.date_range('2023-01-01', periods=10000, freq='15min', tz='UTC')
    price = 100*np.exp(np.cumsum(np.random.default_rng(42).normal(0, .005, len(idx))))
    b = pd.DataFrame(dict(open=price, high=price*1.002, low=price*.998, close=price, volume=1.), index=idx)
    strategy = FalseBreakdownReclaimStrategy(c)
    full = strategy.generate_signals(b)
    assert len(full) > 0
    for n in (1703, 2801):
        prefix = strategy.generate_signals(b.iloc[:n])
        pd.testing.assert_frame_equal(prefix, full.loc[full.index < idx[n]], check_freq=False)


def test_entry_timeframe_constraints():
    c = load_config()['false_breakdown_reclaim']
    with pytest.raises(ValueError, match='entry_tf'):
        FalseBreakdownReclaimStrategy(dict(c, entry_tf='5m'))
    with pytest.raises(ValueError, match='shorter'):
        FalseBreakdownReclaimStrategy(dict(c, entry_tf='4h'))


@pytest.mark.parametrize('side', [1, -1])
def test_v2_valid_zone_reclaim_mirror(side):
    from btc_confluence.levels.key_levels_v2 import KeyZone
    c, b, f = setup(side)
    c = dict(c, level_generator='v2')
    zones = tuple(KeyZone(i, e[1], e[1], side, 2) for i, e in enumerate(f[0]))
    features = ([(b.index[0], zones)], f[1])
    signals = FalseBreakdownReclaimStrategy(c).generate_signals(b, features=features)
    assert list(signals.index) == [b.index[3]]
    assert signals.iloc[0].take_profit == (110 if side == 1 else 90)
    assert signals.iloc[0].stop == pytest.approx(96*.9995 if side == 1 else 104*1.0005)
