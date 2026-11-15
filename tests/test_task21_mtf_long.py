from dataclasses import replace
import numpy as np
import pandas as pd
import pytest
from btc_confluence.strategies.mtf_long_v1 import Components,build_context,generate_candidates,target_prices
from btc_confluence.backtest.mtf_long import simulate_trade,run_portfolio
from btc_confluence.backtest.execution import stop_target
from btc_confluence.backtest import _clean,run_backtest


def bars(rows,freq='min'):
    return pd.DataFrame(rows,columns=['open','high','low','close','volume'],index=pd.date_range('2021-09-01',periods=len(rows),freq=freq,tz='UTC'))


def candidate(b,stop=90,targets=None):
    return dict(entry_time=b.index[0],signal_time=b.index[0]-pd.Timedelta(hours=1),stop=stop,targets=targets or [120,130,140],type='A')


def context(t):
    return dict(time=t,pos=1,zones=[dict(id=0,lo=99,hi=101,role=1,score=2,visits=[])],bullish=True,one_way=False,
                vegas={},vegas_confirmed=False,breakouts=[],drop_wait=False,secondary_test=True,down_leg=(180,90))


def test_minute_stop_first_gap_and_existing_engine_agree():
    b=bars([[100,150,80,110,1]])
    c=candidate(b)
    tr,_=simulate_trade(b,c,risk=dict(fee_rate=0,slippage_rate=0))
    assert tr['r_multiple']==pytest.approx(-1)
    assert tr['exit_reason']=='stop'
    signals=pd.DataFrame([dict(side=1,stop=90,take_profit=120)],index=[b.index[0]])
    two=pd.concat([bars([[100,101,99,100,1]]),b.set_axis(b.index+pd.Timedelta(minutes=1))])
    old=run_backtest(two,signals,dict(initial_capital=1000,fee_rate=0,slippage_rate=0,sizing='risk_pct',risk_pct=.01),bar_timeframe='1m')
    assert old.trades.r_multiple.iloc[0]==tr['r_multiple']
    gap=bars([[85,130,80,90,1]]).iloc[0]
    assert stop_target(gap,90,120)==(85,'stop')


def test_three_tranches_and_funding_cost_risk():
    b=bars([[100,110,99,109,1],[110,121,105,120,1],[122,131,121,130,1],[132,141,131,140,1]])
    tr,_=simulate_trade(b,candidate(b),funding=pd.Series([.001],index=[b.index[2]]),risk=dict(fee_rate=0,slippage_rate=0))
    assert [e['reason'] for e in tr['exits']]==['tp1','tp2','tp3']
    assert [e['fraction'] for e in tr['exits']]==pytest.approx([1/3]*3)
    assert tr['gross_r']==pytest.approx(3)
    assert tr['funding']==pytest.approx(122*.001*2/3)
    assert tr['pnl']==pytest.approx(30-tr['funding'])
    assert tr['qty']*(tr['entry']-tr['stop'])==pytest.approx(10)


def test_tp1_then_conservative_be_before_later_targets():
    b=bars([[100,145,95,140,1]])
    tr,_=simulate_trade(b,candidate(b),risk=dict(fee_rate=0,slippage_rate=0))
    assert [e['reason'] for e in tr['exits']]==['tp1','breakeven']
    assert tr['r_multiple']==pytest.approx(2/3)
    assert sum(x['fraction'] for x in tr['exits'])==pytest.approx(1)


def test_same_minute_all_targets_when_low_above_be():
    b=bars([[100,110,99,109,1],[110,145,105,140,1]])
    tr,_=simulate_trade(b,candidate(b),risk=dict(fee_rate=0,slippage_rate=0))
    assert [e['reason'] for e in tr['exits']]==['tp1','tp2','tp3']
    assert tr['r_multiple']==pytest.approx(3)


def test_cap_and_one_position_equity_compounding():
    b=bars([[100,101,99,100,1],[100,101,99,100,1],[100,101,99,100,1]])
    c=candidate(b);result,curve=run_portfolio(b,[c,dict(c,entry_time=b.index[1])])
    assert len(result['trades'])==1
    t=result['trades'][0]
    assert t['cap_mtm'] and t['exit_time']==b.index[-1]
    assert t['r_multiple']<0 and t['gross_r']==0
    assert curve.iloc[-1]==pytest.approx(1000+t['pnl'])


def test_signal_close_rr_never_uses_future_open_and_toggles():
    h=bars([[102,104,101,102,1],[101,104,98,102,1],[999,1000,998,999,1]],freq='h')
    ctx=context(h.index[0])
    opts=replace(Components(),entry_b=False)
    rows,_=generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=1),opts)
    assert len(rows)==1
    assert rows[0]['entry_time']==h.index[2]
    assert rows[0]['ref_price']==102
    h.iloc[-1,:4]=1
    other,_=generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=1),opts)
    assert _clean(rows)==_clean(other)
    ctx['bullish']=False
    assert not generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=1),opts)[0]
    assert generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=1),replace(opts,trend=False))[0]
    ctx['bullish']=True;ctx['secondary_test']=False
    assert not generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=1),opts)[0]
    assert generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=1),replace(opts,skips=False))[0]


def test_target_replacement_and_rr_component():
    ctx=context(pd.Timestamp('2021-09-01',tz='UTC'));ctx['down_leg']=(110,90)
    ctx['zones'] += [dict(lo=x,role=-1) for x in (130,140,150)]
    assert target_prices(120,ctx)==[130,140,150]
    assert target_prices(151,ctx) is None
    h=bars([[102,104,90,102,1]],freq='h');ctx=context(h.index[0])
    opts=replace(Components(),entry_b=False)
    rows,_=generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=2),opts)
    minute=bars([[102,103,101,102,1]]);minute.index+=pd.Timedelta(hours=1)
    assert simulate_trade(minute,rows[0])[0] is None
    rows,_=generate_candidates(h,[ctx],h.index[0],h.index[-1]+pd.Timedelta(hours=2),replace(opts,rr=False))
    assert simulate_trade(minute,rows[0])[0] is not None


def test_history_context_and_signals_unchanged_after_future_mutation():
    n=240*180;i=np.arange(n);center=100+10*np.sin(i/2000)+5*np.sin(i/240)
    raw=pd.DataFrame(dict(open=center,high=center+1,low=center-1,close=center,volume=np.ones(n)),
                     index=pd.date_range('2020-01-01',periods=n,freq='min',tz='UTC'))
    cut=240*140
    _,_,full,_=build_context(raw)
    h,_,short,_=build_context(raw.iloc[:cut])
    end=raw.index[cut]
    assert _clean([c for c in full if c['time']<=end])==_clean(short)
    mutated=raw.copy();mutated.iloc[cut:,:4]*=4
    _,_,changed,_=build_context(mutated)
    assert _clean([c for c in changed if c['time']<=end])==_clean(short)
    opts=replace(Components(),trend=False,skips=False,rr=False)
    assert _clean(generate_candidates(h,full,h.index[0],end,opts))==_clean(generate_candidates(h,short,h.index[0],end,opts))
    for c in short:
        if c['trendline']:
            assert c['trendline']['start']<=c['time']
        for z in c['zones']:
            assert all(v['confirmed']<=c['time'] for v in z['visits'])


def test_entry_b_requires_vegas_confirmation_and_breakout_volume():
    h=bars([[100,104,98,102,1]],freq='h');ctx=context(h.index[0])
    ctx['vegas']={'fast':dict(lo=99,hi=101,close_below=False),'slow':dict(lo=80,hi=85,close_below=False)}
    ctx['vegas_confirmed']=True
    ctx['breakouts']=[dict(pos=0,volume=10,median=10)]
    opts=replace(Components(),entry_a=False)
    end=h.index[-1]+pd.Timedelta(hours=2)
    assert not generate_candidates(h,[ctx],h.index[0],end,opts)[0]
    rows,_=generate_candidates(h,[ctx],h.index[0],end,replace(opts,volume=False))
    assert rows[0]['type']=='B'
    ctx['breakouts'][0]['volume']=11
    assert generate_candidates(h,[ctx],h.index[0],end,opts)[0]
    ctx['vegas_confirmed']=False
    assert not generate_candidates(h,[ctx],h.index[0],end,opts)[0]
    ctx['vegas_confirmed']=True;ctx['vegas']['fast']['close_below']=True
    assert not generate_candidates(h,[ctx],h.index[0],end,opts)[0]


def test_breakdown_expiry_and_historical_volume_only():
    h=bars([[100,100,98,100,5]]+[[100,100,99.5,100,1]]*6+[[100,104,100,102,1]],freq='h')
    ctx=context(h.index[0]);opts=replace(Components(),entry_b=False)
    end=h.index[-1]+pd.Timedelta(hours=2)
    assert not generate_candidates(h,[ctx],h.index[0],end,opts)[0]
    h=h.iloc[[0,1,2,3,4,5,7]].copy();h.index=pd.date_range('2021-09-01',periods=7,freq='h',tz='UTC')
    ctx['zones'][0]['visits']=[dict(confirmed=h.index[0]-pd.Timedelta(hours=1),volume=10),dict(confirmed=end,volume=1000)]
    rows,_=generate_candidates(h,[ctx],h.index[0],end,opts)
    assert rows[0]['volume_ratio']==.5 and rows[0]['low_volume_break']


def test_gap_below_stop_cannot_be_rescued_by_entry_slippage():
    b=bars([[89.99,92,88,91,1]])
    trade,marks=simulate_trade(b,candidate(b))
    assert trade is None and marks is None


def test_funding_during_missing_minutes_settles_at_next_observed_open():
    b=bars([[100,101,99,100,1],[100,101,99,100,1],[102,103,101,102,1]])
    funding=pd.Series([.001],index=[b.index[1]])
    b=b.iloc[[0,2]]
    t,_=simulate_trade(b,candidate(b),funding=funding,risk=dict(fee_rate=0,slippage_rate=0))
    assert t['funding']==pytest.approx(.102)
    assert t['missing_minutes']==1


def test_cli_window_override_keeps_defaults_and_cap():
    from scripts.run_task21 import parse_args, START, END, CAP, ROOT
    defaults= parse_args([])
    assert (defaults.start,defaults.end,defaults.cap)==(START,END,CAP)
    assert defaults.output==ROOT/'reports/mtf_long_v1'
    args=parse_args(['--start','2018-07-01','--end','2018-08-01','--out','reports/example'])
    assert args.start==pd.Timestamp('2018-07-01',tz='UTC')
    assert args.end==pd.Timestamp('2018-08-01',tz='UTC')
    assert args.cap==pd.Timestamp('2018-08-31',tz='UTC')
    assert str(args.output)=='reports/example'
    with pytest.raises(SystemExit):
        parse_args(['--start','2022-03-01','--end','2022-02-01'])
