"""Read-only view of the repository TrendlineTracker on the cutoff frame.

The tracker class is not modified. ``reconstruct_pool`` mirrors its published
rule so the candidate pool before ``keep_per_tf`` can be counted. Tests check
that the mirrored selection matches ``TrendlineTracker.bands``.
"""
from __future__ import annotations

import numpy as np
import pandas as pd
import yaml

from btc_confluence.indicators import atr as wilder_atr
from btc_confluence.indicators import pivot_events, swing_points
from btc_confluence.levels import SwingPivotBands
from btc_confluence.levels.trendline import TrendlineTracker

from .constants import REPO_ROOT


def load_repo_config() -> dict:
    with (REPO_ROOT / "config.yaml").open() as handle:
        return yaml.safe_load(handle)


def _observe(line, side, start, end, low, high, close, av, cfg):
    anchor, price, slope, touches = line
    if start == end:
        projected = price + slope * (start - anchor)
        if side * (close[start] - projected) < -cfg["invalidate_close_atr"] * av[start]:
            return None
        extreme = low[start] if side == 1 else high[start]
        hit = abs(extreme - projected) <= cfg["touch_tol_atr"] * av[start]
        return (anchor, price, slope, touches + int(hit))
    ids = np.arange(start, end + 1)
    projected = price + slope * (ids - anchor)
    window = av[start:end + 1]
    if np.any(side * (close[start:end + 1] - projected) < -cfg["invalidate_close_atr"] * window):
        return None
    extreme = low[start:end + 1] if side == 1 else high[start:end + 1]
    hits = int(np.count_nonzero(np.abs(extreme - projected) <= cfg["touch_tol_atr"] * window))
    return (anchor, price, slope, touches + hits)


def reconstruct_pool(events: pd.DataFrame, bars: pd.DataFrame, av: np.ndarray, cfg: dict, t_pos: int):
    """Same selection as TrendlineTracker, plus the lines it does not publish."""
    ordered = list(events.sort_values(["confirm_pos", "pivot_pos", "kind"]).itertuples(index=False))
    low = bars["low"].to_numpy(float)
    high = bars["high"].to_numpy(float)
    close = bars["close"].to_numpy(float)
    lines = {1: [], -1: []}
    records = {1: [], -1: []}
    previous = {}
    cursor = 0
    rejected = []
    for t in range(t_pos + 1):
        for side in (1, -1):
            kept_lines, kept_records = [], []
            for line, record in zip(lines[side], records[side]):
                observed = _observe(line, side, t, t, low, high, close, av, cfg)
                if observed is None:
                    rejected.append({**record, "rejected_at": int(t), "reason": "close_through_invalidate_atr"})
                else:
                    kept_lines.append(observed)
                    kept_records.append({**record, "extra_touches": int(observed[3])})
            lines[side], records[side] = kept_lines, kept_records
        while cursor < len(ordered) and ordered[cursor].confirm_pos <= t:
            event = ordered[cursor]
            cursor += 1
            old = previous.get(event.kind)
            previous[event.kind] = event
            if old is None:
                continue
            side = 1 if event.kind == "low" else -1
            gap = event.pivot_pos - old.pivot_pos
            volatility = av[event.pivot_pos]
            if not 0 < gap <= cfg["max_anchor_gap_bars"] or not np.isfinite(volatility) or volatility <= 0:
                rejected.append({
                    "side": "up" if side == 1 else "down",
                    "reason": "gap_or_atr",
                    "anchor_b_pos": int(event.pivot_pos),
                })
                continue
            slope = (event.price - old.price) / gap
            normalized = side * slope / volatility
            if normalized <= 0 or not cfg["slope_min_atr_per_bar"] <= normalized <= cfg["slope_max_atr_per_bar"]:
                rejected.append({
                    "side": "up" if side == 1 else "down",
                    "reason": "slope_filter",
                    "anchor_a_pos": int(old.pivot_pos),
                    "anchor_b_pos": int(event.pivot_pos),
                    "normalized_slope": float(normalized),
                })
                continue
            observed = _observe((event.pivot_pos, event.price, slope, 0), side, event.pivot_pos + 1, t, low, high, close, av, cfg)
            record = {
                "side": "up" if side == 1 else "down",
                "anchor_a_time": pd.Timestamp(bars.index[old.pivot_pos]).isoformat(),
                "anchor_a_pos": int(old.pivot_pos),
                "anchor_a_price": float(old.price),
                "anchor_b_time": pd.Timestamp(bars.index[event.pivot_pos]).isoformat(),
                "anchor_b_pos": int(event.pivot_pos),
                "anchor_b_price": float(event.price),
                "slope_per_bar": float(slope),
                "extra_touches": 0 if observed is None else int(observed[3]),
                "confirm_time": pd.Timestamp(bars.index[event.confirm_pos]).isoformat(),
                "anchors_are_consecutive_same_kind": True,
                "anchor_count": 2,
            }
            if observed is None:
                rejected.append({**record, "reason": "invalidated_before_publish"})
            else:
                lines[side].append(observed)
                records[side].append(record)
    published = []
    pool = []
    for side in (1, -1):
        order = sorted(
            range(len(lines[side])),
            key=lambda i: (-lines[side][i][0], -lines[side][i][3], lines[side][i][1], lines[side][i][2]),
        )
        keep = order[: cfg["keep_per_tf"]]
        for rank, index in enumerate(order):
            line = lines[side][index]
            record = dict(records[side][index])
            record["selected"] = index in keep
            record["selection_rank"] = rank
            record["price_at_t"] = float(line[1] + line[2] * (t_pos - line[0]))
            record["extra_touches"] = int(line[3])
            record["weight_published"] = float(2 + line[3])
            if index in keep:
                record["selection_reason"] = "keep_per_tf 按最新第二锚排序后入选"
                published.append(record)
            else:
                record["selection_reason"] = "未入选：keep_per_tf 只保留更新的第二锚（触点只在第二锚相同时比较）"
            pool.append(record)
    return {"published": published, "pool": pool, "rejected": rejected}


def run_baseline(bars: pd.DataFrame) -> dict:
    cfg = load_repo_config()
    tl = dict(cfg["trendline"], tf="1h")
    volatility = wilder_atr(bars["high"], bars["low"], bars["close"], cfg["pivots"]["zigzag"]["atr_n"])
    av = volatility.to_numpy(float)
    events = pivot_events(bars, "1h", cfg)
    t_pos = len(bars) - 1
    tracker = TrendlineTracker(events, bars, av, tl)
    bands = tracker.bands(t_pos)
    mirrored = reconstruct_pool(events, bars, av, tl, t_pos)
    band_rows = []
    for band in bands:
        band_rows.append({
            "price": float(band.price),
            "lo": float(band.lo),
            "hi": float(band.hi),
            "label": band.label,
            "weight": float(band.weight),
            "tf": band.tf,
            "layer": band.layer,
        })
    # Repository horizontal-like output: last fractal swings clustered by percent.
    swing_cfg = cfg["indicators"]["swing_pivot"]
    fractal = swing_points(bars["high"], bars["low"], swing_cfg["n"])
    swing_bands = SwingPivotBands(fractal, swing_cfg).bands(t_pos)
    non_two_rejected = False
    try:
        TrendlineTracker(events, bars, av, dict(tl, min_anchors=3))
    except ValueError as exc:
        non_two_rejected = "exactly two" in str(exc)
    return {
        "config_is_repository_engineering": True,
        "called_yanchi_rule": False,
        "trendline_config": {key: tl[key] for key in (
            "min_anchors", "max_anchor_gap_bars", "slope_min_atr_per_bar", "slope_max_atr_per_bar",
            "touch_tol_atr", "invalidate_close_atr", "band_half_width_atr", "keep_per_tf", "tf",
        )},
        "pivot_method": cfg["pivots"]["method"],
        "zigzag_atr_mult": cfg["pivots"]["zigzag"]["atr_mult"],
        "min_anchors_other_than_two_raises": non_two_rejected,
        "t_pos": t_pos,
        "atr_at_t": None if not np.isfinite(av[t_pos]) else float(av[t_pos]),
        "tracker_bands": band_rows,
        "pool": mirrored["pool"],
        "rejected_count": len(mirrored["rejected"]),
        "swing_pivot_bands": [
            {
                "price": float(band.price),
                "lo": float(band.lo),
                "hi": float(band.hi),
                "label": band.label,
                "weight": float(band.weight),
            }
            for band in swing_bands
        ],
        "events_confirmed": int((events["confirm_pos"] <= t_pos).sum()) if len(events) else 0,
        "atr": av,
        "events": events,
    }
