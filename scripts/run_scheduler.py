#!/usr/bin/env python
"""CLI: start the 1m kline / futures-metrics data-update scheduler loop (GrokBot).  nohup .venv/bin/python scripts/run_scheduler.py &"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core.config import load_config
from btc_confluence.ops import run_forever

if __name__ == "__main__":
    run_forever(load_config())
