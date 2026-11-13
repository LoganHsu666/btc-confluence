"""Binance public REST /api/v3/klines with host fallback (GrokBot). Public market data only — no API key."""
from __future__ import annotations
import time
import requests
from ..data_store.clean import raw_to_frame

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "btc-confluence-research/1.0"})


class AllHostsFailed(RuntimeError):
    pass


def _get(base_urls, path, params, logger=None, retries=3):
    last = None
    for base in base_urls:
        for attempt in range(retries):
            try:
                r = SESSION.get(base + path, params=params, timeout=20)
                if r.status_code == 451 or r.status_code == 403:
                    last = f"{base} -> HTTP {r.status_code} (geo-restricted)"
                    break  # try next host
                if r.status_code == 429 or r.status_code == 418:
                    time.sleep(int(r.headers.get("Retry-After", "5")))
                    continue
                r.raise_for_status()
                return base, r.json()
            except requests.RequestException as e:  # network error -> retry
                last = f"{base} -> {e}"
                time.sleep(1 + attempt)
        if logger:
            logger.info("host failed: %s", last)
    raise AllHostsFailed(last)


def fetch_klines(symbol: str, interval: str, start_ms: int, end_ms: int, base_urls, limit=1000,
                 sleep_s=0.25, logger=None):
    """Paginate klines with open_time in [start_ms, end_ms). Returns (frame, host_used)."""
    frames, cur, host_used = [], start_ms, None
    hosts = list(base_urls)
    while cur < end_ms:
        host, rows = _get(hosts, "/api/v3/klines", {"symbol": symbol, "interval": interval,
                                                   "startTime": cur, "endTime": end_ms - 1, "limit": limit}, logger)
        if host_used != host:
            host_used = host
            hosts = [host] + [h for h in base_urls if h != host]  # stick with the working host
            if logger:
                logger.info("using REST host %s", host)
        if not rows:
            break
        f = raw_to_frame(rows)
        frames.append(f)
        last_open = int(f["open_time_ms"].iloc[-1])
        if last_open < cur:
            break
        cur = last_open + 1
        if len(rows) < limit:
            break
        time.sleep(sleep_s)
    import pandas as pd
    return (pd.concat(frames, ignore_index=True) if frames else raw_to_frame([])), host_used
