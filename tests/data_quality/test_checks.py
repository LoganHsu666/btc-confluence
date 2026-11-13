import numpy as np
import pandas as pd
from btc_confluence.data_quality import quality_flags, quality_report


def test_flags_spike_gap_zero_volume():
    idx = pd.date_range("2024-01-01", periods=400, freq="5min", tz="UTC")
    idx = idx.delete(range(300, 310))
    n = len(idx)
    close = 100 + np.sin(np.arange(n) / 10)
    df = pd.DataFrame({"open": close, "high": close + 0.1, "low": close - 0.1, "close": close, "volume": 10.0}, index=idx)
    df.iloc[200, df.columns.get_loc("high")] = 130.0
    df.iloc[250, df.columns.get_loc("volume")] = 0.0
    f = quality_flags(df, 300_000)
    assert f["spike_wick"].iloc[200] and f["zero_volume"].iloc[250] and f["gap_before"].iloc[300]
    rep = quality_report(df, 300_000)
    assert rep["downtime_periods"][0]["missing_bars"] == 10
