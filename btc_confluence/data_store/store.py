"""Parquet storage + bar loading API (GrokBot).

Public interface
- read(path) / write(df, path)                   : parquet IO (atomic write)
- load_bars(cfg, timeframe, start=None, end=None) : closed OHLCV bars of any TF ('1m','5m','15m','1h','4h','1d'),
                                                   UTC open-time index, resampled from the base store
- load_oi_metrics(cfg)                            : USD-M OI snapshots (index = snapshot_time UTC)
- study_window(cfg, months=None)                  : (start, is_end, end) of the main IS/OOS study
"""
from __future__ import annotations
from pathlib import Path
import pandas as pd


def read(path) -> pd.DataFrame | None:
    return pd.read_parquet(path) if Path(path).exists() else None


def write(df: pd.DataFrame, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp.parquet")
    df.to_parquet(tmp)
    tmp.replace(path)


def _tf_ms(tf: str) -> int:
    return int(pd.Timedelta(tf.replace("m", "min") if tf.endswith("m") else tf).total_seconds() * 1000)


def load_bars(cfg: dict, timeframe: str = "5m", start=None, end=None) -> pd.DataFrame:
    """Closed bars for [start, end) at `timeframe`. 5m-multiples load from the 5m store, others from 1m."""
    from ..core.config import resolve
    from .clean import resample_closed
    d = cfg["data"]
    tf_ms = _tf_ms(timeframe)
    if tf_ms % d["interval_ms"] == 0:
        src, src_ms = resolve(d["raw_path"]), d["interval_ms"]
    else:
        src, src_ms = resolve(d["raw_1m_path"]), d["base_interval_ms"]
    filters = []
    if start is not None:
        filters.append(("open_time", ">=", pd.Timestamp(start)))
    if end is not None:
        filters.append(("open_time", "<", pd.Timestamp(end)))
    df = pd.read_parquet(src, filters=filters or None)
    if "n_base" in df.columns:
        df = df.drop(columns="n_base")
    if tf_ms == src_ms:
        return df
    pd_rule = timeframe.replace("m", "min") if timeframe.endswith("m") else timeframe
    return resample_closed(df, pd_rule, src_ms)


def load_oi_metrics(cfg: dict) -> pd.DataFrame:
    from ..core.config import resolve
    return pd.read_parquet(resolve(cfg["data"]["futures_metrics_path"]))


def study_window(cfg: dict, months: int | None = None):
    """(start, is_end, end) of the main study; IS = first round(months*in_sample_fraction) months."""
    end = pd.Timestamp(cfg["data"]["end_utc"])
    months = months or cfg["data"]["history_months"]
    start = end - pd.DateOffset(months=months)
    is_end = start + pd.DateOffset(months=round(months * cfg["split"]["in_sample_fraction"]))
    return start, is_end, end
