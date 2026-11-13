#!/usr/bin/env python
"""Full-history download (GrokBot).

Spot BTCUSDT 1m from listing (2017-08) to the last closed bar:
  data.binance.vision monthly archives -> daily archives (current month) -> REST for today's closed bars.
Derives the 5m store from 1m. Also downloads USD-M futures metrics (5m open interest) for its full range.
"""
import argparse
import json
import sys
import time
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core.config import load_config, resolve
from btc_confluence.data_ingest import binance_rest, archive
from btc_confluence.data_store import store
from btc_confluence.data_store.clean import clean_klines, merge_klines, gap_report, resample_closed
from btc_confluence.core.bars import tf_to_rule
from btc_confluence.core.logging_utils import get_logger

log = get_logger("fetch_history")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skip-klines", action="store_true")
    ap.add_argument("--skip-metrics", action="store_true")
    a = ap.parse_args()
    cfg = load_config()
    d = cfg["data"]
    now_ms = int(time.time() * 1000)
    now = pd.Timestamp(now_ms, unit="ms", tz="UTC")
    start = pd.Timestamp(d["history_start_utc"])
    bims = d["base_interval_ms"]
    rep_path = resolve(d["gap_report_path"])
    rep = json.loads(rep_path.read_text()) if rep_path.exists() else {}

    if not a.skip_klines:
        log.info("archives: spot %s %s from %s", d["symbol"], d["base_interval"], start)
        raw = archive.spot_klines_range(d["archive_base_url"], d["symbol"], d["base_interval"], start, now,
                                        d["archive_workers"], log)
        df = clean_klines(raw, bims, now_ms=now_ms, logger=log)
        del raw
        log.info("archive rows: %d (%s .. %s)", len(df), df.index[0], df.index[-1])
        # REST top-up for anything after the archives (today's closed bars)
        start_ms = int(df.index[-1].value // 10**6) + bims
        rest_raw, host = binance_rest.fetch_klines(d["symbol"], d["base_interval"], start_ms, now_ms,
                                                   d["rest_base_urls"], d["rest_limit"], d["request_sleep_s"], log)
        top = clean_klines(rest_raw, bims, now_ms=now_ms, logger=log)
        df = merge_klines(df, top)
        store.write(df, resolve(d["raw_1m_path"]))
        r1 = gap_report(df, bims)
        r1["source"] = (f"data.binance.vision spot monthly+daily {d['base_interval']} archives; "
                        f"REST top-up {host}/api/v3/klines ({len(top)} bars)")
        log.info("1m stored: %d rows, gaps=%d missing=%d", r1["rows"], r1["n_gaps"], r1["missing_bars_total"])
        d5 = resample_closed(df, tf_to_rule(d["interval"]), bims)
        store.write(d5, resolve(d["raw_path"]))
        r5 = gap_report(d5, d["interval_ms"])
        r5["source"] = f"resampled from {d['base_interval']} store"
        r5["partial_bars"] = int((d5["n_base"] < d["interval_ms"] // bims).sum())
        rep["klines_1m"], rep["klines_5m"] = r1, r5
        log.info("5m stored: %d rows", len(d5))

    if not a.skip_metrics:
        ms = pd.Timestamp(d["futures_metrics_start_utc"]).date()
        log.info("fetching USD-M metrics %s -> %s", ms, now.date())
        mraw = archive.futures_metrics_days(d["archive_base_url"], d["symbol"], ms, now.date(),
                                            d["archive_workers"], log)
        met = archive.clean_metrics(mraw)
        store.write(met, resolve(d["futures_metrics_path"]))
        mrep = gap_report(met.rename(columns={"sum_open_interest": "close"}), d["interval_ms"])
        mrep.pop("gaps", None)
        mrep["source"] = "data.binance.vision futures/um/daily/metrics (sum_open_interest, 5m snapshots)"
        rep["futures_metrics"] = mrep
        log.info("metrics stored: %s", mrep)
    rep_path.parent.mkdir(parents=True, exist_ok=True)
    rep_path.write_text(json.dumps(rep, indent=2, default=str))


if __name__ == "__main__":
    main()
