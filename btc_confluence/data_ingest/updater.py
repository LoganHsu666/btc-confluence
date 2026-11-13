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
