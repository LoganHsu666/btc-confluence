"""Lightweight scheduler (GrokBot). No cron on the box, so a single long-running loop:
  - every ops.update_every_minutes: REST incremental kline update (1m store + derived 5m)
  - daily after 02:30 UTC: futures OI metrics archive update + data-quality report
Failures are logged and written to the alerts file; the loop keeps running. Read-only public data; no trading.
"""
from __future__ import annotations
import time
from datetime import datetime, timezone
from ..core.logging_utils import get_logger
from ..data_ingest.updater import update_klines, update_metrics, update_funding
from .alerts import alert


def run_once(cfg: dict, logger=None, do_daily: bool = False) -> dict:
    log = logger or get_logger("ops_scheduler")
    out = {}
    try:
        out["klines_added"] = update_klines(cfg, log)
    except Exception as e:  # noqa
        log.exception("kline update failed")
        alert(cfg, "error", "update_klines", str(e))
    if do_daily:
        try:
            out["metrics_added"] = update_metrics(cfg, log)
        except Exception as e:  # noqa
            log.exception("metrics update failed")
            alert(cfg, "error", "update_metrics", str(e))
        try:
            out["funding_added"] = update_funding(cfg, log)
        except Exception as e:  # noqa
            log.exception("funding update failed")
            alert(cfg, "error", "update_funding", str(e))
    return out


def run_forever(cfg: dict):
    log = get_logger("ops_scheduler")
    every = cfg["ops"]["update_every_minutes"] * 60
    last_daily = None
    log.info("scheduler started: klines every %ss, metrics daily after 02:30 UTC", every)
    while True:
        now = datetime.now(timezone.utc)
        daily = (now.hour, now.minute) >= (2, 30) and last_daily != now.date()
        run_once(cfg, log, do_daily=daily)
        if daily:
            last_daily = now.date()
        time.sleep(every - (time.time() % every) + 5)  # align to bar boundaries (+5s so the bar is closed)
