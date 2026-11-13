#!/usr/bin/env python
"""Export a compact, self-contained study page payload (no strategy selection)."""
import argparse
import copy
import json
import math
from pathlib import Path
import re
import subprocess
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
METRICS = ('trades', 'win_rate', 'payoff_ratio', 'avg_r', 'total_r', 'total_return', 'max_drawdown')
PRICE_KEYS = {'bars', 'open', 'high', 'low', 'close', 'entry', 'exit', 'stop', 'tp', 'take_profit', 'price', 'zone_lo', 'zone_hi', 'lo', 'hi'}


def tables_only(x):
    if isinstance(x, dict):
        return {k: tables_only(v) for k, v in x.items() if k not in ('records', 'baseline_records')}
    if isinstance(x, list):
        return [tables_only(v) for v in x]
    return x


def rounded(x, key=''):
    if key == 'trades' and isinstance(x, dict) and 'columns' in x:
        return x
    if isinstance(x, dict):
        return {k: rounded(v, k) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [rounded(v, key) for v in x]
    if isinstance(x, float):
        return None if not math.isfinite(x) else round(x, 1) if key in PRICE_KEYS else float(f'{x:.4g}')
    return x


def weekly(points):
    """Last observation per week, retaining the first and final observations."""
    if len(points) < 3:
        return points
    s = pd.Series([p['v'] for p in points], index=pd.to_datetime([p['t'] for p in points], utc=True))
    groups = s.groupby(s.index.strftime('%G-%V'))
    keep = {s.index[0], s.index[-1], *(g.index[-1] for _, g in groups)}
    return [{'t': t.isoformat()[:10], 'v': float(v)} for t, v in s.items() if t in keep]


def tagged(metrics, sample):
    return {k: {'value': metrics.get(k), 'set': sample,
                'interpretation': 'optimistic' if sample == 'IS' else 'post-selection honest'} for k in METRICS}


def variants(rows):
    return [{'stage': r['stage'], 'label': r['stage'] + ' ' + json.dumps(r.get('overrides', {}), sort_keys=True, separators=(',', ':')),
             'complexity': r.get('complexity'), 'overrides': r.get('overrides', {}),
             'is': tagged(r.get('is', {}), 'IS'), 'oos': tagged(r.get('oos', {}), 'OOS')} for r in rows]


def compact_windows(windows):
    out = []
    for w in windows[:8]:
        w = copy.deepcopy(w)
        bars = w.get('bars', [])
        # Aggregate adjacent candles, preserving extrema and OHLC semantics.
        stride = max(1, math.ceil(len(bars) / 150))
        w['bars'] = [[g[0][0], g[0][1], max(b[2] for b in g), min(b[3] for b in g), g[-1][4]]
                     for i in range(0, len(bars), stride) if (g := bars[i:i+stride])]
        out.append(w)
    return out


def overlay(result):
    from btc_confluence.core import load_config, override
    from btc_confluence.data_store.store import load_bars
    from btc_confluence.indicators import pivot_events
    cfg = override(load_config(), result['selected_overrides'])
    end = pd.Timestamp(result['window']['end'])
    out = {}
    for tf in ('1d', '4h'):
        bars = load_bars(cfg, tf, end-pd.Timedelta(days=800), end)
        tail = bars.tail(300)
        item = {'bars': [[t.isoformat()[:16], *[round(float(r[k]), 1) for k in ('open', 'high', 'low', 'close')]] for t, r in tail.iterrows()]}
        for method in ('zigzag', 'dow', 'chan_bi'):
            c = copy.deepcopy(cfg)
            c.setdefault('pivots', {})['method'] = method
            ev = pivot_events(bars, tf, c)
            ev = ev[(ev['confirm_time'] >= tail.index[0]) & (ev['confirm_time'] < end)]
            item[method] = ev[['pivot_time', 'confirm_time', 'kind', 'price']].astype({'pivot_time': str, 'confirm_time': str}).to_dict('records')
        # Confirmed adjacent swings are also the endpoints used to display ranges.
        item['ranges'] = [{'from': a['confirm_time'], 'to': b['confirm_time'], 'lo': min(a['price'], b['price']), 'hi': max(a['price'], b['price'])}
                          for a, b in zip(item['zigzag'], item['zigzag'][1:]) if a['kind'] != b['kind']]
        item['range_note'] = 'Adjacent confirmed zigzag swing spans; not production RangeTracker zones.'
        out[tf] = item
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--report-dir', type=Path, default=ROOT/'reports/mtf_24m')
    ap.add_argument('--pytest-log', type=Path, default=ROOT/'logs/pytest.log')
    a = ap.parse_args()
    r = json.loads((a.report_dir/'study_results.json').read_text())
    test_text = a.pytest_log.read_text() if a.pytest_log.exists() else ''
    counts = {k: int(v) for v, k in re.findall(r'(\d+) (passed|failed|skipped|xfailed|xpassed|error)', test_text)}
    if not counts.get('passed') or counts.get('failed') or counts.get('error'):
        raise RuntimeError('A completed passing pytest -q log is required')
    rows = variants(r['all_variants'])
    errors = dict(r.get('errors', {}))
    deferred_path = a.report_dir/'deferred.json'
    deferred = json.loads(deferred_path.read_text()) if deferred_path.exists() else []
    v1path = ROOT/'reports/v1_5m_24m/study_results.json'
    v1 = json.loads(v1path.read_text()) if v1path.exists() else None
    v1ref = None if v1 is None else {k: v1.get(k) for k in ('window', 'selected_overrides', 'final', 'n_combos', 'cost_diagnostic', 'liquidation_effect', 'robustness_by_year')}
    if v1ref is not None:
        v1ref['curve_selected'] = weekly(v1.get('curves', {}).get('selected', {}).get('chained', []))
    curves = {name: {k: weekly(v) for k, v in c.items()} for name, c in r.get('curves', {}).items()}
    overfit = copy.deepcopy(r.get('overfit'))
    if overfit and overfit.get('walk_forward'):
        wf = overfit['walk_forward']
        curve = wf.pop('curve', [])
        peak = 0
        dd = []
        for p in curve:
            peak = max(peak, p['v'])
            dd.append({'t': p['t'], 'v': 100*(p['v']/peak-1) if peak else 0})
        curves['walk_forward'] = {'chained': weekly(curve), 'dd': weekly(dd)}
    ablation = copy.deepcopy(r.get('ablation'))
    if ablation:
        for part in ablation.values():
            if isinstance(part, dict) and isinstance(part.get('rows'), list):
                part['rows'].sort(key=lambda x: (-(x.get('diff_vs_random') or 0), x.get('name', '')))
    try:
        segments = r.get('segment_overlay') or overlay(r)
    except Exception as e:
        segments = None
        errors['segment_overlay'] = str(e)
    trades = r.get('trades', [])
    columns = [k for k in ('sample', 'signal_time', 'entry_time', 'exit_time', 'side', 'entry', 'exit', 'stop', 'take_profit', 'r_multiple', 'pnl', 'exit_reason', 'layers', 'confidence') if any(k in t for t in trades)]
    payload = {
        'meta': {'window': r['window'], 'data': r.get('data'), 'generated_utc': r.get('generated_utc'),
                 'git_hash': subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip(),
                 'working_tree_dirty': bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=ROOT, text=True).strip()),
                 'test_count': counts['passed'], 'tests': counts, 'test_command': '.venv/bin/python -m pytest -q',
                 'runtime_s': r.get('runtime_s'), 'drawdown_curve_units': 'percent',
                 'sample_labels': {'IS': 'optimistic', 'OOS': 'post-selection honest'},
                 'oos_note': 'Selected configuration was chosen on IS only. Other OOS comparisons are reporting-only and must not be used for reselection.'},
        'v1_5m_reference': v1ref,
        'selected': {'overrides': r['selected_overrides'], 'entry_tf': r.get('entry_tf'),
                     'is': tagged(r['final']['is'], 'IS'), 'oos': tagged(r['final']['oos'], 'OOS')},
        'selection_log': r.get('selection_log', []), 'variants': rows,
        'presets': [row for row in rows if row['stage'].startswith('P_')],
        'curves': curves, 'monthly_returns': {s: r['final'][s].get('monthly_returns') for s in ('is', 'oos')},
        'robustness_by_year': r.get('robustness_by_year'), 'risk': r.get('risk'), 'monte_carlo': r.get('monte_carlo'),
        'overfit': overfit, 'level_method': r.get('level_method'), 'level_validation': r.get('level_validation'),
        'pattern_event_study': r.get('pattern_event_study'), 'ablation': ablation,
        'trade_windows': compact_windows(r.get('trade_windows', [])),
        'trades': {'columns': columns, 'rows': [[rounded(t.get(k), k) for k in columns] for t in trades]},
        'segment_overlay': segments, 'liquidation_effect': r.get('liquidation_effect'),
        'cost_diagnostic': r.get('cost_diagnostic'), 'deferred': deferred, 'errors': errors,
        'checks': {'lookahead_mismatches': r.get('lookahead_mismatches'), 'duplicates': r.get('duplicates')},
    }
    text = json.dumps(rounded(tables_only(payload)), ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    size = len(text.encode())
    if size >= 1_500_000:
        raise RuntimeError(f'Payload exceeds 1.5 MB: {size} bytes')
    path = a.report_dir/'page_data.json'
    path.write_text(text)
    print(f'{path}: {size:,} bytes; {len(rows)} variants; {len(trades)} trades; errors={errors}')


if __name__ == '__main__':
    main()
