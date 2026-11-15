"""Research-only causal provenance and minute ordering checks."""
import json
import numpy as np
import pandas as pd
from scripts.task20_entry_volume import histories, event_features, freeze, visit_record, outcome
from btc_confluence.core.config import load_config
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy


def synthetic():
    idx=pd.date_range('2020-01-01',periods=2400,freq='4h',tz='UTC')
    c=100*np.exp(np.cumsum(np.random.default_rng(0).normal(0,.025,len(idx))))
    return pd.DataFrame(dict(open=c,high=c*1.01,low=c*.99,close=c,volume=100+np.arange(len(idx))%71),index=idx)


def extract(b):
    c=dict(load_config()['false_breakdown_reclaim'],entry_tf='4h',level_tfs=['1d','4h'],direction_tf='1d',direction_filter=False,min_stop_pct=0.,level_generator='v2',min_tests=2)
    st=FalseBreakdownReclaimStrategy(c);features=st.precompute(b);sig=st.generate_signals(b,features=features)
    v,s,n=histories(b,'4h')
    return event_features(b,'4h',sig,v,s,n,features[1]),v,s


def clean(x):
    from btc_confluence.backtest import _clean
    return json.dumps(_clean(x),sort_keys=True,allow_nan=False)


def test_all_features_invariant_to_future_truncation_and_rewrite():
    b=synthetic();full,v,s=extract(b);assert full and any(v.values())
    n=1800;prefix,pv,ps=extract(b.iloc[:n]);assert prefix
    assert clean(prefix)==clean([e for e in full if e['time']<=b.index[n-1]])
    assert clean(ps)==clean(s[:len(ps)])
    # Each completed visit remains identical; unfinished visits are absent.
    for key,values in pv.items():
        assert clean(values)==clean([x for x in v[key] if x['end']<=b.index[n-1]+pd.Timedelta(hours=4)])
    changed=b.copy();changed.iloc[n:]=changed.iloc[n:]*3
    future,_,_=extract(changed)
    assert clean(prefix)==clean([e for e in future if e['time']<=b.index[n-1]])
    for e in full:
        assert all(x['end']<=e['break_time'] for x in e['prior_visits'])


def test_prior_visit_touch_low_volume_and_confirmation_cutoff():
    b=synthetic().iloc[:6].copy();b['low']=[102,99,98,100,102,103];b['high']=[104,101,101,102,105,106];b['volume']=[10,20,30,40,50,60]
    n=b.volume/10
    v=visit_record(b,n,b.index[1],b.index[5],1,99,101)
    assert v['touch_time']==b.index[2]
    assert v['touch_volume']==30 and v['touch_norm']==3
    assert v['volume_sum']==140 and v['leg_sum']==50
    assert visit_record(b,n,b.index[4],b.index[5],1,90,91) is None


def test_failed_test_not_in_history(monkeypatch):
    # Isolated endpoint + fixed ATR: support touch then close-through fails;
    # later resistance touch and one-ATR departure confirms exactly once.
    import scripts.task20_entry_volume as module
    idx=pd.date_range('2020-01-01',periods=6,freq='4h',tz='UTC')
    b=pd.DataFrame(dict(open=[103,100,98,100,98,97],high=[104,101,100,101,99,98],low=[102,99,97,99,97,96],close=[103,100,98,100,98,97],volume=[1,2,3,4,5,6]),index=idx)
    monkeypatch.setattr(module,'atr',lambda h,l,c,n:pd.Series(2.,index=c.index))
    def points(h,l,c,*args):
        if len(c)==6:return pd.DataFrame([dict(confirm_time=idx[0],price=100.)])
        return pd.DataFrame(columns=['confirm_time','price'])
    monkeypatch.setattr(module,'zigzag_points',points)
    visits,_,_=histories(b,'4h')
    assert len(visits[0])==1
    assert visits[0][0]['role']==-1
    assert visits[0][0]['start']==idx[3]
    assert visits[0][0]['end']==idx[4]+pd.Timedelta(hours=4)


def test_minute_stop_first_and_incomplete_horizon():
    idx=pd.date_range('2024-01-01',periods=360,freq='min',tz='UTC')
    b=pd.DataFrame(dict(open=100.,high=100.,low=100.,close=100.,volume=1.),index=idx)
    b.loc[idx[0],['high','low']]=[103,98]
    o=outcome(b,idx[0],100.,99.,99.1,6,'1h')
    assert o['hit1']==0 and o['hit2']==0 and o['stopped_first']==1
    assert o['false_reclaim']==1 and o['net_ret_pct']==-.3
    assert outcome(b.iloc[:-1],idx[0],100.,99.,99.1,6,'1h') is None


def test_is_thresholds_frozen_to_oos():
    from scripts.task20_entry_volume import FEATURES,SPLIT
    es=[dict({f:float(i) for f in FEATURES},reclaim_close=SPLIT-pd.Timedelta(days=1)) for i in range(6)]
    q=freeze(es)
    o=dict({f:1e9 for f in FEATURES},reclaim_close=SPLIT+pd.Timedelta(days=1))
    assert freeze(es+[o])==q
    assert o['buckets']['leg_norm']=='high'


def test_bootstrap_difference_units_and_identical_baseline(monkeypatch):
    import scripts.task20_entry_volume as module
    monkeypatch.setattr(module,'DRAWS',50)
    rng=np.random.default_rng(20)
    base=[dict(ret_pct=1.,hit1=0.) for _ in range(40)]
    row=[dict(ret_pct=2.,hit1=1.) for _ in range(35)]
    random=[dict(ret_pct=0.,hit1=0.) for _ in range(40)]
    r=module.bootstrap(row,base,random,rng)
    assert r['metrics']['ret_pct']['ci_all']==[1.,1.]
    assert r['metrics']['ret_pct']['ci_random']==[2.,2.]
    r=module.bootstrap(base,base,random,rng)
    assert r['metrics']['ret_pct']['ci_all']==[0.,0.]
