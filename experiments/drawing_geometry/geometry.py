"""Geometric distance to the pixel reference. Not an accuracy score."""
from __future__ import annotations

import pandas as pd

from .candidate import _preferred_record
from .constants import DISPLAY_HORIZONTAL, DISPLAY_SLOPE, VISIBLE_START
from .reference import reference_samples


def _line_prices(record, bars, index_times):
    prices = []
    for ts in index_times:
        pos = int(bars.index.get_loc(ts))
        prices.append(record["anchor_price"] + record["slope_per_bar"] * (pos - record["anchor_pos"]))
    return prices


def _deviation(reference_prices, other_prices, floor: float, usd_per_px: float) -> dict:
    errors = [abs(a - b) for a, b in zip(reference_prices, other_prices)]
    if not errors:
        return {"n": 0, "mad_usd": None, "max_abs_usd": None, "exceeds_noise_floor": None}
    mad = float(sorted(errors)[len(errors) // 2])
    maximum = float(max(errors))
    return {
        "n": len(errors),
        "mad_usd": mad,
        "max_abs_usd": maximum,
        "mad_px": mad / usd_per_px,
        "max_abs_px": maximum / usd_per_px,
        "noise_floor_usd": floor,
        "exceeds_noise_floor": maximum > floor,
        "note": "超过地板只表示本帧几何差大于标注不确定度，不是复现成功率",
    }


def _index_for_samples(bars, samples):
    lookup = {pd.Timestamp(item["open_utc"]): item["price"] for item in samples}
    times = [ts for ts in bars.index if pd.Timestamp(ts) in lookup]
    return times, [lookup[pd.Timestamp(ts)] for ts in times]


def slope_deviation(record, bars, samples, reference, floor, usd_per_px) -> dict:
    times, ref_prices = _index_for_samples(bars, samples)
    if record is None or not times:
        return {"deviation_on_reference_span": None}
    own = [ts for ts in times if int(bars.index.get_loc(ts)) >= record["left_pos"]]
    full = _deviation(ref_prices, _line_prices(record, bars, times), floor, usd_per_px)
    own_dev = _deviation(
        [ref_prices[times.index(ts)] for ts in own],
        _line_prices(record, bars, own),
        floor, usd_per_px,
    ) if own else None
    return {
        "id": record.get("id"),
        "left_time": record.get("left_time"),
        "left_price": record.get("left_price"),
        "swing_touches": record.get("swing_touches"),
        "fit": record.get("fit"),
        "price_at_t": record.get("price_at_t"),
        "deviation_on_reference_span": full,
        "deviation_on_own_span": own_dev,
        "evaluated_before_left_anchor": bool(own) and len(own) < len(times),
    }


def l1a_resolution(reference: dict, bars: pd.DataFrame) -> dict:
    left = reference["trendline"]["left"]
    center = pd.Timestamp(left["mapped_time_utc"])
    half = pd.Timedelta(hours=left["time_uncertainty_hours"])
    window = bars.loc[center - half: center + half]
    target = float(left["mapped_price"])
    floor = reference["noise_floor_usd"]["trendline"]
    rows = []
    for ts, row in window.iterrows():
        rows.append({
            "open_utc": pd.Timestamp(ts).isoformat(),
            "high": float(row["high"]),
            "distance_usd": abs(float(row["high"]) - target),
        })
    inside = [row for row in rows if row["distance_usd"] <= floor]
    visible = bars.loc[VISIBLE_START:]
    nearest_ts = (visible["high"] - target).abs().idxmin()
    hours = (pd.Timestamp(nearest_ts) - center).total_seconds() / 3600.0
    return {
        "window_start_utc": (center - half).isoformat(),
        "window_end_utc": (center + half).isoformat(),
        "mapped_price": target,
        "bars_inside_price_floor": inside,
        "resolved_to_one_bar": len(inside) == 1,
        "resolved": False if len(inside) != 1 else True,
        "nearest_visible_high": {
            "open_utc": pd.Timestamp(nearest_ts).isoformat(),
            "high": float(visible.loc[nearest_ts, "high"]),
            "hours_from_point_estimate": hours,
            "inside_stated_window": bool((center - half) <= nearest_ts <= (center + half)),
        },
        "note": "时间窗里不能唯一对应一根 K 线时，不得把更接近的窗外高点改写成左锚",
    }


def price_to_interval(price: float, lo: float, hi: float) -> float:
    if lo <= price <= hi:
        return 0.0
    return float(min(abs(price - lo), abs(price - hi)))


def _baseline_record(pool_row, bars) -> dict:
    return {
        "id": f"baseline-{pool_row['anchor_b_pos']}",
        "anchor_pos": pool_row["anchor_b_pos"],
        "anchor_price": pool_row["anchor_b_price"],
        "slope_per_bar": pool_row["slope_per_bar"],
        "left_pos": pool_row["anchor_a_pos"],
        "left_time": pool_row["anchor_a_time"],
        "left_price": pool_row["anchor_a_price"],
        "swing_touches": 2 + pool_row["extra_touches"],
        "fit": "consecutive_two_anchor",
        "price_at_t": pool_row["price_at_t"],
        "selected": pool_row["selected"],
        "selection_reason": pool_row["selection_reason"],
        "extra_touches": pool_row["extra_touches"],
    }


def horizontal_distance(bands: list[dict], labeled: float, floor: float) -> dict:
    if not bands:
        return {"distance_usd": None, "within_noise_floor": None, "band": None}
    ranked = sorted(bands, key=lambda band: (price_to_interval(labeled, band["lo"], band["hi"]), -band["stall_episodes"]))
    band = ranked[0]
    distance = price_to_interval(labeled, band["lo"], band["hi"])
    return {
        "distance_usd": distance,
        "distance_to_center_usd": abs(labeled - band["center"]),
        "within_noise_floor": distance <= floor,
        "band": {key: band[key] for key in ("lo", "hi", "center", "stall_episodes", "role", "members")},
    }


def time_shift_sensitivity(record, bars, reference, floor, usd_per_px) -> list[dict]:
    """Recompute the reference curve under a stated time shift. The unshifted value stays primary."""
    if record is None:
        return []
    x_left = reference["trendline"]["left"]["x"]
    x_right = reference["x_of_time"](reference["t_open_utc"])
    rows = []
    for hours in (-4, 0, 4):
        delta = pd.Timedelta(hours=hours)
        refs, preds = [], []
        for ts in bars.index:
            if ts < VISIBLE_START:
                continue
            x = reference["x_of_time"](pd.Timestamp(ts) + delta)
            if x < x_left or x > x_right + 1e-9:
                continue
            pos = int(bars.index.get_loc(ts))
            refs.append(reference["price_of_x"](x))
            preds.append(record["anchor_price"] + record["slope_per_bar"] * (pos - record["anchor_pos"]))
        deviation = _deviation(refs, preds, floor, usd_per_px)
        rows.append({"shift_hours": hours, "max_abs_usd": deviation.get("max_abs_usd"), "n": deviation.get("n")})
    return rows


def compare(reference: dict, bars, baseline: dict, generated: dict) -> dict:
    samples = reference_samples(reference, bars)
    floor = reference["noise_floor_usd"]["trendline"]
    usd_per_px = reference["price_fit"]["usd_per_px"]
    published = [_baseline_record(row, bars) for row in baseline["pool"] if row["side"] == "down"]
    selected = [row for row in published if row["selected"]]

    def _with_shift(record):
        deviation = slope_deviation(record, bars, samples, reference, floor, usd_per_px)
        deviation["time_shift_sensitivity"] = time_shift_sensitivity(record, bars, reference, floor, usd_per_px)
        return deviation

    baseline_view = {
        "selected": [_with_shift(row) for row in selected],
        "pool": [_with_shift(row) for row in published],
    }
    grid = []
    for cell in generated["slope"]["cells"]:
        for invalidation, view in cell["interpretations"].items():
            preferred = None
            for row in view["down"]["top"]:
                if row["id"] == view["down"]["preferred_id"]:
                    preferred = row
            deviation = slope_deviation(preferred, bars, samples, reference, floor, usd_per_px)
            deviation["time_shift_sensitivity"] = time_shift_sensitivity(preferred, bars, reference, floor, usd_per_px)
            grid.append({
                "swing": cell["hypothesis"]["swing"],
                "anchor": cell["hypothesis"]["anchor"],
                "tol_atr": cell["hypothesis"]["tol_atr"],
                "invalidation": invalidation,
                "status": "hypothesis",
                "preferred_down": deviation,
                "reason": view["down"]["reason"],
            })
    h_floor = reference["noise_floor_usd"]["horizontal"]
    horizontals = []
    for cell in generated["horizontal"]:
        row = {"hypothesis": cell["hypothesis"], "levels": {}}
        for level in reference["horizontal"]:
            row["levels"][level["line_id"]] = horizontal_distance(
                cell["bands"], level["labeled_price"], h_floor
            )
        horizontals.append(row)
    swing_rows = []
    for band in baseline["swing_pivot_bands"]:
        swing_rows.append({
            "label": band["label"],
            "lo": band["lo"],
            "hi": band["hi"],
            "price": band["price"],
            "distances": {
                level["line_id"]: price_to_interval(level["labeled_price"], band["lo"], band["hi"])
                for level in reference["horizontal"]
            },
        })
    resolution = l1a_resolution(reference, bars)
    display = generated["display_slope"]
    display_pref = _preferred_record(display, "down")
    base_dev = baseline_view["selected"][0]["deviation_on_reference_span"] if baseline_view["selected"] else None
    disp_dev = slope_deviation(display_pref, bars, samples, reference, floor, usd_per_px)
    difference = None
    if base_dev and disp_dev["deviation_on_reference_span"]:
        difference = abs(base_dev["max_abs_usd"] - disp_dev["deviation_on_reference_span"]["max_abs_usd"])
    return {
        "reference_samples": samples,
        "l1a_resolution": resolution,
        "baseline_down": baseline_view,
        "hypothesis_grid_preferred_down": grid,
        "horizontal_grid": horizontals,
        "repository_swing_bands": swing_rows,
        "display_versus_baseline": {
            "baseline_max_abs_usd": None if not base_dev else base_dev["max_abs_usd"],
            "display_max_abs_usd": None if not disp_dev["deviation_on_reference_span"] else disp_dev["deviation_on_reference_span"]["max_abs_usd"],
            "absolute_difference_usd": difference,
            "difference_exceeds_noise_floor": None if difference is None else difference > floor,
            "noise_floor_usd": floor,
            "note": "差小于地板时，不能声称候选画法更好。本帧也没有用来挑选假设。",
        },
        "ray_right_is_anchor": False,
        "display_horizontal": DISPLAY_HORIZONTAL,
        "display_slope": DISPLAY_SLOPE,
    }


def dropped_higher_touch(pool: list[dict], side: str) -> dict:
    rows = [row for row in pool if row["side"] == side]
    selected = [row for row in rows if row["selected"]]
    if not selected or not rows:
        return {"observed": False, "detail": f"no {side} line"}
    chosen = selected[0]
    richer = [
        row for row in rows
        if not row["selected"] and row["extra_touches"] > chosen["extra_touches"]
    ]
    return {
        "observed": bool(richer),
        "selected_anchor_b": chosen["anchor_b_time"],
        "selected_extra_touches": chosen["extra_touches"],
        "dropped": [
            {"anchor_b": row["anchor_b_time"], "extra_touches": row["extra_touches"], "reason": row["selection_reason"]}
            for row in richer
        ],
    }
