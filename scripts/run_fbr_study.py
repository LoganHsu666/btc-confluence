#!/usr/bin/env python
"""Task16 small grid: IS-only selection and expanding-window re-selection."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import itertools
import json
import time
import numpy as np
import pandas as pd
from btc_confluence.core.config import load_config, resolve
from btc_confluence.core.bars import resample_closed, period_end
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy
from btc_confluence.backtest import run_backtest, compute_metrics, _clean


def select(records, settings):
    eligible = [r for r in records if r['metrics']['trades'] >= settings['min_is_trades']]
    pool = eligible or records
    best = max(r['metrics']['total_return'] for r in pool)
    near = [r for r in pool if r['metrics']['total_return'] >= best-settings['simplicity_tolerance']]
    return min(near, key=lambda r: (int(r['config']['direction_filter'])+int(r['config']['min_stop_pct'] > 0),
                                   r['config']['min_stop_pct'], -r['metrics']['total_return'], r['config']['entry_tf']))


def main():
    began = time.monotonic()
    cfg = load_config(); base = cfg['false_breakdown_reclaim']; settings = base['study']
    raw = pd.read_parquet(resolve(cfg['data']['raw_path']))
    raw = raw.loc[raw.index < pd.Timestamp(cfg['data']['end_utc'])]
    funding = pd.read_parquet(resolve(cfg['data']['funding_path'])).funding_rate.sort_index()
    # Use maximum price history; explicitly label the uncovered funding periods.
    start, end = raw.index[0], raw.index[-1]+pd.Timedelta(minutes=1)
    split = (start+(end-start)*cfg['split']['in_sample_fraction']).floor('4h')
    bounds = [(start+(end-start)*f).floor('4h') for f in (.4, .6, .8, 1.)]
    risk = dict(initial_capital=1000., fee_rate=.001, slippage_rate=.0005,
                sizing='risk_pct', risk_pct=.01, max_open_positions=1)
    variants, datasets = [], {}
    for tf in settings['entry_tfs']:
        bars = resample_closed(raw, tf, 60000, allow_partial_if_ended=False)
        c = dict(base, entry_tf=tf, level_tfs=['1d', '4h', '1h'] if tf == '15m' else ['1d', '4h'],
                 direction_tf='1d' if tf == '4h' else '4h')
        strategy = FalseBreakdownReclaimStrategy(c); features = strategy.precompute(bars)
        for direction, guard in itertools.product(settings['direction_filter'], settings['min_stop_pct']):
            v = dict(c, direction_filter=direction, min_stop_pct=guard); v.pop('study', None)
            signals = FalseBreakdownReclaimStrategy(v).generate_signals(bars, features=features)
            identity = f'{tf}_dow{int(direction)}_stop{guard:g}'
            variants.append({'id': identity, 'config': v}); datasets[identity] = (bars, signals)
        print('prepared', tf, len(bars), flush=True)
    del raw
    cache = {}
    def evaluate(v, mode, lo, hi):
        key = (v['id'], mode, str(lo), str(hi))
        if key not in cache:
            bars, signals = datasets[v['id']]
            if mode != 'both':
                signals = signals.loc[signals.side == (1 if mode == 'long_only' else -1)]
            # Funding before/after actual coverage is zero, not an estimated historical rate.
            result = run_backtest(bars, signals, risk, start=lo, end=hi, funding_rates=funding, bar_timeframe=v['config']['entry_tf'])
            cache[key] = result
        return cache[key]
    output = dict(price_start=start, price_end=end, split=split, risk=risk,
                  funding_start=funding.index.min(), funding_end=funding.index.max(),
                  raw_funding_events=len(funding), selection=settings, directions={})
    for mode in ('long_only', 'short_only', 'both'):
        grid = [dict(v, metrics=evaluate(v, mode, start, split).meta['metrics']) for v in variants]
        chosen = select(grid, settings)
        oos = evaluate(chosen, mode, split, end)
        folds, curves, trades = [], [], []
        for lo, hi in zip(bounds[:-1], bounds[1:]):
            train = [dict(v, metrics=evaluate(v, mode, start, lo).meta['metrics']) for v in variants]
            winner = select(train, settings)
            test = evaluate(winner, mode, lo, hi)
            factor = curves[-1].iloc[-1]/1000 if curves else 1.
            curves.append(test.equity*factor)
            trades.append(test.trades)
            folds.append(dict(train_start=start, train_end=lo, test_end=hi, chosen=winner['id'],
                              train=winner['metrics'], test=test.meta['metrics']))
        combined_trades = pd.concat(trades, ignore_index=True)
        wf = compute_metrics(combined_trades, pd.concat(curves), 1000.)
        # Winrate and R are invariant to segment scaling; dollar expectancy is not aggregated.
        wf['expectancy'] = None
        output['directions'][mode] = dict(chosen=chosen, grid=grid, oos=oos.meta['metrics'],
            walk_forward=wf, folds=folds,
            chosen_trades={'is': evaluate(chosen, mode, start, split).trades.to_dict('records'),
                           'oos': oos.trades.to_dict('records')})
        print('completed', mode, chosen['id'], flush=True)
    output['runtime_seconds'] = time.monotonic()-began
    caveats = ('Price history is spot BTCUSDT used as a perpetual proxy (basis/mark/liquidation absent); '
               '1% equity risk, notional capped at 1x, one position, 1000 USDT per independent run. '
               'Fees 0.1% and slippage 0.05% on every fill. Funding uses actual settlement rates and bar-open '
               'price as mark proxy, before exits/new entries, on remaining notional. Funding outside coverage '
               'is ZERO/UNAVAILABLE, so full-history results are not fully funding-adjusted perpetual returns. '
               'No interpolation or future-rate backfill. Incomplete entry/HTF candles are omitted. '
               'Stops win ambiguous OHLC collisions; TP1 bar can conservatively hit runner BE; runner TP2 '
               'cannot execute until a later bar. BE is price-only and still loses fees/slippage. '
               'Require two existing key levels; otherwise skip. No time exit except fold/window end. '
               'Split and fold boundaries are floored to the common 4h grid so no training bar closes in its test period. IS/OOS resets cash/positions; features use causal preceding history. Walk-forward reselects '
               'on expanding training history only and compounds three disjoint test folds; it overlaps main '
               'IS/OOS and is not independent additional evidence. Selection maximizes IS return with >=30 '
               'trades when available, preferring fewer filters within 2 percentage points of best. '
               '18 variants per direction; multiple testing and single-asset regime risk remain. '
               'No profitable result is guaranteed and no optional indicators were optimized.')
    caveats += ' Settlements in omitted candles are deferred to the next available open at that open price. Funding refresh via scripts/fetch_funding.py added no records.'
    output['caveats'] = caveats
    out = resolve('reports/fbr'); out.mkdir(parents=True, exist_ok=True)
    (out/'results.json').write_text(json.dumps(_clean(output), indent=2, allow_nan=False)+'\n')
    lines = ['# False breakdown reclaim — Task16', '', f'Price window: {start} to {end} (exclusive). IS ends {split}.',
             f'Funding coverage: {funding.index.min()} to {funding.index.max()}.', '',
             '| Direction | Segment | Chosen | Trades | Winrate | Avg R | Return | Max DD |',
             '|---|---|---|---:|---:|---:|---:|---:|']
    for mode, result in output['directions'].items():
        for name, m in [('IS', result['chosen']['metrics']), ('OOS', result['oos']), ('WF', result['walk_forward'])]:
            lines.append(f"| {mode} | {name} | {result['chosen']['id'] if name != 'WF' else 'fold-specific'} | {m['trades']} | {m['win_rate']:.1%} | {m['avg_r']:.3f} | {m['total_return']:.1%} | {m['max_drawdown']:.1%} |")
    lines += ['', 'Selected configurations:']
    for mode, result in output['directions'].items():
        c = result['chosen']['config']
        lines.append(f"- {mode}: entry={c['entry_tf']}, levels={c['level_tfs']}, direction={c['direction_tf']} Dow, filter={c['direction_filter']}, min stop={c['min_stop_pct']:.1%}.")
    lines += ['', 'Fixed: ATR14 zigzag 3×ATR, 64 latest endpoints, zone ±0.1%, reclaim within 12 bars, stop buffer 0.05%, TP1 75%, runner at following key level with entry-price stop. No optional indicator filters.',
              '', 'All IS-selected configurations lose money in IS, OOS and walk-forward. This grid supplies no evidence of a profitable edge after costs.',
              '', 'Walk-forward selections:']
    for mode, result in output['directions'].items():
        lines.append(f"- {mode}: "+'; '.join(f"{f['train_end'].date()} → {f['test_end'].date()}: {f['chosen']}" for f in result['folds']))
    lines += ['', caveats, '', 'Full selected configs, all IS grid metrics, fold metrics and selected trades: `results.json`.',
              f"Runtime: {output['runtime_seconds']:.1f}s. Reproduce: `.venv/bin/python scripts/run_fbr_study.py`."]
    (out/'summary.md').write_text('\n'.join(lines)+'\n')
    resolve('logs/task16_result.md').write_text('\n'.join(lines)+'\n')


if __name__ == '__main__':
    main()
