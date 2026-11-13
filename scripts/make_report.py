#!/usr/bin/env python
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core import load_config, resolve
from btc_confluence.reports import build_reports
if __name__ == "__main__":
    cfg = load_config()
    build_reports(resolve(cfg["output"]["reports_dir"]) / "study_results.json")
