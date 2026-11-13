"""Offline evaluation; strategy instances are injected through public contracts."""
from copy import deepcopy
import numpy as np
import pandas as pd
from btc_confluence.backtest import run_backtest

__all__ = ['split_is_oos', 'run_grid', 'select_best', 'per_year', 'lookahead_check', 'monte_carlo']


def split_is_oos(start, end, is_fraction):
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if not 0 < is_fraction < 1 or start >= end:
        raise ValueError('invalid split')
    cut = start+(end-start)*is_fraction
    return {'is': [start.isoformat(), cut.isoformat()], 'oos': [cut.isoformat(), end.isoformat()]}


def run_grid(strategy_factory, bars, aux, base_cfg, grid, window, risk_cfg, features_cache=None):
    """Cache is get/put or a dict, scoped by caller to the supplied bars/aux."""
    records = []
    for overrides in grid:
        cfg = deepcopy(base_cfg)
        for key, value in overrides.items():
            node = cfg
            parts = key.split('.')
            for part in parts[:-1]:
                node = node[part]
            node[parts[-1]] = value
        strategy = strategy_factory(cfg)
        features = None
        if features_cache is not None and hasattr(strategy, 'features_key') and hasattr(strategy, 'precompute'):
            key = strategy.features_key(cfg)
            features = features_cache.get(key)
            if features is None:
                features = strategy.precompute(bars, aux)
                if hasattr(features_cache, 'put'):
                    features_cache.put(key, features)
                else:
                    features_cache[key] = features
        signals = strategy.generate_signals(bars, aux, features=features) if features is not None else strategy.generate_signals(bars, aux)
        # Grid risk overrides (e.g. sizing/TP) belong to the same variant.
        effective_risk = dict(risk_cfg)
        for key, value in overrides.items():
            if key.startswith('risk.'):
                effective_risk[key[5:]] = value
        start, end = (window['start'], window['end']) if isinstance(window, dict) else window
        result = run_backtest(bars, signals, effective_risk, start, end)
        records.append(dict(result.meta['metrics'], overrides=deepcopy(overrides), config=cfg, n_combos=len(grid)))
    return pd.DataFrame(records)


def select_best(results, metric='total_r', min_trades=0):
    eligible = results[results.trades >= min_trades]
    if eligible.empty:
        return None
    # Stable ordering makes ties reproducible; no OOS execution here.
    return eligible.sort_values(metric, ascending=False, kind='stable').iloc[0].to_dict()


def per_year(strategy, bars, aux, cfg):
    signals = strategy.generate_signals(bars, aux)
    return [{'year': int(year), **run_backtest(bars, signals, cfg['risk'],
             pd.Timestamp(year=int(year), month=1, day=1, tz='UTC'),
             pd.Timestamp(year=int(year)+1, month=1, day=1, tz='UTC')).meta['metrics']}
            for year in sorted(set(bars.index.tz_convert('UTC').year))]


def lookahead_check(strategy, bars, aux, cut_points):
    full = strategy.generate_signals(bars, aux)
    mismatches = []
    for k in cut_points:
        if not 1 <= k <= len(bars):
            raise ValueError('cut point outside bars')
        prefix = strategy.generate_signals(bars.iloc[:k], aux)
        cutoff = bars.index[k-1]
        a, b = full.loc[full.index < cutoff], prefix.loc[prefix.index < cutoff]
        try:
            pd.testing.assert_frame_equal(a, b, check_dtype=False, check_freq=False)
        except AssertionError as exc:
            mismatches.append({'cut': int(k), 'time': cutoff.isoformat(), 'reason': str(exc)})
    return mismatches


def monte_carlo(trades, initial_capital, n=1000, seed=None):
    if n <= 0 or initial_capital <= 0:
        raise ValueError('n and initial capital must be positive')
    returns = trades['pnl_pct'].to_numpy(float) if len(trades) else np.array([])
    if not np.all(np.isfinite(returns)) or np.any(returns < -1):
        raise ValueError('invalid trade returns')
    rng = np.random.default_rng(seed)
    result = {}
    for mode in ('shuffle', 'bootstrap'):
        final, drawdowns = [], []
        for _ in range(n):
            sample = rng.permutation(returns) if mode == 'shuffle' else rng.choice(returns, len(returns), replace=True)
            path = np.r_[1., np.cumprod(1+sample)]
            peaks = np.maximum.accumulate(path)
            drawdowns.append(float(np.max(1-path/peaks)))
            final.append(float(path[-1]-1))
        result[mode] = {'final_returns': final, 'max_drawdowns': drawdowns,
                        'return_percentiles': {str(p): float(np.percentile(final, p)) for p in (5, 50, 95)},
                        'drawdown_percentiles': {str(p): float(np.percentile(drawdowns, p)) for p in (5, 50, 95)},
                        'prob_loss': float(np.mean(np.array(final) < 0))}
    return result

from .patterns import pattern_event_study
__all__ += ['pattern_event_study']

from .levels import level_validation_study
__all__ += ['level_validation_study']

from .ablation import ablation_study
__all__ += ['ablation_study']

from .levels import level_method_comparison, select_level_method
__all__ += ['level_method_comparison', 'select_level_method']
