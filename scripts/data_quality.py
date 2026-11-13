#!/usr/bin/env python
"""CLI: run data-quality checks on the 1m and 5m stores, write reports/data_quality.json (GrokBot)."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core.config import load_config, resolve
from btc_confluence.core.logging_utils import get_logger
from btc_confluence.data_quality import quality_report
import pandas as pd

if __name__ == "__main__":
    cfg = load_config()
    log = get_logger("data_quality")
    d = cfg["data"]
    out = {}
    for name, path, ims in [("5m", d["raw_path"], d["interval_ms"]), ("1m", d["raw_1m_path"], d["base_interval_ms"])]:
        df = pd.read_parquet(resolve(path))
        out[name] = quality_report(df, ims, cfg.get("data_quality"))
        log.info("%s: %s", name, out[name]["flag_counts"])
    gp = resolve(d["gap_report_path"])
    if gp.exists():
        out["ingest"] = json.loads(gp.read_text())
        for k in ("klines_1m", "klines_5m"):
            out["ingest"].get(k, {}).pop("gaps", None)
    p = resolve(cfg["data_quality"]["report_path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(out, indent=2, default=str))
    log.info("wrote %s", p)
