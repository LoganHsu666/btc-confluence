import json
import pandas as pd
from btc_confluence.evaluation import monte_carlo, split_is_oos, run_grid, select_best
from btc_confluence.core import SIGNAL_COLUMNS


def test_monte_carlo_deterministic():
    trades = pd.DataFrame({'pnl_pct': [.1, -.2, .3, -.1]})
    a = monte_carlo(trades, 1000, n=100, seed=42)
    assert a == monte_carlo(trades, 1000, n=100, seed=42)
    assert a != monte_carlo(trades, 1000, n=100, seed=43)
    assert max(a['shuffle']['final_returns'])-min(a['shuffle']['final_returns']) < 1e-12
    json.dumps(a, allow_nan=False)
    assert monte_carlo(trades.iloc[:0], 100, n=2, seed=1)['bootstrap']['prob_loss'] == 0


def test_grid_cache_and_split():
    class Strategy:
        calls = 0
        def __init__(self, cfg): pass
        def features_key(self, cfg): return 'same'
        def precompute(self, bars, aux):
            Strategy.calls += 1
            return object()
        def generate_signals(self, bars, aux, features=None):
            return pd.DataFrame(columns=SIGNAL_COLUMNS, index=bars.index[:0])
    idx = pd.date_range('2024-01-01', periods=4, freq='5min', tz='UTC')
    b = pd.DataFrame({x: 100. for x in ['open', 'high', 'low', 'close', 'volume']}, index=idx)
    risk = dict(initial_capital=100., fee_rate=0., slippage_rate=0., sizing='full')
    results = run_grid(Strategy, b, {}, {'signals': {'x': 1}}, [{'signals.x': 2}, {'signals.x': 3}],
                       (idx[0], idx[-1]), risk, features_cache={})
    assert Strategy.calls == 1 and results.n_combos.tolist() == [2, 2]
    assert select_best(results, min_trades=1) is None
    json.dumps(results.to_dict('records'), allow_nan=False)
    split = split_is_oos(idx[0], idx[-1], .5)
    assert split['is'][1] == split['oos'][0]
