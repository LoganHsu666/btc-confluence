"""Kline cleaning / UTC alignment / dedup — the SINGLE cleaning path used by both backtest and live (GrokBot).

Rules
- All timestamps are UTC. Index = kline OPEN time (tz-aware UTC), aligned to the interval grid.
- Rows whose open time is off the grid (known Binance 2017-12 quirk) are snapped down to the grid (logged).
- Duplicates on open time: keep the LAST occurrence (latest update of the same bar wins).
- Only CLOSED bars are kept: a bar is closed iff open_time + interval <= now (or the WS 'x' flag is true).
- Gaps are NOT forward-filled (no fabricated prices); they are reported in a gap report.
"""
from __future__ import annotations
import pandas as pd
import numpy as np

KLINE_COLS = ["open_time", "open", "high", "low", "close", "volume", "close_time",
              "quote_volume", "trades", "taker_buy_base", "taker_buy_quote", "ignore"]
NUM_COLS = ["open", "high", "low", "close", "volume", "quote_volume", "taker_buy_base", "taker_buy_quote"]
OUT_COLS = ["open", "high", "low", "close", "volume", "quote_volume", "trades", "taker_buy_base", "taker_buy_quote"]


def _to_ms(x: pd.Series) -> pd.Series:
    x = pd.to_numeric(x)
    # data.binance.vision spot archives switched to microseconds in 2025
    return np.where(x > 10**14, x // 1000, x).astype("int64")


def raw_to_frame(rows) -> pd.DataFrame:
    """Binance kline array rows (REST/archive) -> typed DataFrame with open_time_ms column."""
    df = pd.DataFrame(rows, columns=KLINE_COLS[: len(rows[0])] if len(rows) else KLINE_COLS)
    if df.empty:
        return pd.DataFrame(columns=["open_time_ms"] + OUT_COLS)
    df["open_time_ms"] = _to_ms(df["open_time"])
    for c in NUM_COLS:
        df[c] = pd.to_numeric(df[c], errors="coerce").astype("float64")
    df["trades"] = pd.to_numeric(df["trades"], errors="coerce").fillna(0).astype("int64")
    return df[["open_time_ms"] + OUT_COLS]


def clean_klines(df: pd.DataFrame, interval_ms: int, now_ms: int | None = None, logger=None) -> pd.DataFrame:
    """Input: frame with open_time_ms + OHLCV. Output: UTC-indexed, aligned, deduped, closed-only, sorted."""
    if df.empty:
        out = pd.DataFrame(columns=OUT_COLS)
        out.index = pd.DatetimeIndex([], tz="UTC", name="open_time")
        return out
    d = df.copy()
    d["open_time_ms"] = d["open_time_ms"].astype("int64")
    off = d["open_time_ms"] % interval_ms != 0
    if off.any():
        # Binance history contains periods (e.g. 2017-12-04..2017-12-18) whose open times are shifted by a few seconds
        # (06:00:20.799). They are SNAPPED down to the grid; if a proper on-grid row exists for the same slot it wins.
        if logger:
            ex = pd.to_datetime(d.loc[off, "open_time_ms"].head(3), unit="ms", utc=True).tolist()
            logger.warning("snapping %d off-grid rows to the %dms grid, e.g. %s", int(off.sum()), interval_ms, ex)
        d["_ongrid"] = (~off).astype(int)
        d["open_time_ms"] = d["open_time_ms"] - d["open_time_ms"] % interval_ms
        d = d.sort_values(["open_time_ms", "_ongrid"], kind="stable").drop(columns="_ongrid")
    if now_ms is not None:
        d = d[d["open_time_ms"] + interval_ms <= now_ms]          # closed bars only
    d = d.dropna(subset=["open", "high", "low", "close"])
    bad = (d["high"] < d[["open", "close", "low"]].max(axis=1)) | (d["low"] > d[["open", "close", "high"]].min(axis=1))
    if bad.any() and logger:
        logger.warning("dropping %d rows with inconsistent OHLC", int(bad.sum()))
    d = d[~bad]
    d = d.drop_duplicates(subset="open_time_ms", keep="last").sort_values("open_time_ms")
    d.index = pd.to_datetime(d["open_time_ms"], unit="ms", utc=True)
    d.index.name = "open_time"
    return d[OUT_COLS]


def merge_klines(existing: pd.DataFrame | None, new: pd.DataFrame) -> pd.DataFrame:
    """Merge two cleaned frames; new rows overwrite old rows with the same open time."""
    if existing is None or existing.empty:
        return new.sort_index()
    out = pd.concat([existing, new])
    out = out[~out.index.duplicated(keep="last")].sort_index()
    return out


def gap_report(df: pd.DataFrame, interval_ms: int) -> dict:
    if df.empty:
        return {"rows": 0, "gaps": []}
    step = pd.Timedelta(milliseconds=interval_ms)
    diffs = df.index.to_series().diff()
    gaps = diffs[diffs > step]
    items = [{"after": str(ts - d), "before": str(ts), "missing_bars": int(d / step) - 1} for ts, d in gaps.items()]
    return {"rows": int(len(df)), "start": str(df.index[0]), "end": str(df.index[-1]),
            "n_gaps": len(items), "missing_bars_total": int(sum(i["missing_bars"] for i in items)), "gaps": items[:200]}


# Re-exported for backwards compatibility; implementation lives in core.bars (shared, dependency-free).
from ..core.bars import resample_closed, align_htf_to_base  # noqa: E402,F401
