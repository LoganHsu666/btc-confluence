#!/usr/bin/env python
"""Run the WebSocket incremental updater (GrokBot). `--max-messages N` for a smoke test."""
import argparse
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core.config import load_config, resolve
from btc_confluence.data_ingest import ws_stream
from btc_confluence.core.logging_utils import get_logger
from btc_confluence.data_ingest.updater import update_klines

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--max-messages", type=int, default=None)
    a = ap.parse_args()
    cfg = load_config()
    log = get_logger("ws_stream")
    # WS writes closed 1m bars; the 5m store is refreshed by update_klines on (re)connect and by cron.
    ws_stream.run(cfg, resolve(cfg["data"]["raw_1m_path"]), lambda: update_klines(cfg, log), log, a.max_messages)
