#!/usr/bin/env python3
"""Build the offline FBR viewer. Run from any directory; no network after vendoring."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pandas as pd
from btc_confluence.data_store.store import load_bars
from btc_confluence.core.bars import resample_closed

LIBRARY = ROOT / 'vendor/lightweight-charts-5.0.9.standalone.production.js'


def timestamp(value):
    return int(pd.Timestamp(value).timestamp())


def build(results, raw, output, before=60, after=30):
    source = json.loads(Path(results).read_text())
    trades, windows = [], []
    for direction in ('long_only', 'short_only'):
        for sample in ('is', 'oos'):
            for original in source['directions'][direction]['chosen_trades'][sample]:
                t = dict(original, sample=sample.upper(), direction=direction)
                detail = t.get('detail') or {}
                t['detail'] = json.loads(detail) if isinstance(detail, str) else detail
                start = min(pd.Timestamp(t['signal_time']), pd.Timestamp(t['entry_time'])).floor('4h') - pd.Timedelta(hours=4*before)
                end = pd.Timestamp(t['exit_time']).floor('4h') + pd.Timedelta(hours=4*(after+1))
                # Day alignment also yields inexpensive daily context from the same data.
                start, end = start.floor('1D'), end.ceil('1D')
                t['window'] = [timestamp(start), timestamp(end)]
                trades.append(t)
                windows.append((start, end))
    merged = []
    for start, end in sorted(windows):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    cfg = {'data': {'raw_path': str(Path(raw).resolve()), 'base_interval_ms': 60000}}
    frames = [load_bars(cfg, '4h', start, end) for start, end in merged]
    bars = pd.concat(frames).sort_index() if frames else pd.DataFrame()
    def records(frame):
        return [dict(time=timestamp(i), **{k: round(float(row[k]), 6) for k in ('open', 'high', 'low', 'close')})
                for i, row in frame.iterrows()]
    payload = {'trades': trades, 'bars': records(bars),
               'daily': records(resample_closed(bars, '1d', 14400000, False)) if len(bars) else []}
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<', '\\u003c')
    template = Path(__file__).with_name('trade_viewer.html').read_text()
    license_text = (ROOT/'vendor/lightweight-charts.LICENSE').read_text()
    notice = (ROOT/'vendor/lightweight-charts.NOTICE').read_text()
    library = '/*\n' + notice + '\n' + license_text + '\n*/\n' + LIBRARY.read_text()
    html = template.replace('/*__LIBRARY__*/', library).replace('__DATA__', data)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if len(html.encode()) >= 30_000_000:
        raise ValueError('Viewer exceeds 30 MB; reduce window sizes')
    output.write_text(html, encoding='utf-8')
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--results', type=Path, default=ROOT/'reports/fbr/results.json')
    parser.add_argument('--raw', type=Path, default=ROOT/'data/raw/BTCUSDT_1m.parquet')
    parser.add_argument('--output', type=Path, default=ROOT/'reports/fbr/trade_viewer.html')
    parser.add_argument('--before', type=int, default=60)
    parser.add_argument('--after', type=int, default=30)
    args = parser.parse_args()
    if min(args.before, args.after) < 0:
        parser.error('window sizes must be nonnegative')
    payload = build(args.results, args.raw, args.output, args.before, args.after)
    print(f'{args.output}: {len(payload["trades"])} trades, {len(payload["bars"])} candles, {args.output.stat().st_size:,} bytes')


if __name__ == '__main__':
    main()
