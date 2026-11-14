#!/usr/bin/env python3
"""Build the confirmed offline long-only FBR viewer from the study IS grid."""
from __future__ import annotations
import argparse
import json
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import pandas as pd
from btc_confluence.core.config import load_config, resolve
from btc_confluence.core.bars import resample_closed, tf_to_ms, align_htf_to_base
from btc_confluence.indicators.structure import dow_trend
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy
from btc_confluence.backtest import run_backtest, _clean
from scripts.run_fbr_study import select

TFS = ('15m', '1h', '4h', '1d')
LIBRARY = ROOT/'vendor/lightweight-charts-5.0.9.standalone.production.js'
def timestamp(value):
    return int(pd.Timestamp(value).timestamp())

def markers_for_trade(t):
    d = t['detail']
    return [dict(kind='break', time=timestamp(d['break_time']), price=d['break_price']),
            dict(kind='signal', time=timestamp(t['signal_time']), price=d['reclaim_price']),
            dict(kind='entry', time=timestamp(t['entry_time']), price=t['entry']),
            *[dict(kind='partial', time=timestamp(p['time']), price=p['price'], fraction=p['fraction']) for p in t['partial_exits']],
            dict(kind='exit', time=timestamp(t['exit_time']), price=t['exit'])]

def enrich(t, tf, sample, bars, daily, frames, before, after):
    t = dict(t, entry_tf=tf, sample=sample, direction='long_only')
    t['detail'] = json.loads(t['detail']) if isinstance(t['detail'], str) else t['detail']
    signal = pd.Timestamp(t['signal_time'])
    t['dow_daily'] = int(daily.loc[signal])
    held = bars.loc[pd.Timestamp(t['entry_time']):pd.Timestamp(t['exit_time'])]
    # Full entry/exit candle extrema, as in Task17b; intrabar ordering is unknown.
    favorable = max(0., float(held.high.max())-t['entry'])
    adverse = max(0., t['entry']-float(held.low.min()))
    risk = t['entry']-t['stop']
    t.update(mfe_pct=favorable/t['entry']*100, mae_pct=adverse/t['entry']*100,
             mfe_r=favorable/risk, mae_r=adverse/risk)
    start = min(pd.Timestamp(t['detail']['break_time']), signal)-pd.Timedelta(milliseconds=tf_to_ms(tf)*before)
    end = pd.Timestamp(t['exit_time'])+pd.Timedelta(milliseconds=tf_to_ms(tf)*(after+1))
    t['candles'] = {}
    for view, frame in frames.items():
        # Include containing candles when changing chart timeframe.
        window = frame.loc[start.floor(pd.Timedelta(milliseconds=tf_to_ms(view))):end]
        t['candles'][view] = [[timestamp(row.Index), float(row.open), float(row.high), float(row.low), float(row.close)] for row in window.itertuples()]
    t['markers'] = markers_for_trade(t)
    return t

def build(results, raw, output, before=60, after=30):
    source = json.loads(Path(results).read_text())
    cfg = load_config()
    minutes = pd.read_parquet(raw)
    minutes = minutes.loc[minutes.index < pd.Timestamp(cfg['data']['end_utc'])]
    frames = {tf: resample_closed(minutes, tf, 60000, False) for tf in TFS}
    del minutes
    funding = pd.read_parquet(resolve(cfg['data']['funding_path'])).funding_rate.sort_index()
    start, split, end = map(pd.Timestamp, (source['price_start'], source['split'], source['price_end']))
    trades, chosen = [], {}
    for tf in TFS[:3]:
        if f'long_only_{tf}' in source['directions']:
            winner = source['directions'][f'long_only_{tf}']['chosen']
        else:
            winner = select([r for r in source['directions']['long_only']['grid'] if r['config']['entry_tf']==tf], source['selection'])
        chosen[tf] = winner
        bars = frames[tf]
        strategy = FalseBreakdownReclaimStrategy(winner['config'])
        signals = strategy.generate_signals(bars)
        signals = signals.loc[signals.side==1]
        daily = align_htf_to_base(dow_trend(frames['1d']).to_frame(), bars.index, '1d', tf_to_ms(tf)).dow_trend.fillna(0)
        for sample, lo, hi in [('IS',start,split),('OOS',split,end)]:
            result = run_backtest(bars, signals, source['risk'], start=lo, end=hi, funding_rates=funding, bar_timeframe=tf)
            if sample == 'IS':
                assert len(result.trades) == winner['metrics']['trades'], 'Study trade count changed'
                assert abs(result.meta['metrics']['total_return']-winner['metrics']['total_return']) < 1e-10, 'Study return changed'
            for record in result.trades.to_dict('records'):
                record['runner_target'] = float(signals.loc[record['signal_time'], 'runner_target'])
                trades.append(enrich(record,tf,sample,bars,daily,frames,before,after))
        print(tf, winner['id'], sum(t['entry_tf']==tf for t in trades), flush=True)
    payload = _clean(dict(trades=trades, chosen=chosen, split=split))
    data = json.dumps(payload, ensure_ascii=False, separators=(',', ':'), allow_nan=False).replace('<','\\u003c')
    template = Path(__file__).with_name('trade_viewer.html').read_text()
    library = '/*\n'+(ROOT/'vendor/lightweight-charts.NOTICE').read_text()+'\n'+(ROOT/'vendor/lightweight-charts.LICENSE').read_text()+'\n*/\n'+LIBRARY.read_text()
    html = template.replace('/*__LIBRARY__*/',library).replace('__DATA__',data)
    output = Path(output); output.parent.mkdir(parents=True,exist_ok=True)
    if len(html.encode()) > 60_000_000:
        folder = output.parent/'data'; folder.mkdir(exist_ok=True)
        scripts = []
        for i in range(0,len(payload['trades']),100):
            name = f'trades_{i//100}.js'
            chunk = json.dumps(payload['trades'][i:i+100], ensure_ascii=False, separators=(',',':'),allow_nan=False).replace('<','\\u003c')
            (folder/name).write_text('window.VIEWER_TRADES.push(...'+chunk+');')
            scripts.append(f'<script src="data/{name}"></script>')
        html = template.replace('/*__LIBRARY__*/',library).replace('__DATA__','{}')
        html = html.replace('<script id="trade-data"', '<script>window.VIEWER_TRADES=[];</script>'+''.join(scripts)+'<script id="trade-data"')
        html = html.replace("JSON.parse(document.getElementById('trade-data').textContent)", '{trades:window.VIEWER_TRADES}')
    output.write_text(html,encoding='utf-8')
    return payload

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--results',type=Path,default=ROOT/'reports/fbr/results.json')
    p.add_argument('--raw',type=Path,default=ROOT/'data/raw/BTCUSDT_1m.parquet')
    p.add_argument('--output',type=Path,default=ROOT/'reports/fbr/trade_viewer/index.html')
    p.add_argument('--before',type=int,default=60);p.add_argument('--after',type=int,default=30)
    a=p.parse_args()
    if min(a.before,a.after)<0:p.error('window sizes must be nonnegative')
    payload=build(a.results,a.raw,a.output,a.before,a.after)
    print(a.output,len(payload['trades']),a.output.stat().st_size)
if __name__=='__main__':main()
