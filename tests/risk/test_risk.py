import pytest
import json
import pandas as pd
from btc_confluence.risk import risk_report


def test_stats():
    idx = pd.date_range('2024-01-01', periods=6, freq='1D', tz='UTC')
    eq = pd.Series([100, 90, 80, 100, 110, 105], index=idx)
    trades = pd.DataFrame({'pnl': [-10, -10, 20, 10], 'bars_held': [1, 1, 1, 1],
                           'entry_time': idx[:4], 'exit_time': idx[:4]})
    r = risk_report(trades, eq)
    assert r['max_consecutive_losses'] == 2 and r['max_consecutive_wins'] == 2
    assert r['worst_trade'] == -10 and r['worst_day']['pnl'] == -10
    assert r['longest_drawdown_duration']['bars'] == 3
    assert r['time_in_market_pct'] == pytest.approx(100*4/6)
    json.dumps(r, allow_nan=False)
