import numpy as np
import pandas as pd
from btc_confluence.indicators import *

def test_sanity():
    s=pd.Series([10.]*20)
    assert ema(s,3).eq(10).all()
    assert macd(s,3,5,2).eq(0).all().all()
    assert kdj(s,s,s).eq(50).all().all()
    assert atr(s+1,s-1,s,3).iloc[2:].eq(2).all()
    assert bars_since(pd.Series([False,True,False,True])).tolist()[1:]==[0,1,0]

def test_swings_ties_and_divergence():
    low=pd.Series([5,3,3,5,2,5,6],index=pd.date_range('2024-01-01',periods=7,tz='UTC'))
    high=low+1
    e=swing_points(high,low,1)
    lows=e[e.kind=='low']
    assert lows.pivot_pos.tolist()==[1,4]
    assert lows.confirm_pos.tolist()==[2,5]
    m=pd.Series([0,-3,0,0,-1,0,0],index=low.index)
    d=macd_divergence(low,high,low,m,1,10)
    assert np.flatnonzero(d.bull_div).tolist()==[5]
    for k in range(1,len(low)+1):
        pd.testing.assert_frame_equal(macd_divergence(low.iloc[:k],high.iloc[:k],low.iloc[:k],m.iloc[:k],1,10),d.iloc[:k])

def test_indicator_prefixes():
    s=pd.Series(np.random.default_rng(8).uniform(10,20,100))
    funcs=[lambda x:macd(x,3,7,2),lambda x:kdj(x+1,x-1,x),lambda x:vegas(x,3,7,12),lambda x:atr(x+1,x-1,x,4)]
    for f in funcs:
        full=f(s)
        for k in (1,7,40):
            if isinstance(full,pd.Series):
                pd.testing.assert_series_equal(f(s.iloc[:k]),full.iloc[:k])
            else:
                pd.testing.assert_frame_equal(f(s.iloc[:k]),full.iloc[:k])

def test_bear_divergence_and_lookback():
    high=pd.Series([5,8,5,6,9,5,4])
    low=high-1
    m=pd.Series([0,3,0,0,1,0,0])
    assert macd_divergence(low,high,low,m,1,3).bear_div.iloc[5]
    assert not macd_divergence(low,high,low,m,1,2).bear_div.any()
    assert swing_points(high.iloc[:2],low.iloc[:2],1).empty
    assert np.isnan(bars_since(pd.Series([False])).iloc[0])
