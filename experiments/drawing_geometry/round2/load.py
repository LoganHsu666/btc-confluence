"""Load round-2 klines under the locked manifest. No metric is computed here."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures"
MANIFEST_PATH = ROOT / "manifest.json"
HASH_PATH = ROOT / "MANIFEST_SHA256.txt"
COLUMNS = [
    "open_time", "open", "high", "low", "close", "volume", "close_time",
    "quote_volume", "count", "taker_buy_volume", "taker_buy_quote_volume", "ignore",
]


class ManifestError(RuntimeError):
    pass


class SourceError(ValueError):
    pass


class FrozenCaseError(RuntimeError):
    pass


def verify_manifest() -> tuple[dict, str]:
    raw = MANIFEST_PATH.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    expected = HASH_PATH.read_text().split()[0]
    if digest != expected:
        raise ManifestError(
            f"manifest sha256 {digest} != locked {expected}; refusing to run changed choices"
        )
    manifest = json.loads(raw)
    if manifest.get("experiment_id") != "R2-E1":
        raise ManifestError("only the preregistered R2-E1 manifest can run")
    if manifest.get("cand_s2_two_segment_detector") != "disabled":
        raise ManifestError("CAND-S2 was not locked as disabled")
    if manifest.get("in_set_policy") != "unknown":
        raise ManifestError("in_set must stay unknown; a hit threshold was not predeclared")
    return manifest, digest


def refuse_frozen(name: str, manifest: dict) -> None:
    for frozen in manifest["frozen_ids_not_opened"]:
        if frozen in str(name):
            raise FrozenCaseError(f"frozen id {frozen} is not opened")


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_kline(path: Path, manifest: dict, *, expect_unit: str, venue: str) -> pd.DataFrame:
    path = Path(path)
    refuse_frozen(path.name, manifest)
    upper = path.name.upper()
    if venue == "binance_spot" and "SPOT" not in upper:
        raise SourceError(f"spot evaluation refuses a file without SPOT in the name: {path.name}")
    if venue == "binance_um_futures" and "SPOT" in upper:
        raise SourceError(f"perpetual evaluation refuses a spot file: {path.name}")
    if venue == "binance_spot" and "DOGEUSDT" not in upper:
        raise SourceError(path.name)
    if venue == "binance_um_futures" and "BTCUSDT" not in upper:
        raise SourceError(path.name)
    listed = manifest["csv_sha256"].get(path.name)
    if listed and _sha256(path) != listed:
        raise SourceError(f"sha256 mismatch for {path.name}")
    first = path.read_text().splitlines()[0]
    header = 0 if first.startswith("open_time") else None
    frame = pd.read_csv(path, header=header)
    if header is None:
        frame.columns = COLUMNS
    if list(frame.columns)[:6] != COLUMNS[:6]:
        raise SourceError(f"unexpected columns in {path.name}")
    unit = "microseconds" if int(frame["open_time"].iloc[0]) > 10**14 else "milliseconds"
    if unit != expect_unit:
        raise SourceError(f"{path.name} is {unit}, expected {expect_unit}")
    out = frame.copy()
    if unit == "microseconds":
        out["open_time"] = (out["open_time"] // 1000).astype("int64")
        out["close_time"] = (out["close_time"] // 1000).astype("int64")
    else:
        out["open_time"] = out["open_time"].astype("int64")
        out["close_time"] = out["close_time"].astype("int64")
    if not (out["open_time"].diff().dropna() == 3_600_000).all():
        raise SourceError(f"{path.name} is not continuous 1h after unit conversion")
    out["open_dt"] = pd.to_datetime(out["open_time"], unit="ms", utc=True)
    return out


def _as_bars(frame: pd.DataFrame) -> pd.DataFrame:
    bars = frame.set_index("open_dt").sort_index()
    return bars[["open", "high", "low", "close", "volume", "open_time", "close_time"]].copy()


def load_doge_spot(manifest: dict) -> pd.DataFrame:
    if manifest["doge"]["venue"] != "binance_spot":
        raise SourceError("DOGE venue in the manifest is not spot")
    frames = [
        read_kline(FIXTURES / "csv" / name, manifest, expect_unit="microseconds", venue="binance_spot")
        for name in (
            "SPOT-DOGEUSDT-1h-2025-01.csv",
            "SPOT-DOGEUSDT-1h-2025-02.csv",
            "SPOT-DOGEUSDT-1h-2025-03.csv",
        )
    ]
    raw = _as_bars(pd.concat(frames, ignore_index=True))
    if raw["open_time"].duplicated().any():
        raise SourceError("duplicate DOGE spot opens")
    cutoff = manifest["doge"]["last_completed_open_ms"]
    close = manifest["doge"]["last_completed_close_ms"]
    if int(raw.loc[raw["open_time"] == cutoff, "close_time"].iloc[0]) != close:
        raise SourceError("DOGE close millisecond does not match the locked cutoff")
    ohlc = tuple(float(x) for x in raw.loc[raw["open_time"] == cutoff, ["open", "high", "low", "close"]].iloc[0])
    if ohlc != tuple(manifest["doge"]["header_ohlc"]):
        raise SourceError(f"DOGE header OHLC mismatch: {ohlc}")
    kept = raw[raw["open_time"] <= cutoff]
    if int(kept["open_time"].max()) != cutoff:
        raise SourceError("DOGE cutoff bar missing")
    if (kept["open_time"] >= manifest["doge"]["forbid_open_ms_gte"]).any():
        raise SourceError("DOGE working frame contains a forbidden bar")
    return kept


def load_btc_closed(manifest: dict) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (closed bars, the excluded incomplete bar as a one-row frame)."""
    spec = manifest["btc_479905"]
    names = [
        "BTCUSDT-1h-2026-10.csv",
        "BTCUSDT-1h-2026-11-01.csv",
        "BTCUSDT-1h-2026-11-02.csv",
        "BTCUSDT-1h-2026-11-03.csv",
        "BTCUSDT-1h-2026-11-04.csv",
    ]
    raw = _as_bars(pd.concat([
        read_kline(FIXTURES / "csv" / name, manifest, expect_unit="milliseconds", venue="binance_um_futures")
        for name in names
    ], ignore_index=True))
    if raw["open_time"].duplicated().any():
        raise SourceError("duplicate BTC opens")
    shot = int(spec["screenshot_epoch_ms"])
    incomplete = raw[raw["open_time"] == spec["incomplete_bar_open_ms"]]
    if len(incomplete) != 1:
        raise SourceError("479905 incomplete bar missing")
    row = incomplete.iloc[0]
    if int(row["close_time"]) != spec["incomplete_bar_close_ms"] or not (int(row["close_time"]) > shot):
        raise SourceError("incomplete bar is not strictly after the screenshot clock")
    official = [float(row[name]) for name in ("open", "high", "low", "close")]
    if official != spec["official_ohlc_not_used_as_completed"]:
        raise SourceError(f"official incomplete OHLC changed: {official}")
    closed = raw[raw["close_time"] < shot]
    if (closed["close_time"] >= shot).any() or spec["incomplete_bar_open_ms"] in set(closed["open_time"]):
        raise SourceError("closed frame leaked the unfinished bar")
    return closed, incomplete


def microseconds_match_milliseconds(raw_open_us: int, raw_close_us: int, manifest: dict) -> bool:
    doge = manifest["doge"]
    return raw_open_us // 1000 == doge["last_completed_open_ms"] and raw_close_us // 1000 == doge["last_completed_close_ms"]
