"""Timeframe utilities shared by data/ and strategies/ (GrokBot). Pure pandas, no other internal imports.

- tf_to_rule("5m") -> "5min"
- resample_closed(df, rule, base_ms)      : aggregate to higher TF, closed periods only
- align_htf_to_base(htf, base_index, rule, base_ms): map HTF values onto lower-TF bars without lookahead
"""
from __future__ import annotations
import pandas as pd


def tf_to_rule(tf: str) -> str:
    return tf[:-1] + "min" if tf.endswith("m") else tf


def tf_to_ms(tf: str) -> int:
    return int(pd.Timedelta(tf_to_rule(tf)).total_seconds() * 1000)


def resample_closed(df: pd.DataFrame, rule: str, base_ms: int = 300_000, allow_partial_if_ended: bool = True) -> pd.DataFrame:
    """Aggregate base bars (1m or 5m) into a higher TF ('5m','15m','1h','4h','1d'), UTC-aligned, labelled by OPEN time.

    A higher-TF bar is emitted only if it is CLOSED: either it contains every expected base bar, or (history with
    exchange outages) the period has ended, i.e. the data already contains a base bar at/after the period end.
    The still-forming last period is therefore never emitted. Columns: OHLCV (+quote_volume/trades/taker_* if
    present) and n_base (number of base bars aggregated). Map onto a lower TF with `align_htf_to_base`.
    """
    spec = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    for c in ("quote_volume", "trades", "taker_buy_base", "taker_buy_quote"):
        if c in df.columns:
            spec[c] = "sum"
    agg = df.resample(rule, label="left", closed="left").agg(spec)
    agg["n_base"] = df["close"].resample(rule, label="left", closed="left").count()
    expected = int(pd.Timedelta(rule) / pd.Timedelta(milliseconds=base_ms))
    complete = agg["n_base"] == expected
    if allow_partial_if_ended and len(df):
        last_base_close = df.index[-1] + pd.Timedelta(milliseconds=base_ms)
        period_ended = (agg.index + pd.Timedelta(rule)) <= last_base_close
        keep = complete | (period_ended & (agg["n_base"] > 0))
    else:
        keep = complete
    out = agg[keep].dropna(subset=["open"])
    if "trades" in out.columns:
        out["trades"] = out["trades"].astype("int64")
    return out


def align_htf_to_base(htf: pd.DataFrame, base_index: pd.DatetimeIndex, rule: str, base_ms: int = 300_000) -> pd.DataFrame:
    """Map higher-TF values onto 5m bars with NO lookahead.

    HTF bar opening at T closes at T+rule. On the 5m grid, the last 5m bar inside it opens at T+rule-5m and
    closes at T+rule, so the HTF value becomes known from that 5m bar's close; a decision on 5m bar t (taken at
    t's close) may use HTF bars whose close <= t_close, i.e. HTF open <= t + 5m - rule.
    """
    avail = htf.copy()
    avail.index = avail.index + pd.Timedelta(rule) - pd.Timedelta(milliseconds=base_ms)  # stamp at last 5m bar
    return avail.reindex(base_index, method="ffill")
