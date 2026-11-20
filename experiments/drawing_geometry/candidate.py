"""Hypothesis grid for horizontal bands and multi-touch slope lines.

Every numeric threshold is an engineering hypothesis from
machine_spec_candidate_v1. None of them is a 颜驰 rule. The grid is not
searched for the lowest error on this frame.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from btc_confluence.indicators import atr as wilder_atr
from btc_confluence.indicators import swing_points, zigzag_points

from .constants import (
    CUTOFF_OPEN,
    DISPLAY_HORIZONTAL,
    DISPLAY_SLOPE,
    DISPLAY_SLOPE_FRACTAL,
    VISIBLE_START,
)

SWING_MODES = ("fractal_3", "zigzag_3atr")
ANCHORS = ("wick", "body")
TOLERANCES = (0.15, 0.25, 0.50)
INVALIDATIONS = ("close_cross", "close_cross_and_retest")
BANDWIDTHS = (0.25, 0.5, 1.0)
MIN_STALLS = (2, 3)
STALL_MODES = ("wick", "close")
# H-STEEP / H-FLAT: keep the slope pool about lines rather than flats or spikes.
STEEP_ATR_PER_BAR = 1.0
FLAT_ATR_PER_BAR = 0.02
BREACH_BUFFER_ATR = 0.5
KEEP_PER_DIRECTION = 3


def _finite(value) -> bool:
    return bool(np.isfinite(value) and value > 0)


def detect_swings(bars: pd.DataFrame, mode: str, anchor: str, visible_start: pd.Timestamp) -> dict:
    """Swings confirmed inside ``bars`` only. ``bars`` must already end at t."""
    if mode == "fractal_3":
        events = swing_points(bars["high"], bars["low"], 3)
    elif mode == "zigzag_3atr":
        volatility = wilder_atr(bars["high"], bars["low"], bars["close"], 14)
        events = zigzag_points(
            bars["high"], bars["low"], bars["close"], volatility, "atr", 3.0, 0.04
        )
    else:
        raise ValueError(mode)
    visible_pos = int(bars.index.searchsorted(visible_start))
    kept, offscreen = [], 0
    for event in events.itertuples(index=False):
        if int(event.confirm_pos) > len(bars) - 1:
            continue
        if int(event.pivot_pos) < visible_pos:
            offscreen += 1
            continue
        if anchor == "wick":
            price = float(event.price)
        elif anchor == "body":
            opened = float(bars["open"].iloc[event.pivot_pos])
            closed = float(bars["close"].iloc[event.pivot_pos])
            price = max(opened, closed) if event.kind == "high" else min(opened, closed)
        else:
            raise ValueError(anchor)
        kept.append({
            "kind": event.kind,
            "pivot_pos": int(event.pivot_pos),
            "confirm_pos": int(event.confirm_pos),
            "price": price,
            "time": pd.Timestamp(bars.index[event.pivot_pos]).isoformat(),
            "confirm_time": pd.Timestamp(bars.index[event.confirm_pos]).isoformat(),
            "delay_bars": int(event.confirm_pos - event.pivot_pos),
        })
    return {
        "swings": kept,
        "offscreen_excluded": offscreen,
        "visible_pos": visible_pos,
        "mode": mode,
        "anchor": anchor,
    }


def _segment_start(swings: list[dict]) -> int:
    """H-T7 segment hypothesis: third-most-recent confirmed swing, else the earliest."""
    if not swings:
        return 0
    ordered = sorted(swings, key=lambda item: (item["pivot_pos"], item["kind"]))
    if len(ordered) >= 3:
        return int(ordered[-3]["pivot_pos"])
    return int(ordered[0]["pivot_pos"])


def _score_line(anchor_pos, anchor_price, slope, swings, bars, av, tol, t_pos, kind, fit, segment_start):
    highs = bars["high"].to_numpy(float)
    lows = bars["low"].to_numpy(float)
    closes = bars["close"].to_numpy(float)
    touches = []
    for swing in swings:
        if swing["kind"] != kind:
            continue
        volatility = av[swing["pivot_pos"]]
        projected = anchor_price + slope * (swing["pivot_pos"] - anchor_pos)
        if not _finite(volatility):
            continue
        if abs(swing["price"] - projected) <= tol * volatility:
            touches.append(swing)
    episodes = 0
    in_run = False
    extreme = highs if kind == "high" else lows
    first = min((item["pivot_pos"] for item in touches), default=anchor_pos)
    for pos in range(int(first), t_pos + 1):
        volatility = av[pos]
        if not _finite(volatility):
            in_run = False
            continue
        projected = anchor_price + slope * (pos - anchor_pos)
        hit = abs(extreme[pos] - projected) <= tol * volatility
        if hit and not in_run:
            episodes += 1
        in_run = hit
    later = max((item["pivot_pos"] for item in touches), default=anchor_pos)
    directional = False
    directional_pos = None
    retest = False
    fell_through = False
    for pos in range(int(later) + 1, t_pos + 1):
        volatility = av[pos]
        if not _finite(volatility):
            continue
        projected = anchor_price + slope * (pos - anchor_pos)
        close = closes[pos]
        wick = highs[pos] if kind == "high" else lows[pos]
        if kind == "high":
            breach = close > projected + BREACH_BUFFER_ATR * volatility
            through = close < projected - BREACH_BUFFER_ATR * volatility
        else:
            breach = close < projected - BREACH_BUFFER_ATR * volatility
            through = close > projected + BREACH_BUFFER_ATR * volatility
        if breach and not directional:
            directional = True
            directional_pos = int(pos)
        if through:
            fell_through = True
        if directional and pos > directional_pos and abs(wick - projected) <= tol * volatility:
            retest = True
    left = min(touches, key=lambda item: item["pivot_pos"]) if touches else {
        "pivot_pos": int(anchor_pos), "price": float(anchor_price), "time": None,
    }
    price_at_t = float(anchor_price + slope * (t_pos - anchor_pos))
    return {
        "kind": kind,
        "direction": "down" if kind == "high" and slope < 0 else "up" if kind == "low" and slope > 0 else "other",
        "fit": fit,
        "anchor_pos": int(anchor_pos),
        "anchor_price": float(anchor_price),
        "slope_per_bar": float(slope),
        "price_at_t": price_at_t,
        "swing_touches": len(touches),
        "bar_episodes": int(episodes),
        "left_pos": int(left["pivot_pos"]),
        "left_time": left.get("time"),
        "left_price": float(left["price"]),
        "left_in_segment": int(left["pivot_pos"]) >= int(segment_start),
        "segment_start_pos": int(segment_start),
        "touches": [
            {"time": item["time"], "price": item["price"], "pivot_pos": item["pivot_pos"], "confirm_time": item["confirm_time"]}
            for item in sorted(touches, key=lambda item: item["pivot_pos"])
        ],
        "directional_breach": directional,
        "directional_breach_then_retest": bool(directional and retest),
        "fell_through_other_side": fell_through,
        "status": "hypothesis",
    }


def _repair_two_point_touches(record, seeds):
    """A two-point seed is on its own line even when ATR at the pivot is NaN."""
    if record["fit"] != "two_point":
        return record
    known = {item["pivot_pos"] for item in record["touches"]}
    for seed in seeds:
        if seed["pivot_pos"] not in known:
            record["touches"].append({
                "time": seed["time"], "price": seed["price"], "pivot_pos": seed["pivot_pos"],
                "confirm_time": seed["confirm_time"],
            })
    record["touches"] = sorted(record["touches"], key=lambda item: item["pivot_pos"])
    record["swing_touches"] = len(record["touches"])
    if record["touches"]:
        left = record["touches"][0]
        record["left_pos"] = int(left["pivot_pos"])
        record["left_time"] = left["time"]
        record["left_price"] = float(left["price"])
        record["left_in_segment"] = record["left_pos"] >= record["segment_start_pos"]
    return record


def build_slope_candidates(swings: list[dict], bars: pd.DataFrame, av: np.ndarray, tol: float, t_pos: int) -> dict:
    segment_start = _segment_start(swings)
    atr_t = float(av[t_pos])
    grouped = {"high": [], "low": []}
    for swing in swings:
        grouped[swing["kind"]].append(swing)
    made, steep, flat = [], 0, 0
    for kind, points in grouped.items():
        points = sorted(points, key=lambda item: item["pivot_pos"])
        for i, left in enumerate(points):
            for right in points[i + 1:]:
                gap = right["pivot_pos"] - left["pivot_pos"]
                slope = (right["price"] - left["price"]) / gap
                if abs(slope) > STEEP_ATR_PER_BAR * atr_t:
                    steep += 1
                    continue
                if abs(slope) < FLAT_ATR_PER_BAR * atr_t:
                    flat += 1
                    continue
                seed = _score_line(
                    left["pivot_pos"], left["price"], slope, points, bars, av, tol, t_pos, kind,
                    "two_point", segment_start,
                )
                seed = _repair_two_point_touches(seed, (left, right))
                made.append(seed)
                if seed["swing_touches"] >= 3:
                    xs = np.array([item["pivot_pos"] for item in seed["touches"]], dtype=float)
                    ys = np.array([item["price"] for item in seed["touches"]], dtype=float)
                    slope_hat, intercept = np.polyfit(xs, ys, 1)
                    origin = int(xs[0])
                    ols = _score_line(
                        origin, float(intercept + slope_hat * origin), float(slope_hat), points, bars, av,
                        tol, t_pos, kind, "ols_touches", segment_start,
                    )
                    made.append(ols)
    deduped = []
    for record in sorted(made, key=lambda item: (-item["swing_touches"], item["fit"] != "ols_touches")):
        duplicate = False
        for kept in deduped:
            if kept["kind"] != record["kind"]:
                continue
            if abs(kept["slope_per_bar"] - record["slope_per_bar"]) > 1e-9:
                continue
            if abs(kept["price_at_t"] - record["price_at_t"]) > 0.05 * atr_t:
                continue
            duplicate = True
            break
        if not duplicate:
            deduped.append(record)
    return {
        "lines": deduped,
        "steep_excluded": steep,
        "flat_excluded": flat,
        "segment_start_pos": segment_start,
        "segment_start_time": None if not swings else pd.Timestamp(bars.index[segment_start]).isoformat(),
    }


def _sort_key(record):
    return (
        -record["swing_touches"],
        not record["left_in_segment"],
        -record["bar_episodes"],
        record["left_pos"],
        record["slope_per_bar"],
        record["price_at_t"],
    )


def _ineligible(record, mode: str) -> bool:
    if mode == "close_cross":
        return bool(record["directional_breach"])
    if mode == "close_cross_and_retest":
        return bool(record["directional_breach_then_retest"])
    raise ValueError(mode)


def select_direction(lines: list[dict], direction: str, invalidation: str) -> dict:
    ranked = sorted((item for item in lines if item["direction"] == direction), key=_sort_key)
    top = []
    for index, record in enumerate(ranked[:KEEP_PER_DIRECTION]):
        row = dict(record)
        row["rank"] = index
        row["id"] = f"{direction}-{index}-{record['fit']}-{record['left_pos']}"
        top.append(row)
    eligible = [row for row in top if not _ineligible(row, invalidation)]
    preferred = eligible[0] if eligible else (top[0] if top else None)
    if preferred is None:
        reason = "该方向没有候选"
    else:
        bits = [
            f"摆动触点 {preferred['swing_touches']} 个",
            "左锚在当前段" if preferred["left_in_segment"] else "左锚早于当前段假设，次关键字降权后仍可能入选",
            f"拟合 {preferred['fit']}",
        ]
        if _ineligible(preferred, invalidation) and not eligible:
            bits.append("前几条都已触发该失效假设，仍按触点保留并标记，不删除")
        elif any(_ineligible(row, invalidation) for row in top):
            bits.append("触点更多但已按该失效假设排除的线仍留在前 3 条里")
        else:
            bits.append("按触点个数优先，两点线若触点更少则排在后面")
        bits.append(f"失效假设 {invalidation}，不是颜驰规则")
        reason = "；".join(bits)
        for row in top:
            row["preferred"] = row["id"] == preferred["id"]
            row["prefer_reason"] = reason if row["preferred"] else "未标为当前更采用"
    return {"top": top, "preferred_id": None if preferred is None else preferred["id"], "reason": reason}


def slope_grid(bars: pd.DataFrame, av: np.ndarray, visible_start: pd.Timestamp) -> dict:
    t_pos = len(bars) - 1
    cache = {}
    cells = []
    for mode in SWING_MODES:
        for anchor in ANCHORS:
            detected = detect_swings(bars, mode, anchor, visible_start)
            for tol in TOLERANCES:
                built = build_slope_candidates(detected["swings"], bars, av, tol, t_pos)
                interpretations = {}
                for invalidation in INVALIDATIONS:
                    interpretations[invalidation] = {
                        "down": select_direction(built["lines"], "down", invalidation),
                        "up": select_direction(built["lines"], "up", invalidation),
                    }
                cells.append({
                    "hypothesis": {
                        "swing": mode,
                        "anchor": anchor,
                        "tol_atr": tol,
                        "status": "hypothesis",
                        "not_a_yanchi_rule": True,
                        "ids": ["H-T1", "H-T2", "H-T3", "H-T4", "H-T6", "H-T7", "H-T8", "H-T9"],
                    },
                    "offscreen_anchors_excluded": detected["offscreen_excluded"],
                    "swing_count": len(detected["swings"]),
                    "steep_excluded": built["steep_excluded"],
                    "flat_excluded": built["flat_excluded"],
                    "segment_start_time": built["segment_start_time"],
                    "pool_size": len(built["lines"]),
                    "interpretations": interpretations,
                })
                cache[(mode, anchor, tol)] = built
    return {"cells": cells, "cache_keys": list(cache)}


def _episodes(mask: np.ndarray) -> int:
    count, previous = 0, False
    for flag in mask:
        if flag and not previous:
            count += 1
        previous = bool(flag)
    return count


def horizontal_bands(swings: list[dict], bars: pd.DataFrame, atr_t: float, bandwidth_atr: float,
                     stall: str, min_stalls: int, extra_prices: list[float], visible_pos: int) -> list[dict]:
    prices = [swing["price"] for swing in swings] + list(extra_prices)
    if not prices or not _finite(atr_t):
        return []
    width = float(bandwidth_atr * atr_t)
    ordered = sorted(prices)
    clusters, current = [], [ordered[0]]
    for price in ordered[1:]:
        if price - current[0] <= width:
            current.append(price)
        else:
            clusters.append(current)
            current = [price]
    clusters.append(current)
    highs = bars["high"].to_numpy(float)
    lows = bars["low"].to_numpy(float)
    closes = bars["close"].to_numpy(float)
    bands = []
    for cluster in clusters:
        mid = 0.5 * (cluster[0] + cluster[-1])
        lo, hi = mid - width / 2.0, mid + width / 2.0
        if stall == "wick":
            inside = (lows <= hi) & (highs >= lo)
        elif stall == "close":
            inside = (closes >= lo) & (closes <= hi)
        else:
            raise ValueError(stall)
        inside = inside.copy()
        inside[:visible_pos] = False
        episodes = _episodes(inside)
        if episodes < min_stalls:
            continue
        support = resistance = 0
        previous = False
        for pos, flag in enumerate(inside):
            if flag and not previous:
                if closes[pos] >= mid:
                    support += 1
                if closes[pos] <= mid:
                    resistance += 1
            previous = bool(flag)
        if support > resistance:
            role = "support"
        elif resistance > support:
            role = "resistance"
        else:
            role = "undecided"
        touch_times = [pd.Timestamp(bars.index[pos]).isoformat() for pos, flag in enumerate(inside) if flag]
        # Keep the episode list short: first bar of each run, capped.
        episode_times = []
        previous = False
        for pos, flag in enumerate(inside):
            if flag and not previous:
                episode_times.append(pd.Timestamp(bars.index[pos]).isoformat())
            previous = bool(flag)
        bands.append({
            "lo": float(lo),
            "hi": float(hi),
            "center": float(mid),
            "members": len(cluster),
            "stall_episodes": int(episodes),
            "role": role,
            "episode_times": episode_times[:12],
            "touch_bar_count": int(inside.sum()),
            "bandwidth_atr": bandwidth_atr,
            "stall": stall,
            "min_stalls": min_stalls,
            "status": "hypothesis",
            "source": "horizontal_aggregation",
        })
    bands.sort(key=lambda item: (-item["stall_episodes"], item["center"]))
    return bands


def horizontal_grid(swings_by_anchor: dict, bars: pd.DataFrame, atr_t: float, slope_touch_prices: list[float],
                    visible_pos: int) -> list[dict]:
    cells = []
    for anchor, swings in swings_by_anchor.items():
        for bandwidth in BANDWIDTHS:
            for stall in STALL_MODES:
                for minimum in MIN_STALLS:
                    for merge in (False, True):
                        extra = slope_touch_prices if merge else []
                        bands = horizontal_bands(
                            swings, bars, atr_t, bandwidth, stall, minimum, extra, visible_pos
                        )
                        cells.append({
                            "hypothesis": {
                                "anchor": anchor,
                                "bandwidth_atr": bandwidth,
                                "stall": stall,
                                "min_stalls": minimum,
                                "merge_slope_touches": merge,
                                "status": "hypothesis",
                                "not_a_yanchi_rule": True,
                                "ids": ["H-H1", "H-H2", "H-H3", "H-H4"],
                            },
                            "bands": bands,
                        })
    return cells


def _cell_matches(cell, spec, key_map) -> bool:
    hypo = cell["hypothesis"]
    return all(hypo[dst] == spec[src] for src, dst in key_map.items())


def generate(bars: pd.DataFrame, *, enforce_reviewed_cutoff: bool = True) -> dict:
    if enforce_reviewed_cutoff:
        if bars.index.max() != CUTOFF_OPEN or (bars.index > CUTOFF_OPEN).any():
            raise RuntimeError("candidate generator received a bar after the reviewed cutoff")
    volatility = wilder_atr(bars["high"], bars["low"], bars["close"], 14)
    av = volatility.to_numpy(float)
    t_pos = len(bars) - 1
    if not _finite(av[t_pos]):
        raise RuntimeError("ATR at t is not finite; refusing to invent a width")
    slopes = slope_grid(bars, av, VISIBLE_START)
    # Touch prices for H-H4 come from the pre-declared display bundle, not from the best cell.
    display = _find_slope(slopes, DISPLAY_SLOPE)
    touches = []
    preferred = _preferred_record(display, "down")
    if preferred:
        touches = [item["price"] for item in preferred["touches"]]
    fractal_swings = detect_swings(bars, "fractal_3", "wick", VISIBLE_START)["swings"]
    zigzag_swings = detect_swings(bars, "zigzag_3atr", "wick", VISIBLE_START)["swings"]
    # Horizontal aggregation uses the same swing definitions side by side.
    # Display bundle is fractal-free in the spec's H-T2 list; horizontals are a separate pipeline.
    # Seeds use wick swings from both detectors, reported as separate anchor/swing rows via wick prices.
    visible_pos = int(bars.index.searchsorted(VISIBLE_START))
    bands = horizontal_grid(
        {"fractal_3_wick": fractal_swings, "zigzag_3atr_wick": zigzag_swings},
        bars, float(av[t_pos]), touches, visible_pos,
    )
    visible_only = bars.loc[VISIBLE_START:]
    visible_av = wilder_atr(visible_only["high"], visible_only["low"], visible_only["close"], 14).to_numpy(float)
    visible_detected = detect_swings(visible_only, DISPLAY_SLOPE["swing"], DISPLAY_SLOPE["anchor"], VISIBLE_START)
    visible_built = None
    if _finite(visible_av[-1]):
        visible_built = build_slope_candidates(
            visible_detected["swings"], visible_only, visible_av, DISPLAY_SLOPE["tol_atr"], len(visible_only) - 1
        )
    return {
        "atr_at_t": float(av[t_pos]),
        "slope": slopes,
        "horizontal": bands,
        "display_slope": display,
        "display_slope_fractal": _find_slope(slopes, DISPLAY_SLOPE_FRACTAL),
        "display_horizontal_spec": DISPLAY_HORIZONTAL,
        "visible_window_only_preferred_down": None if visible_built is None else select_direction(
            visible_built["lines"], "down", DISPLAY_SLOPE["invalidation"]
        ),
        "status": "hypothesis",
        "not_a_yanchi_rule": True,
    }


def _find_slope(slopes: dict, spec: dict) -> dict:
    for cell in slopes["cells"]:
        hypo = cell["hypothesis"]
        if hypo["swing"] == spec["swing"] and hypo["anchor"] == spec["anchor"] and hypo["tol_atr"] == spec["tol_atr"]:
            view = cell["interpretations"][spec["invalidation"]]
            return {
                "hypothesis": {**hypo, "invalidation": spec["invalidation"]},
                "down": view["down"],
                "up": view["up"],
                "offscreen_anchors_excluded": cell["offscreen_anchors_excluded"],
                "swing_count": cell["swing_count"],
                "pool_size": cell["pool_size"],
                "segment_start_time": cell["segment_start_time"],
            }
    raise KeyError(spec)


def _preferred_record(cell: dict, direction: str):
    block = cell[direction]
    for row in block["top"]:
        if row["id"] == block["preferred_id"]:
            return row
    return None
