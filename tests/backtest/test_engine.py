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


def test_breakeven_activates_next_bar():
    b, s, c = fixture()
    c['breakeven'] = dict(enabled=True, trigger_r=1., offset_r=0.)
    b.loc[b.index[1], ['high', 'low', 'close']] = [115, 95, 110]
    b.loc[b.index[2], ['low', 'close']] = [99, 100]
    t = run_backtest(b, s, c).trades.iloc[0]
    assert t.exit_time == b.index[2]
    assert t.exit == 100 and t.r_multiple == 0
    assert t.stop == 90


def test_partial_tp_runner_be_accounting():
    b, s, c = fixture()
    c.update(fee_rate=.001, slippage_rate=.001)
    c['partial_tp'] = dict(enabled=True, tp1_fraction=.75, runner_r=4.)
    c['breakeven'] = dict(enabled=False, offset_r=0.)
    b.loc[b.index[1], ['high', 'low']] = [125, 101]
    b.loc[b.index[2], 'low'] = 98
    t = run_backtest(b, s, c).trades.iloc[0]
    assert len(t.partial_exits) == 1
    assert t.partial_exits[0]['fraction'] == .75
    assert t.exit_reason == 'stop'
    expected = t.qty*(.75*(120*.999-t.entry)+.25*(t.exit-t.entry))
    assert t.pnl == pytest.approx(expected-t.fees)
    assert t.r_multiple == pytest.approx(t.pnl/(t.qty*(t.entry-90)))


def test_partial_runner_target_and_no_reentry():
    b, s, c = fixture(7)
    c['partial_tp'] = dict(enabled=True, tp1_fraction=.75, runner_r=4.)
    s['no_reentry_zone_id'] = 'big-zone'
    s = pd.concat([s, s.set_axis(b.index[3:4])])
    b.loc[b.index[1], ['high', 'low']] = [125, 101]
    b.loc[b.index[2], ['low', 'high']] = [101, 145]
    t = run_backtest(b, s, c).trades
    assert len(t) == 1
    assert t.iloc[0].r_multiple == 2.5
    assert t.iloc[0].exit_reason == 'take_profit'


def test_disabled_extensions_same_results():
    b, s, c = fixture()
    old = run_backtest(b, s, c)
    new = run_backtest(b, s, dict(c, partial_tp={'enabled': False}, breakeven={'enabled': False}))
    pd.testing.assert_frame_equal(old.trades, new.trades)
    pd.testing.assert_series_equal(old.equity, new.equity)


def test_default_fixture_matches_legacy_values():
    b, s, c = fixture()
    c.update(fee_rate=.001, slippage_rate=.001)
    b.loc[b.index[2], 'high'] = 125.
    t = run_backtest(b, s, c).trades.iloc[0]
    entry, exit_price = 100*1.001, 120*.999
    qty = 10/(entry-90)
    fees = qty*(entry+exit_price)*.001
    pnl = qty*(exit_price-entry)-qty*exit_price*.001-qty*entry*.001
    assert t.entry == entry and t.exit == exit_price
    assert t.qty == qty
    assert t.pnl == pnl
    assert t.r_multiple == pnl/(qty*(entry-90))


def test_partial_same_bar_runner_stop_conservative():
    b, s, c = fixture()
    c['partial_tp'] = dict(enabled=True, tp1_fraction=.75, runner_r=4.)
    b.loc[b.index[1], ['high', 'low']] = [145, 99]
    t = run_backtest(b, s, c).trades.iloc[0]
    assert t.exit_time == b.index[1]
    assert t.exit_reason == 'stop'
    assert t.r_multiple == 1.5


@pytest.mark.parametrize('first,expected', [('tp', 'take_profit'), ('stop', 'stop'), ('both', 'stop'), ('gap', 'stop')])
def test_minute_order_resolves_competing_exits(first, expected):
    b, s, c = fixture()
    b.loc[b.index[1], ['low', 'high']] = [80., 130.]
    idx = pd.date_range(b.index[1], periods=60, freq='min')
    minute = pd.DataFrame(dict(open=100., high=101., low=99., close=100.), index=idx)
    minute.loc[idx[1], ['low', 'high']] = [99. if first in ('tp', 'gap') else 80., 101. if first == 'stop' else 130.]
    minute.loc[idx[2], ['low', 'high']] = [80., 130.]
    if first == 'gap':
        minute = minute.drop(idx[0])
    trade = run_backtest(b, s, c, intrabar_bars=minute, bar_timeframe='1h').trades.iloc[0]
    assert trade.exit_reason == expected


@pytest.mark.parametrize('side', [1, -1])
def test_funding_cost_credit_remaining_notional(side):
    b, s, c = fixture(5)
    if side == -1:
        s.loc[:, ['side', 'stop', 'take_profit']] = [-1, 110., 80.]
    funding = pd.Series([.001, -.0005], index=b.index[[1, 2]])
    # New position at settlement open does not pay that settlement.
    t = run_backtest(b, s, c, funding_rates=funding).trades.iloc[0]
    assert t.funding == pytest.approx(side*t.qty*100*(-.0005))
    assert t.pnl == pytest.approx(-t.funding)
    s['partial_tp'] = [{'enabled': True, 'tp1_fraction': .75}]
    s['runner_target'] = 150. if side == 1 else 50.
    b.loc[b.index[2], ['open', 'high', 'low', 'close']] = [110, 121, 109, 115] if side == 1 else [90, 91, 79, 85]
    funding = pd.Series([.001], index=b.index[3:4])
    t = run_backtest(b, s, c, funding_rates=funding).trades.iloc[0]
    assert t.funding == pytest.approx(side*t.qty*.25*100*.001)


def test_funding_requires_aligned_settlement():
    b, s, c = fixture()
    funding = pd.Series([.001], index=[b.index[1]+pd.Timedelta(minutes=1)])
    with pytest.raises(ValueError, match='align'):
        run_backtest(b, s, c, funding_rates=funding)


@pytest.mark.parametrize('side', [1, -1])
def test_runner_uses_following_key_level(side):
    b, s, c = fixture(5)
    s['partial_tp'] = [{'enabled': True, 'tp1_fraction': .75}]
    s['runner_target'] = 150.
    b.loc[b.index[2], ['open', 'high', 'low', 'close']] = [110, 121, 101, 115]
    b.loc[b.index[3], ['open', 'high', 'low', 'close']] = [130, 151, 125, 140]
    if side == -1:
        old = b.copy()
        b['open'], b['close'] = 200-old.open, 200-old.close
        b['high'], b['low'] = 200-old.low, 200-old.high
        s.loc[:, ['side', 'stop', 'take_profit', 'runner_target']] = [-1, 110., 80., 50.]
    t = run_backtest(b, s, c).trades.iloc[0]
    assert t.exit == (150 if side == 1 else 50)
    assert t.pnl == pytest.approx(27.5)
    assert t.partial_exits[0]['fraction'] == .75


def test_missing_bar_funding_is_deferred_once():
    b, s, c = fixture(6)
    funding = pd.Series([.001], index=b.index[2:3])
    b = b.drop(b.index[2])
    t = run_backtest(b, s, c, funding_rates=funding, bar_timeframe='1h').trades.iloc[0]
    assert t.funding == pytest.approx(t.qty*100*.001)
    assert t.pnl == pytest.approx(-t.funding)


def test_minimum_stop_guard_rechecked_at_fill():
    b, s, c = fixture()
    s['min_stop_pct'] = .05
    b.loc[b.index[1], 'open'] = 91.
    assert run_backtest(b, s, c).trades.empty
