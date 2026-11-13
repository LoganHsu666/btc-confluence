import pandas as pd
import pytest
import yaml
from btc_confluence.indicators import swing_points
from btc_confluence.levels import *

def config():
    with open('config.yaml') as f:
        return yaml.safe_load(f)

def bars(n=20):
    return pd.DataFrame({'open':100.,'high':101.,'low':99.,'close':100.,'volume':10.},index=pd.date_range('2024-01-01',periods=n,freq='5min',tz='UTC'))

def test_floor_previous_calendar_day():
    b=bars(600)
    f=floor_pivots(b)
    assert f.iloc[:288].isna().all().all()
    assert f.iloc[288].P==100
    assert f.iloc[288].R1==101
    b.iloc[288:,b.columns.get_loc('high')]=1000
    assert floor_pivots(b).iloc[288].R1==101
    assert len(floor_pivot_bands(f.iloc[288]))==7

def test_swings_incremental_fib():
    s=pd.Series([5,2,6,3,7,1,8,4])
    e=swing_points(s+1,s,1)
    cfg=config()['indicators']['swing_pivot']
    inc=SwingPivotBands(e,cfg)
    fib=FibonacciBands(e,[.5])
    for t in range(len(s)):
        assert inc.bands(t)==swing_pivot_bands(e,t,cfg)
        assert fib.bands(t)==fib_bands(e,t,[.5])
        assert swing_pivot_bands(e[e.confirm_pos<=t],t,cfg)==inc.bands(t)
    assert fib_bands(e,0,[.5])==[]
    assert len(vegas_bands(dict(tunnel_lo=2,tunnel_hi=3,ema_fast=2,ema_slow=3)))==2

def test_profile_prefix_rolling_and_conservation():
    b=bars()
    b['low']=range(90,110)
    b['high']=b.low+3
    profile=RollingVolumeProfile(4,.01,.3)
    for t,(_,row) in enumerate(b.iterrows()):
        profile.update(row)
        assert sum(profile.hist.values())==pytest.approx(min(t+1,4)*10)
        assert profile.bands()==volume_profile_bands(b.iloc[:t+1],t,4,.01,.3)
        assert profile.bands()==volume_profile_bands(b,t,4,.01,.3)

def test_liquidation_lag_removal_reduction():
    b=bars(10)
    cfg=config()['liquidation'] | {'leverage_tiers':[10], 'leverage_weights':[1.], 'cluster_quantile':0.}
    oi=pd.DataFrame({'sum_open_interest':[100.,120.,110.]},index=b.index[[0,2,4]])
    est=LiquidationEstimator(cfg,oi)
    for i in range(2):
        assert est.step(b.iloc[i])==[]
    bands=est.step(b.iloc[2])
    assert {x.side for x in bands}=={'long_liq','short_liq'}
    before=sum(x.weight for x in bands)
    est.step(b.iloc[3])
    after=est.step(b.iloc[4])
    assert sum(x.weight for x in after)<before-9
    row=b.iloc[5].copy()
    row['low']=89
    row['high']=111
    assert est.step(row)==[]
    assert LiquidationEstimator(cfg).step(b.iloc[0])==[]
    delayed=LiquidationEstimator(cfg | {'availability_lag_bars':2},oi)
    assert all(delayed.step(b.iloc[i])==[] for i in range(3))
    assert delayed.step(b.iloc[3])

def test_liquidation_prefixes():
    b=bars(20)
    oi=pd.DataFrame({'sum_open_interest':[100.,110.,120.]},index=b.index[[1,5,12]])
    cfg=config()['liquidation']
    full=LiquidationEstimator(cfg,oi)
    expected=[full.step(r) for _,r in b.iterrows()]
    for k in [5,10,15]:
        est=LiquidationEstimator(cfg,oi.iloc[:2] if k<=12 else oi)
        assert [est.step(r) for _,r in b.iloc[:k].iterrows()]==expected[:k]

def test_swing_decay_and_fibonacci_direction():
    e=pd.DataFrame({'confirm_pos':[2,4], 'pivot_pos':[1,3], 'kind':['low','high'],'price':[80.,120.]})
    cfg=config()['indicators']['swing_pivot']
    assert fib_bands(e,3,[.5])==[]
    assert fib_bands(e,4,[.25])[0].price==110
    e['kind']=['high','low']
    e['price']=[120.,80.]
    assert fib_bands(e,4,[.25])[0].price==90
    early=swing_pivot_bands(e,4,cfg)
    later=swing_pivot_bands(e,4+cfg['time_decay_half_life_bars'],cfg)
    assert sum(x.weight for x in later)==pytest.approx(sum(x.weight for x in early)/2)
    assert all(x.weight==0 for x in swing_pivot_bands(e,1_000_000,cfg))

def test_liquidation_coarse_cadence_and_exact_price_removal():
    cfg=config()['liquidation'] | {'leverage_tiers':[10], 'leverage_weights':[1.], 'cluster_quantile':0.}
    b=bars(6)
    oi=pd.DataFrame({'sum_open_interest':[100.,105.,120.,130.]},index=b.index[:4])
    est=LiquidationEstimator(cfg,oi,bar_ms=900_000)
    # First 15m close: snapshots through 00:00 are available (lag = 15m).
    assert est.step(b.iloc[0])==[]
    row=b.iloc[3].copy()
    result=est.step(row)
    assert sum(x.weight for x in result)==pytest.approx(30)
    long_price=100*(1-1/10+cfg['maintenance_margin'])
    row=b.iloc[4].copy()
    row['low']=long_price+0.001
    assert any(x.side=='long_liq' for x in est.step(row))
    row=b.iloc[5].copy()
    row['low']=long_price
    assert all(x.side!='long_liq' for x in est.step(row))

def test_new_liquidation_positions_are_created_at_close():
    cfg=config()['liquidation'] | {'leverage_tiers':[10], 'leverage_weights':[1.], 'cluster_quantile':0.}
    b=bars(3)
    e=LiquidationEstimator(cfg)
    e.step(b.iloc[0],oi_value=100)
    wide=b.iloc[1].copy()
    wide['low'],wide['high']=1,200
    assert len(e.step(wide,oi_value=120))==2
    e.step(b.iloc[2],oi_value=0)
    assert not e.book


def test_floor_does_not_reuse_stale_missing_day():
    b=bars(900)
    b=b[~(b.index.normalize()==pd.Timestamp('2024-01-02',tz='UTC'))]
    f=floor_pivots(b)
    assert f.loc['2024-01-03'].isna().all().all()

def test_swing_single_linkage_and_keep_last():
    e=pd.DataFrame({'confirm_pos':[1,2,3,4], 'pivot_pos':[0,1,2,3],
                    'kind':['low','high','low','high'], 'price':[100.,100.29,100.58,110.]})
    cfg=config()['indicators']['swing_pivot']
    out=swing_pivot_bands(e,3,cfg)
    assert len(out)==1
    assert out[0].label=='A:mixed'
    assert (out[0].lo,out[0].hi)==(100.,100.58)
    assert len(swing_pivot_bands(e,4,cfg))==2
    out=swing_pivot_bands(e,4,cfg | {'keep_last_m':1})
    assert len(out)==1 and out[0].price==110


def test_vegas_selected_point_bands_only():
    row = dict(tunnel_lo=100, tunnel_hi=110, ema_fast=110, ema_slow=100, ema_filter=90)
    bands = vegas_bands(row, ['ema_slow'])
    assert [(b.lo, b.hi, b.label) for b in bands] == [(100, 100, 'vegas:ema_slow')]
    assert all(b.lo == b.hi for b in vegas_bands(row))
    assert vegas_bands(row, []) == []
