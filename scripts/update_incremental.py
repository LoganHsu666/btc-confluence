#!/usr/bin/env python
"""CLI: incremental update of 1m/5m klines and futures OI metrics (GrokBot). Safe to run from cron."""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core.config import load_config
from btc_confluence.core.logging_utils import get_logger
from btc_confluence.data_ingest.updater import update_klines, update_metrics

if __name__ == "__main__":
    cfg = load_config()
    log = get_logger("update_incremental")
    try:
        update_klines(cfg, log)
        update_metrics(cfg, log)
    except Exception as e:  # noqa
        log.exception("update failed: %s", e)
        sys.exit(1)
