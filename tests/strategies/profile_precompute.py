"""Offline benchmark: PYTHONPATH=. .venv/bin/python tests/strategies/profile_precompute.py 115000"""
import sys, time, resource, json
import numpy as np
import pandas as pd
import yaml
from btc_confluence.strategies import ConfluenceStrategy
def main():
    n = int(sys.argv[1])
    with open('config.yaml') as stream:
        cfg = yaml.safe_load(stream)
    rng = np.random.default_rng(42)
    close = 30000*np.exp(np.cumsum(rng.normal(0, .001, n)))
    idx = pd.date_range('2020-01-01', periods=n, freq='5min', tz='UTC')
    bars = pd.DataFrame({'open': close, 'high': close*1.0015, 'low': close*.9985, 'close': close, 'volume': rng.uniform(1,100,n)}, index=idx)
    oi = pd.DataFrame({'sum_open_interest': 100000+np.cumsum(rng.normal(0, 100, n))}, index=idx)
    s = ConfluenceStrategy(cfg)
    start = time.perf_counter()
    f = s.precompute(bars, {'oi': oi, 'timeframe': '5m'})
    elapsed = time.perf_counter()-start
    print(json.dumps({'bars':n, 'seconds': elapsed, 'bars_per_second':n/elapsed, 'peak_rss_mib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024, 'zones':sum(map(len,f.zones)), 'oi':True}), flush=True)

if __name__ == "__main__":
    main()
