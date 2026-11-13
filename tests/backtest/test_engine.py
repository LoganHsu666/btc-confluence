import json
import numpy as np
import pandas as pd
import pytest
from btc_confluence.backtest import run_backtest, compute_metrics


def fixture(n=5):
    idx = pd.date_range('2024-01-01', periods=n, freq='1h', tz='UTC')
    bars = pd.DataFrame(dict(open=100., high=101., low=99., close=100., volume=1.), index=idx)
    signals = pd.DataFrame([dict(side=1, ref_price=100., stop=90., take_profit=120., confidence=1., layers='x', detail='{}')], index=idx[:1])
    cfg = dict(initial_capital=1000., fee_rate=0., slippage_rate=0., sizing='risk_pct', risk_pct=.01)
    return bars, signals, cfg


def test_next_open_and_window():
    b, s, c = fixture()
    b.loc[b.index[1], 'open'] = 102
    r = run_backtest(b, s, c)
    assert r.trades.iloc[0].entry == 102
    assert r.trades.iloc[0].entry_time == b.index[1]
    assert r.trades.iloc[0].exit_reason == 'end_of_window'
    assert r.trades.iloc[0].bars_held == 4
    json.dumps(r.to_dict(), allow_nan=False)
    assert run_backtest(b, s, c, start=b.index[1]).trades.empty


def test_fees_slippage_and_stop_first():
    b, s, c = fixture()
    c.update(fee_rate=.001, slippage_rate=.01)
    b.loc[b.index[1], ['low', 'high']] = [80, 130]
    t = run_backtest(b, s, c).trades.iloc[0]
    assert t.entry == 101
    assert t.exit == pytest.approx(89.1)
    assert t.exit_reason == 'stop'
    assert t.fees == pytest.approx(t.qty*(101+89.1)*.001)
    assert t.pnl == pytest.approx(t.qty*(89.1-101)-t.fees)


def test_gap_and_skip_and_single_position():
    b, s, c = fixture()
    s = pd.concat([s, s.set_axis(b.index[1:2])])
    b.loc[b.index[3], ['open', 'low']] = [80, 79]
    t = run_backtest(b, s, c).trades
    assert len(t) == 1
    assert t.iloc[0].exit == 80
    b.loc[b.index[1], 'open'] = 89
    assert run_backtest(b, s.iloc[:1], c).trades.empty
    b.loc[b.index[1], 'open'] = 121
    assert run_backtest(b, s.iloc[:1], c).trades.empty


def test_short_mirror_and_notional_cap():
    b, s, c = fixture()
    s.loc[:, ['side', 'stop', 'take_profit']] = [-1, 110., 80.]
    b.loc[b.index[1], ['low', 'high']] = [70, 120]
    t = run_backtest(b, s, c).trades.iloc[0]
    assert t.exit == 110 and t.pnl == -10
    c.update(sizing='full', fee_rate=.001)
    t = run_backtest(b, s, c).trades.iloc[0]
    assert t.qty*t.entry+t.qty*t.entry*c['fee_rate'] <= 1000+1e-9


def test_hand_metrics():
    eq = pd.Series([110., 99., 120.], index=pd.to_datetime(['2024-01-01', '2024-01-31', '2024-02-29'], utc=True))
    trades = pd.DataFrame({'pnl': [20., -10., 10.], 'r_multiple': [2., -1., 1.]})
    m = compute_metrics(trades, eq, 100.)
    assert m['trades'] == 3
    assert m['win_rate'] == pytest.approx(2/3)
    assert m['payoff_ratio'] == 1.5 and m['profit_factor'] == 3
    assert m['max_drawdown'] == pytest.approx(.1)
    assert m['total_return'] == pytest.approx(.2)
    assert m['monthly_returns'][0]['return'] == pytest.approx(-.01)
    assert m['monthly_returns'][1]['return'] == pytest.approx(120/99-1)
    json.dumps(m, allow_nan=False)
