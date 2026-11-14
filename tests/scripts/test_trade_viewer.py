"""Viewer events preserve production signal and fill records exactly."""
import json
from pathlib import Path
import pandas as pd
import pytest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
from scripts.make_trade_viewer import markers_for_trade, enrich, timestamp
from btc_confluence.core.bars import align_htf_to_base


def test_marker_times_and_prices():
    t = dict(signal_time='2024-01-02T04:00:00Z', entry_time='2024-01-02T08:00:00Z',
             exit_time='2024-01-02T12:00:00Z', entry=101.05, exit=103.95,
             partial_exits=[dict(time='2024-01-02T12:00:00Z',price=104.95,fraction=.75)],
             detail=dict(break_time='2024-01-02T00:00:00Z',break_price=98.,reclaim_price=102.))
    events=markers_for_trade(t)
    assert [(e['time'],e['price']) for e in events] == [
        (timestamp('2024-01-02T00:00:00Z'),98.),
        (timestamp(t['signal_time']),102.), (timestamp(t['entry_time']),101.05),
        (timestamp(t['partial_exits'][0]['time']),104.95), (timestamp(t['exit_time']),103.95)]


def test_causal_daily_and_excursions():
    idx=pd.date_range('2024-01-01',periods=36,freq='h',tz='UTC')
    bars=pd.DataFrame(dict(open=100.,high=110.,low=95.,close=102.),index=idx)
    daily=pd.DataFrame({'dow_trend':[1,-1]}, index=pd.date_range('2024-01-01',periods=2,tz='UTC'))
    aligned=align_htf_to_base(daily,idx,'1d',3600000).dow_trend.fillna(0)
    assert aligned.loc[idx[22]]==0
    assert aligned.loc[idx[23]]==1
    assert aligned.iloc[-1]==1  # second day is still unclosed
    t=dict(signal_time=idx[23],entry_time=idx[24],exit_time=idx[25],entry=100.,exit=102.,stop=90.,partial_exits=[],
           detail=dict(break_time=idx[22].isoformat(),break_price=98.,reclaim_price=102.))
    result=enrich(t,'1h','IS',bars,aligned,{'1h':bars},2,2)
    assert result['dow_daily']==1
    assert result['mfe_pct']==pytest.approx(10)
    assert result['mae_pct']==pytest.approx(5)
    assert result['mfe_r']==1
    assert result['mae_r']==.5


def test_generated_artifact_all_markers():
    import re
    path=Path('reports/fbr/trade_viewer/index.html')
    if not path.exists():pytest.skip('generate viewer first')
    html=path.read_text()
    match=re.search(r'<script id="trade-data" type="application/json">(.*?)</script>',html,re.S)
    data=json.loads(match.group(1))
    trades=data.get('trades',[])
    if not trades:
        for p in sorted((path.parent/'data').glob('trades_*.js')):
            trades.extend(json.loads(p.read_text().removeprefix('window.VIEWER_TRADES.push(...').removesuffix(');')))
    assert {t['entry_tf'] for t in trades}=={'15m','1h','4h'}
    assert {t['sample'] for t in trades}=={'IS','OOS'}
    for t in trades:
        assert t['side']==1
        assert t['markers']==markers_for_trade(t)
        for key,field in [('break','break_time'),('signal',None),('entry',None),('exit',None)]:
            marker=next(m for m in t['markers'] if m['kind']==key)
            assert any(b[0]==marker['time'] for b in t['candles'][t['entry_tf']])
    assert 'fetch(' not in html
    assert "position:'atPriceMiddle',price:m.price" in html
