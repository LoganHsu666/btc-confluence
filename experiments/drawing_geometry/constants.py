"""Fixed scope for the 247712 geometry experiment.

Cutoffs and hashes are pinned from the reviewed alignment note and from the
official UM futures monthly archives. They are not strategy parameters.
"""
from pathlib import Path

import pandas as pd

CASE_ID = "247712_t0161"
SYMBOL = "BTCUSDT"
VENUE = "binance_um_futures"
TIMEFRAME = "1h"

# Frozen posts are out of scope: do not fetch, open, or tune on them.
FROZEN_POST_IDS = ("346692", "887678", "307859")

# Last completed bar on the reviewed frame. Opens at or after FORBIDDEN_FROM
# must not enter pivot selection, confirmation, fitting, or ranking.
CUTOFF_OPEN = pd.Timestamp("2024-01-23 03:00:00", tz="UTC")
CUTOFF_CLOSE = pd.Timestamp("2024-01-23 03:59:59.999000", tz="UTC")
FORBIDDEN_FROM = pd.Timestamp("2024-01-23 04:00:00", tz="UTC")
# Chart-visible history starts about 2024-01-12 00:00 UTC+8. December bars may
# warm ATR, but they are not default on-screen anchors.
VISIBLE_START = pd.Timestamp("2024-01-11 16:00:00", tz="UTC")

HEADER_OHLC = (40059.0, 40121.2, 39972.5, 40000.1)
# Official bar. data_alignment.md section 3.1 prints these clock times, but its
# open_time/close_time integers are exactly two hours later. The clock and the
# CSV agree; the integers in that table are not used as t.
HEADER_OPEN_MS = 1705978800000
HEADER_CLOSE_MS = 1705982399999
ALIGNMENT_OPEN_MS_AS_WRITTEN = 1705986000000
ALIGNMENT_CLOSE_MS_AS_WRITTEN = 1705989599999

# data_alignment.md records the official zip checksums. The CSV bytes below are
# the zip members, re-checked against data.binance.vision on 2026-11-20.
ZIP_SHA256 = {
    "2023-12": "5377bec9e6dc04027717836cc1c2a3789da4e4122d57e8395265a0414b766b7c",
    "2024-01": "bf673f3d10804a951e8bac56dd2473486f113025971d43ebe5258ec40f9bfeb3",
}
CSV_SHA256 = {
    "2023-12": "d0ae55800192da8aee28b0001da12386d9797b0c42d23817cb0fd375af0eb863",
    "2024-01": "ac2f326bd322c623e6060233597646ba40ce609d86dc4faeabe2196dc36f20c0",
}
INTERVAL_MS = 3_600_000
BARS_PER_MONTH = 744

# Pre-declared display bundle from machine_spec_candidate_v1 section 3.2 / 4.2.
# Middle listed tolerance and bandwidth. Not selected by this frame's error.
DISPLAY_SLOPE = {
    "swing": "zigzag_3atr",
    "anchor": "wick",
    "tol_atr": 0.25,
    "invalidation": "close_cross",
    "status": "hypothesis",
}
DISPLAY_SLOPE_FRACTAL = {
    "swing": "fractal_3",
    "anchor": "wick",
    "tol_atr": 0.25,
    "invalidation": "close_cross",
    "status": "hypothesis",
}
DISPLAY_HORIZONTAL = {
    "bandwidth_atr": 0.5,
    "stall": "wick",
    "min_stalls": 2,
    "merge_slope_touches": False,
    "status": "hypothesis",
}

FIXTURES = Path(__file__).resolve().parent / "fixtures"
REPO_ROOT = Path(__file__).resolve().parents[2]
