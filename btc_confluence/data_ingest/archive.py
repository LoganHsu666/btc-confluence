"""data.binance.vision archive downloads (GrokBot): spot klines (monthly + daily) and USD-M futures metrics."""
from __future__ import annotations
import io
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
import pandas as pd
import requests
from ..data_store.clean import raw_to_frame

METRICS_COLS = ["create_time", "symbol", "sum_open_interest", "sum_open_interest_value",
                "count_toptrader_long_short_ratio", "sum_toptrader_long_short_ratio",
                "count_long_short_ratio", "sum_taker_long_short_vol_ratio"]


def _fetch_zip_csv(url: str, retries: int = 3):
    for i in range(retries):
        try:
            r = requests.get(url, timeout=120)
            if r.status_code == 404:
                return None
            r.raise_for_status()
            with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                return z.read(z.namelist()[0]).decode()
        except (requests.RequestException, zipfile.BadZipFile):
            if i == retries - 1:
                raise


def _kline_txt_to_frame(txt):
    if txt is None:
        return raw_to_frame([])
    rows = [line.split(",") for line in txt.strip().splitlines() if line and line[0].isdigit()]
    return raw_to_frame(rows)


def spot_klines_month(base, symbol, interval, year, month) -> pd.DataFrame:
    return _kline_txt_to_frame(_fetch_zip_csv(
        f"{base}/data/spot/monthly/klines/{symbol}/{interval}/{symbol}-{interval}-{year}-{month:02d}.zip"))


def spot_klines_day(base, symbol, interval, d: date) -> pd.DataFrame:
    return _kline_txt_to_frame(_fetch_zip_csv(
        f"{base}/data/spot/daily/klines/{symbol}/{interval}/{symbol}-{interval}-{d:%Y-%m-%d}.zip"))


def spot_klines_range(base, symbol, interval, start: pd.Timestamp, end: pd.Timestamp, workers=12, logger=None):
    """Monthly archives for complete past months, daily archives for the current month (up to yesterday).
    Returns (frame, last_day_covered). Anything after that must come from REST."""
    today = pd.Timestamp.now(tz="UTC").normalize()
    first_cur_month = today.replace(day=1)
    months = pd.period_range(start.tz_convert(None).to_period("M"),
                             (first_cur_month - pd.Timedelta(days=1)).tz_convert(None).to_period("M"), freq="M")
    jobs = [("m", p.year, p.month) for p in months]
    d = max(first_cur_month, start.normalize())
    while d < min(today, end):
        jobs.append(("d", d.date(), None))
        d += pd.Timedelta(days=1)

    def one(j):
        try:
            f = spot_klines_month(base, symbol, interval, j[1], j[2]) if j[0] == "m" else spot_klines_day(base, symbol, interval, j[1])
        except Exception as e:  # noqa
            if logger:
                logger.warning("archive %s failed: %s", j, e)
            return None
        if logger:
            logger.info("archive %s -> %d rows", j, len(f))
        return f

    with ThreadPoolExecutor(workers) as ex:
        parts = [p for p in ex.map(one, jobs) if p is not None and len(p)]
    return (pd.concat(parts, ignore_index=True) if parts else raw_to_frame([]))


def futures_metrics_days(base: str, symbol: str, start: date, end: date, workers=12, logger=None) -> pd.DataFrame:
    """Daily USD-M metrics (5m snapshots: sum_open_interest etc.) for [start, end). Missing days are skipped."""
    days = [start + timedelta(d) for d in range((end - start).days)]

    def one(d):
        url = f"{base}/data/futures/um/daily/metrics/{symbol}/{symbol}-metrics-{d:%Y-%m-%d}.zip"
        try:
            txt = _fetch_zip_csv(url)
        except Exception as e:  # noqa
            if logger:
                logger.warning("metrics %s failed: %s", d, e)
            return None
        if txt is None:
            return None
        has_header = not txt[:1].isdigit()
        return pd.read_csv(io.StringIO(txt), header=0 if has_header else None,
                           names=None if has_header else METRICS_COLS)

    with ThreadPoolExecutor(workers) as ex:
        parts = [p for p in ex.map(one, days) if p is not None]
    if logger:
        logger.info("metrics: %d/%d days present", len(parts), len(days))
    return pd.concat(parts, ignore_index=True) if parts else pd.DataFrame(columns=METRICS_COLS)


def clean_metrics(df: pd.DataFrame, interval_ms: int = 300_000) -> pd.DataFrame:
    """UTC index = snapshot create_time floored to the 5m grid; dedup; sorted; numeric.

    Point-in-time note: a snapshot stamped T describes OI at time T. Backtests must only use it for bars whose
    close is >= T + lag (config liquidation.availability_lag_bars).
    """
    d = df.copy()
    d["ts"] = pd.to_datetime(d["create_time"], utc=True).dt.floor(f"{interval_ms // 1000}s")
    for c in d.columns:
        if c not in ("create_time", "symbol", "ts"):
            d[c] = pd.to_numeric(d[c], errors="coerce")
    d = d.drop_duplicates("ts", keep="last").sort_values("ts").set_index("ts")
    d.index.name = "snapshot_time"
    return d.drop(columns=[c for c in ("create_time", "symbol") if c in d.columns])


def futures_funding_months(base, symbol, start: date, end: date, workers: int = 8) -> pd.DataFrame:
    """USD-M 资金费率月度归档（futures/um/monthly/fundingRate）。
    输出索引 = 结算时间 calc_time（UTC），列 funding_rate（每期费率，如 0.0001 = 0.01%）、interval_hours。
    结算时刻之后该费率才已知（点时可用）。"""
    months, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append((y, m)); y, m = (y + (m == 12), m % 12 + 1)
    def one(ym):
        y, m = ym
        return _fetch_zip_csv(f"{base}/data/futures/um/monthly/fundingRate/{symbol}/{symbol}-fundingRate-{y}-{m:02d}.zip")
    with ThreadPoolExecutor(workers) as ex:
        txts = list(ex.map(one, months))
    rows = []
    for t in txts:
        if not t:
            continue
        for line in t.strip().splitlines():
            if line and line[0].isdigit():
                p = line.split(",")
                rows.append((int(p[0]), float(p[1]), float(p[2])))
    df = pd.DataFrame(rows, columns=["calc_time", "interval_hours", "funding_rate"])
    if df.empty:
        return df
    df["calc_time"] = (df["calc_time"] // 1000) * 1000
    df.index = pd.to_datetime(df.pop("calc_time"), unit="ms", utc=True)
    return df[~df.index.duplicated(keep="last")].sort_index()
