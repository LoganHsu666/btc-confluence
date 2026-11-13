"""Offline benchmark: PYTHONPATH=. .venv/bin/python tests/strategies/profile_mtf.py 110000"""
import json
import resource
import sys
from time import perf_counter
import numpy as np
import pandas as pd
import yaml
from btc_confluence.strategies import MTFConfluenceStrategy


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 110000
    with open('config.yaml') as stream:
        cfg = yaml.safe_load(stream)
    rng = np.random.default_rng(42)
    close = 30000*np.exp(np.cumsum(rng.normal(0, .001, n)))
    idx = pd.date_range('2020-01-01', periods=n, freq='15min', tz='UTC')
    bars = pd.DataFrame({'open': close, 'high': close*1.0015, 'low': close*.9985,
                         'close': close, 'volume': rng.uniform(1, 100, n)}, index=idx)
    oi = pd.DataFrame({'sum_open_interest': 100000+np.cumsum(rng.normal(0, 100, n))}, index=idx)
    start = perf_counter()
    features = MTFConfluenceStrategy(cfg).precompute(bars, {'oi': oi, 'timeframe': '15m'})
    elapsed = perf_counter()-start
    print(json.dumps({'bars': n, 'seconds': elapsed, 'oi': True,
                      'peak_rss_mib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,
                      'zones': sum(map(len, features.zones))}))


if __name__ == '__main__':
    main()
