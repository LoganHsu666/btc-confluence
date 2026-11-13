"""Offline benchmark: PYTHONPATH=. .venv/bin/python tests/strategies/profile_ablation.py"""
import time, json, warnings, resource
import numpy as np
import pandas as pd
import yaml
from btc_confluence.strategies import MTFConfluenceStrategy
from btc_confluence.evaluation import ablation_study
warnings.filterwarnings('ignore')
with open('config.yaml') as f: cfg=yaml.safe_load(f)
n=110000
rng=np.random.default_rng(42)
close=30000*np.exp(np.cumsum(rng.normal(0,.001,n)))
idx=pd.date_range('2020-01-01',periods=n,freq='15min',tz='UTC')
bars=pd.DataFrame(dict(open=close,high=close*1.0015,low=close*.9985,close=close,volume=rng.uniform(1,100,n)),index=idx)
oi=pd.DataFrame({'sum_open_interest':100000+np.cumsum(rng.normal(0,100,n))},index=idx)
aux={'timeframe':'15m','oi':oi}
s=MTFConfluenceStrategy(cfg)
t=time.perf_counter(); f=s.precompute(bars,aux)
print(json.dumps(dict(stage='precompute',seconds=time.perf_counter()-t,bars=n)),flush=True)
t=time.perf_counter(); out=s.generate_signals(bars,aux,f)
print(json.dumps(dict(stage='signals_cached',seconds=time.perf_counter()-t,n=len(out))),flush=True)
del f,out
start=time.perf_counter()
out=ablation_study(bars,aux,cfg,idx[0],idx[-1]+pd.Timedelta(minutes=15),MTFConfluenceStrategy)
print(json.dumps(dict(stage='ablation',seconds=time.perf_counter()-start,variants=out['n_variants_tested'],peak_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)),flush=True)
