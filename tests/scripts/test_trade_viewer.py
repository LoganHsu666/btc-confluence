"""Exercise the actual CLI with a tiny authoritative minute store, without network."""
import json
from pathlib import Path
import re
import subprocess
import sys

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]


def test_offline_trade_viewer(tmp_path):
    index = pd.date_range('2024-01-01', periods=3*1440, freq='min', tz='UTC', name='open_time')
    raw = tmp_path/'minute.parquet'
    pd.DataFrame({'open': 100., 'high': 104., 'low': 98., 'close': 102., 'volume': 1.}, index=index).to_parquet(raw)
    trade = dict(signal_time='2024-01-02T04:00:00Z', entry_time='2024-01-02T08:00:00Z',
                 exit_time='2024-01-02T12:00:00Z', entry=101., exit=103., side=1, stop=97.,
                 take_profit=104., r_multiple=.4, pnl_pct=.004, exit_reason='stop',
                 partial_exits=[dict(time='2024-01-02T12:00:00Z', price=104., fraction=.75, reason='take_profit')],
                 detail=json.dumps(dict(zone_lo=99., zone_hi=100., quality=70., note='</script>')))
    source = {'directions': {d: {'chosen_trades': {'is': [], 'oos': []}} for d in ('long_only', 'short_only')}}
    source['directions']['long_only']['chosen_trades']['is'] = [trade]
    source['directions']['short_only']['chosen_trades']['oos'] = [dict(trade, side=-1, detail={'zone_lo': 99, 'zone_hi': 100})]
    results, output = tmp_path/'results.json', tmp_path/'viewer.html'
    results.write_text(json.dumps(source))
    subprocess.run([sys.executable, str(ROOT/'scripts/make_trade_viewer.py'), '--results', str(results),
                    '--raw', str(raw), '--output', str(output), '--before', '6', '--after', '6'], check=True, cwd=tmp_path)
    html = output.read_text()
    data = json.loads(re.search(r'<script id="trade-data" type="application/json">(.*?)</script>', html, re.S).group(1))
    assert len(data['trades']) == 2
    assert [t['sample'] for t in data['trades']] == ['IS', 'OOS']
    assert data['trades'][0]['partial_exits'][0]['fraction'] == .75
    assert data['trades'][0]['detail']['note'] == '</script>'
    assert len(data['bars']) == 18  # overlapping windows stored only once
    assert len(data['daily']) == 3
    assert data['bars'][0]['high'] == 104
    assert data['bars'][0]['time'] == int(index[0].timestamp())
    assert 'LightweightCharts' in html and '/*__LIBRARY__*/' not in html
    assert not re.search(r'<script[^>]+src=', html)
    assert output.stat().st_size < 30_000_000
