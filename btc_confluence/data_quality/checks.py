"""Data quality checks (GrokBot). Pure functions on a cleaned OHLCV frame; JSON-serializable report.

quality_flags(df, interval_ms, cfg_q) -> DataFrame[bool flags] same index:
  - gap_before     : the bar follows a missing period (exchange downtime / archive hole)
  - spike_wick     : wick (high-low) > wick_k * rolling median range AND > wick_min_pct of price
  - return_outlier : |close/prev_close-1| > ret_k * rolling MAD-sigma
  - zero_volume    : volume == 0
  - volume_spike   : volume > vol_k * rolling median volume
  - partial_bar    : bar built from fewer base bars than expected (column n_base, if present)
quality_report(df, interval_ms, cfg_q) -> dict (counts, downtime periods list, worst spikes) — flags are informational:
nothing is deleted; strategies/backtests may choose to exclude flagged periods.
"""
from __future__ import annotations
import numpy as np
import pandas as pd

DEFAULTS = {"window": 288, "wick_k": 8.0, "wick_min_pct": 0.02, "ret_k": 10.0, "vol_k": 15.0, "downtime_min_bars": 3}


def _cfg(c):
    out = dict(DEFAULTS)
    out.update(c or {})
    return out


def quality_flags(df: pd.DataFrame, interval_ms: int, cfg_q: dict | None = None) -> pd.DataFrame:
    c = _cfg(cfg_q)
    w = c["window"]
    f = pd.DataFrame(index=df.index)
    step = pd.Timedelta(milliseconds=interval_ms)
    f["gap_before"] = df.index.to_series().diff().gt(step).to_numpy()
    rng = df["high"] - df["low"]
    med_rng = rng.rolling(w, min_periods=20).median().shift(1)  # past-only baseline
    f["spike_wick"] = ((rng > c["wick_k"] * med_rng) & (rng / df["close"] > c["wick_min_pct"])).to_numpy()
    ret = np.log(df["close"]).diff()
    mad = ret.abs().rolling(w, min_periods=20).median().shift(1) * 1.4826
    f["return_outlier"] = (ret.abs() > c["ret_k"] * mad).to_numpy()
    f["zero_volume"] = (df["volume"] <= 0).to_numpy()
    med_v = df["volume"].rolling(w, min_periods=20).median().shift(1)
    f["volume_spike"] = (df["volume"] > c["vol_k"] * med_v).to_numpy()
    if "n_base" in df.columns and len(df) > 1:
        expected = int(df["n_base"].mode().iloc[0])
        f["partial_bar"] = (df["n_base"] < expected).to_numpy()
    else:
        f["partial_bar"] = False
    return f.fillna(False)


def downtime_periods(df: pd.DataFrame, interval_ms: int, min_bars: int = 3) -> list[dict]:
    step = pd.Timedelta(milliseconds=interval_ms)
    s = df.index.to_series()
    d = s.diff()
    out = []
    for ts, gap in d[d > step].items():
        missing = int(gap / step) - 1
        if missing >= min_bars:
            out.append({"from": (ts - gap + step).isoformat(), "to": ts.isoformat(), "missing_bars": missing,
                        "hours": round(missing * interval_ms / 3.6e6, 2)})
    return out


def quality_report(df: pd.DataFrame, interval_ms: int, cfg_q: dict | None = None) -> dict:
    c = _cfg(cfg_q)
    f = quality_flags(df, interval_ms, c)
    rng_pct = (df["high"] - df["low"]) / df["close"]
    spikes = rng_pct[f["spike_wick"]].sort_values(ascending=False).head(10)
    by_year = f.groupby(f.index.year).sum().astype(int)
    return {
        "rows": int(len(df)), "start": df.index[0].isoformat() if len(df) else None,
        "end": df.index[-1].isoformat() if len(df) else None,
        "flag_counts": {k: int(v) for k, v in f.sum().items()},
        "flag_counts_by_year": {str(y): {k: int(v) for k, v in r.items()} for y, r in by_year.iterrows()},
        "downtime_periods": downtime_periods(df, interval_ms, c["downtime_min_bars"]),
        "largest_wicks": [{"time": t.isoformat(), "range_pct": round(float(v) * 100, 3)} for t, v in spikes.items()],
        "params": c,
    }
