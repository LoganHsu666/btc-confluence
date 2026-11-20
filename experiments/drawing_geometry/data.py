"""Load the two reviewed UM futures months and enforce the cutoff."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from .constants import (
    ALIGNMENT_CLOSE_MS_AS_WRITTEN,
    ALIGNMENT_OPEN_MS_AS_WRITTEN,
    BARS_PER_MONTH,
    CSV_SHA256,
    CUTOFF_CLOSE,
    CUTOFF_OPEN,
    FORBIDDEN_FROM,
    HEADER_CLOSE_MS,
    HEADER_OHLC,
    HEADER_OPEN_MS,
    INTERVAL_MS,
    SYMBOL,
)


class SourceError(ValueError):
    """Kline file is not the reviewed BTCUSDT UM 1h source."""


class CutoffError(ValueError):
    """Frame does not contain the required completed bar, or leaks later bars."""


def assert_clock_and_ms_are_one_cutoff() -> None:
    """Clock text and the official bar integers must be the same UTC instant.

    The integers printed in data_alignment.md section 3.1 are two hours later
    and must not replace this cutoff on a later run.
    """
    open_from_ms = pd.to_datetime(HEADER_OPEN_MS, unit="ms", utc=True)
    close_from_ms = pd.to_datetime(HEADER_CLOSE_MS, unit="ms", utc=True)
    if open_from_ms != CUTOFF_OPEN or close_from_ms != CUTOFF_CLOSE:
        raise CutoffError(
            "clock cutoff and official millisecond cutoff diverged; "
            "refusing to guess which 247712 bar is t"
        )
    written_open = pd.to_datetime(ALIGNMENT_OPEN_MS_AS_WRITTEN, unit="ms", utc=True)
    written_close = pd.to_datetime(ALIGNMENT_CLOSE_MS_AS_WRITTEN, unit="ms", utc=True)
    if written_open - CUTOFF_OPEN != pd.Timedelta(hours=2) or written_close - CUTOFF_CLOSE != pd.Timedelta(hours=2):
        raise CutoffError("alignment-note millisecond erratum is no longer a 2 hour shift")
    if written_open == CUTOFF_OPEN or written_close == CUTOFF_CLOSE:
        raise CutoffError("alignment-note integers must not be used as the cutoff")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def assert_source_name(path: Path) -> None:
    """Identity check before any bar is used. CSV files have no symbol column."""
    name = path.name
    upper = name.upper()
    if SYMBOL not in upper:
        raise SourceError(f"expected {SYMBOL} in filename, got {name}")
    if "SPOT" in upper:
        raise SourceError(f"spot file refused: {name}")
    if "ETHUSDT" in upper or "BTCUSD_" in upper:
        raise SourceError(f"unexpected contract in filename: {name}")
    if "1H" not in upper:
        raise SourceError(f"expected 1h filename, got {name}")


def _month_key(path: Path) -> str:
    stem = path.name
    if "2023-12" in stem:
        return "2023-12"
    if "2024-01" in stem:
        return "2024-01"
    raise SourceError(f"only the reviewed 2023-12 and 2024-01 months are allowed, got {path.name}")


def read_kline_csv(path: Path, *, check_hash: bool = True) -> pd.DataFrame:
    path = Path(path)
    assert_source_name(path)
    key = _month_key(path)
    if check_hash:
        actual = sha256_file(path)
        expected = CSV_SHA256[key]
        if actual != expected:
            raise SourceError(
                f"{path.name} sha256 {actual} != official zip-member {expected}. "
                "Refusing to relabel another file as UM BTCUSDT 1h."
            )
    frame = pd.read_csv(path)
    expected_cols = [
        "open_time", "open", "high", "low", "close", "volume", "close_time",
        "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore",
    ]
    if list(frame.columns) != expected_cols:
        raise SourceError(f"unexpected columns in {path.name}: {list(frame.columns)}")
    if len(frame) != BARS_PER_MONTH:
        raise SourceError(f"{path.name} has {len(frame)} rows, expected {BARS_PER_MONTH}")
    if frame.isna().any().any():
        raise SourceError(f"{path.name} contains nulls")
    diffs = frame["open_time"].diff().dropna()
    if not (diffs == INTERVAL_MS).all():
        raise SourceError(f"{path.name} is not a continuous 1h series")
    if (frame["high"] < frame["low"]).any() or (frame["high"] < frame["open"]).any() or (frame["high"] < frame["close"]).any():
        raise SourceError(f"{path.name} breaks OHLC bounds")
    if (frame["low"] > frame[["open", "close"]].min(axis=1)).any():
        raise SourceError(f"{path.name} has low above the body")
    frame = frame.copy()
    frame["open_dt"] = pd.to_datetime(frame["open_time"], unit="ms", utc=True)
    frame["close_dt"] = pd.to_datetime(frame["close_time"], unit="ms", utc=True)
    return frame


def load_reviewed_months(fixtures: Path, *, check_hash: bool = True) -> pd.DataFrame:
    """Both official months, including bars after the frame cutoff.

    Every load checks that the clock cutoff and the official bar integers are one instant.

    Callers that select pivots must pass the result through ``apply_cutoff``.
    """
    assert_clock_and_ms_are_one_cutoff()
    december = read_kline_csv(Path(fixtures) / "BTCUSDT-1h-2023-12.csv", check_hash=check_hash)
    january = read_kline_csv(Path(fixtures) / "BTCUSDT-1h-2024-01.csv", check_hash=check_hash)
    if int(january["open_time"].iloc[0] - december["open_time"].iloc[-1]) != INTERVAL_MS:
        raise SourceError("December and January are not continuous 1h UM bars")
    frame = pd.concat([december, january], ignore_index=True)
    if frame["open_time"].duplicated().any():
        raise SourceError("duplicate open times")
    frame = frame.set_index("open_dt").sort_index()
    hit = frame[
        (frame["open"] == HEADER_OHLC[0])
        & (frame["high"] == HEADER_OHLC[1])
        & (frame["low"] == HEADER_OHLC[2])
        & (frame["close"] == HEADER_OHLC[3])
    ]
    if len(hit) != 1 or hit.index[0] != CUTOFF_OPEN:
        raise SourceError("header OHLC is not a unique hit on the cutoff bar")
    row = frame.loc[CUTOFF_OPEN]
    if int(row["open_time"]) != HEADER_OPEN_MS or int(row["close_time"]) != HEADER_CLOSE_MS:
        raise SourceError("cutoff open/close millisecond mismatch")
    if row["close_dt"] != CUTOFF_CLOSE:
        raise SourceError(f"cutoff close timestamp is {row['close_dt']}, expected {CUTOFF_CLOSE}")
    return frame


def apply_cutoff(frame: pd.DataFrame) -> pd.DataFrame:
    """Drop every bar whose open is after the last completed bar.

    The cutoff bar itself stays. Later bars are not available to ATR, swings,
    touches, invalidation, or ranking.
    """
    if CUTOFF_OPEN not in frame.index:
        raise CutoffError("cutoff bar missing")
    kept = frame.loc[:CUTOFF_OPEN]
    if kept.index.max() != CUTOFF_OPEN:
        raise CutoffError("cutoff slice did not end on the completed bar")
    if (kept.index >= FORBIDDEN_FROM).any():
        raise CutoffError("forbidden bar remained in the working frame")
    return kept.copy()


def assert_interval(frame: pd.DataFrame) -> None:
    diffs = frame["open_time"].diff().dropna()
    if diffs.empty or not (diffs == INTERVAL_MS).all():
        raise SourceError("working frame is not continuous 1h data")
