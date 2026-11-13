"""Incremental updater (GrokBot): keep the 1m store (and derived 5m store, OI metrics) current. Idempotent."""
from __future__ import annotations
import time
from datetime import timedelta
import pandas as pd
from ..core.config import resolve
from . import binance_rest, archive
from ..data_store import store
from ..data_store.clean import clean_klines, merge_klines, resample_closed
from ..core.bars import tf_to_rule


def update_klines(cfg: dict, logger) -> int:
    """REST-fetch closed base bars after the last stored bar; rebuild the derived 5m tail. Returns #new bars."""
    d = cfg["data"]
    bims = d["base_interval_ms"]
    p1 = resolve(d["raw_1m_path"])
    cur = store.read(p1)
    if cur is None or cur.empty:
        raise RuntimeError("no 1m store yet: run scripts/fetch_history.py first")
    now_ms = int(time.time() * 1000)
    start_ms = int(cur.index[-1].value // 10**6) + bims
    if start_ms + bims > now_ms:
        logger.info("klines up to date (last 1m bar %s)", cur.index[-1])
        return 0
    raw, host = binance_rest.fetch_klines(d["symbol"], d["base_interval"], start_ms, now_ms, d["rest_base_urls"],
                                          d["rest_limit"], d["request_sleep_s"], logger)
    new = clean_klines(raw, bims, now_ms=now_ms, logger=logger)
    df = merge_klines(cur, new)
    store.write(df, p1)
    # rebuild the derived 5m store from a 1-day tail (cheap, and handles the last partial 5m period correctly)
    p5 = resolve(d["raw_path"])
    d5_old = store.read(p5)
    tail_start = df.index[-1].floor("1D") - pd.Timedelta(days=1)
    d5_tail = resample_closed(df[df.index >= tail_start], tf_to_rule(d["interval"]), bims)
    d5 = merge_klines(d5_old[d5_old.index < tail_start] if d5_old is not None else None, d5_tail)
    store.write(d5, p5)
    logger.info("added %d closed 1m bars via %s; last=%s; 5m rows=%d", len(new), host, df.index[-1], len(d5))
    return len(new)


def update_metrics(cfg: dict, logger) -> int:
    """Append newly published daily USD-M metrics archives (published with ~1 day delay)."""
    d = cfg["data"]
    p = resolve(d["futures_metrics_path"])
    cur = store.read(p)
    start = (cur.index[-1].date() + timedelta(days=1)) if cur is not None and len(cur) else \
        pd.Timestamp(d["futures_metrics_start_utc"]).date()
    today = pd.Timestamp.now(tz="UTC").date()
    if start >= today:
        logger.info("metrics up to date (last %s)", cur.index[-1])
        return 0
    raw = archive.futures_metrics_days(d["archive_base_url"], d["symbol"], start, today, d["archive_workers"], logger)
    if raw.empty:
        logger.info("no new metrics archives yet")
        return 0
    new = archive.clean_metrics(raw)
    out = merge_klines(cur, new)
    store.write(out, p)
    logger.info("metrics: +%d rows, last=%s", len(new), out.index[-1])
    return len(new)


def update_funding(cfg, log=None):
    """资金费率增量：REST /fapi/v1/fundingRate（失败则保留归档数据）。"""
    import requests
    from ..core.config import resolve as resolve_path
    path = resolve_path(cfg["data"].get("funding_path", "data/futures/funding.parquet"))
    old = pd.read_parquet(path) if path.exists() else None
    start = int(old.index[-1].timestamp() * 1000) + 1 if old is not None and len(old) else 1567296000000
    rows = []
    for host in ("https://fapi.binance.com",):
        try:
            while True:
                r = requests.get(f"{host}/fapi/v1/fundingRate", params={"symbol": cfg["data"]["symbol"], "startTime": start, "limit": 1000}, timeout=30)
                r.raise_for_status(); js = r.json()
                if not js:
                    break
                rows += [(int(x["fundingTime"]) // 1000 * 1000, 8.0, float(x["fundingRate"])) for x in js]
                start = int(js[-1]["fundingTime"]) + 1
                if len(js) < 1000:
                    break
        except Exception as e:  # noqa: BLE001
            if log: log.warning("funding REST failed: %s", e)
    if not rows:  # REST 在本机地区受限(451)：退回月度归档刷新（当月数据次月初才发布）
        from datetime import datetime, timezone
        st = (old.index[-1] if old is not None and len(old) else pd.Timestamp("2019-09-01", tz="UTC")).date()
        arc = archive.futures_funding_months(cfg["data"]["archive_base_url"], cfg["data"]["symbol"], st, datetime.now(timezone.utc).date())
        if arc.empty:
            return 0
        out = pd.concat([old, arc]) if old is not None else arc
        n0 = 0 if old is None else len(old)
        out = out[~out.index.duplicated(keep="last")].sort_index()
        path.parent.mkdir(parents=True, exist_ok=True); out.to_parquet(path)
        return len(out) - n0
    new = pd.DataFrame(rows, columns=["t", "interval_hours", "funding_rate"])
    new.index = pd.to_datetime(new.pop("t"), unit="ms", utc=True)
    out = pd.concat([old, new]) if old is not None else new
    out = out[~out.index.duplicated(keep="last")].sort_index()
    path.parent.mkdir(parents=True, exist_ok=True); out.to_parquet(path)
    return len(new)
