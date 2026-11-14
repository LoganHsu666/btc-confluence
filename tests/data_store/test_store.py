import logging

import pandas as pd
import pytest

from btc_confluence.core.config import load_config
from btc_confluence.data_store import store
from btc_confluence.data_store.clean import clean_klines, raw_to_frame
from btc_confluence.data_ingest import updater


@pytest.mark.parametrize('tf,minutes', [('1m', 1), ('15m', 15), ('1h', 60), ('4h', 240), ('1d', 1440)])
def test_all_timeframes_use_only_minute_store(tmp_path, tf, minutes):
    cfg = load_config()
    path = tmp_path / 'minute.parquet'
    cfg['data']['raw_path'] = str(path)
    cfg['data']['raw_1m_path'] = str(tmp_path / 'must_not_read.parquet')
    idx = pd.date_range('2024-01-01', periods=1441, freq='min', tz='UTC', name='open_time')
    bars = pd.DataFrame(dict(open=10., high=12., low=9., close=11., volume=1.), index=idx)
    store.write(bars, path)
    out = store.load_bars(cfg, tf, idx[0], idx[-1])
    assert len(out) == 1440 // minutes
    assert (out.volume == minutes).all()
    pd.testing.assert_frame_equal(store.load_bars(cfg), store.load_bars(cfg, '15m'))


def test_incremental_writes_only_minute_store(tmp_path, monkeypatch):
    cfg = load_config()
    path = tmp_path / 'minute.parquet'
    cfg['data']['raw_path'] = str(path)
    t = int(pd.Timestamp('2024-01-01', tz='UTC').timestamp() * 1000)
    def row(ts):
        return [ts, 10., 12., 9., 11., 1., ts + 59999, 1., 1, 0., 0., 0]
    store.write(clean_klines(raw_to_frame([row(t)]), 60000), path)
    monkeypatch.setattr(updater.time, 'time', lambda: (t + 120000) / 1000)
    monkeypatch.setattr(updater.binance_rest, 'fetch_klines', lambda *a: (raw_to_frame([row(t + 60000)]), 'offline'))
    assert updater.update_klines(cfg, logging.getLogger('test')) == 1
    assert len(store.read(path)) == 2
    assert list(tmp_path.iterdir()) == [path]
    assert updater.update_klines(cfg, logging.getLogger('test')) == 0
