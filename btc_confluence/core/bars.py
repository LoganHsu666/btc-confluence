"""Timeframe utilities shared by data_* and strategies/ (GrokBot). Pure pandas, no other internal imports.

Supported TFs: 1m 5m 15m 30m 1h 2h 4h 1d 1w (Monday 00:00 UTC, as Binance) 1M (calendar month, UTC).
- tf_to_rule(tf)                          -> pandas resample rule
- tf_to_ms(tf)                            -> nominal length in ms (1M = 30 days, nominal only)
- period_end(index, tf)                   -> close time of each bar (exact for 1w/1M)
- resample_closed(df, rule_or_tf, base_ms) : aggregate to higher TF, closed periods only
- align_htf_to_base(htf, base_index, rule_or_tf, base_ms): map HTF values onto lower-TF bars without lookahead
"""
from __future__ import annotations
import pandas as pd

_CAL = {"1w": "W-MON", "1W": "W-MON", "1M": "MS", "1mo": "MS"}


def tf_to_rule(tf: str) -> str:
    if tf in _CAL:
        return _CAL[tf]
    if tf in ("W-MON", "MS"):
        return tf
    if tf.endswith("min"):
        return tf
    return tf[:-1] + "min" if tf.endswith("m") else tf


def tf_to_ms(tf: str) -> int:
    r = tf_to_rule(tf)
    if r == "W-MON":
        return 7 * 86_400_000
    if r == "MS":
        return 30 * 86_400_000
    return int(pd.Timedelta(r).total_seconds() * 1000)


def period_end(index: pd.DatetimeIndex, tf: str) -> pd.DatetimeIndex:
    r = tf_to_rule(tf)
    if r == "MS":
        return index + pd.offsets.MonthBegin(1)
    if r == "W-MON":
        return index + pd.Timedelta(days=7)
    return index + pd.Timedelta(r)


def resample_closed(df: pd.DataFrame, rule: str, base_ms: int = 300_000, allow_partial_if_ended: bool = True) -> pd.DataFrame:
    """Aggregate base bars into a higher TF, UTC-aligned, labelled by OPEN time.

    A higher-TF bar is emitted only if it is CLOSED: either it contains every expected base bar, or (history with
    exchange outages; calendar months) the period has ended, i.e. the base data reaches the period end.
    The still-forming last period is never emitted. Column n_base = number of base bars aggregated.
    """
    r = tf_to_rule(rule)
    spec = {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
    for c in ("quote_volume", "trades", "taker_buy_base", "taker_buy_quote"):
        if c in df.columns:
            spec[c] = "sum"
    agg = df.resample(r, label="left", closed="left").agg(spec)
    agg["n_base"] = df["close"].resample(r, label="left", closed="left").count()
    ends = period_end(agg.index, r)
    expected = ((ends - agg.index) / pd.Timedelta(milliseconds=base_ms)).astype("int64")
    complete = agg["n_base"].to_numpy() == expected.to_numpy()
    if allow_partial_if_ended and len(df):
        last_base_close = df.index[-1] + pd.Timedelta(milliseconds=base_ms)
        period_ended = ends <= last_base_close
        keep = complete | (period_ended & (agg["n_base"].to_numpy() > 0))
    else:
        keep = complete
    out = agg[keep].dropna(subset=["open"])
    if "trades" in out.columns:
        out["trades"] = out["trades"].astype("int64")
    return out


def align_htf_to_base(htf: pd.DataFrame, base_index: pd.DatetimeIndex, rule: str, base_ms: int = 300_000) -> pd.DataFrame:
    """Map higher-TF values onto lower-TF bars with NO lookahead.

    An HTF bar opening at T closes at period_end(T). It becomes known at the close of the last base bar inside it
    (open = period_end - base). A decision on base bar t (taken at t's close) may use HTF bars with close <= t's close.
    """
    avail = htf.copy()
    avail.index = period_end(htf.index, rule) - pd.Timedelta(milliseconds=base_ms)
    avail = avail[~avail.index.duplicated(keep="last")]
    return avail.reindex(base_index, method="ffill")
