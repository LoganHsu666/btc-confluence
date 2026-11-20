"""R2-E1 candidate sets. Choices come from the hashed manifest, not from this run's errors."""
from __future__ import annotations

import pandas as pd

from btc_confluence.indicators import atr as wilder_atr

from experiments.drawing_geometry.baseline import run_baseline
from experiments.drawing_geometry.candidate import build_slope_candidates, detect_swings, select_direction

from .load import SourceError, load_btc_closed, load_doge_spot, verify_manifest


def claim_in_set(policy: str) -> str:
    if policy != "unknown":
        raise RuntimeError("R2-E1 has no predeclared hit threshold; refusing an in_set claim")
    return "unknown"


def apply_seed_policy(lines: list[dict], manifest: dict) -> list[dict]:
    if manifest.get("future_blank_endpoint_rejects_two_point"):
        raise RuntimeError("a future blank endpoint must not eliminate two-point seeds")
    return list(lines)


def _left_ms(line: dict) -> int | None:
    if not line.get("left_time"):
        return None
    return int(pd.Timestamp(line["left_time"]).timestamp() * 1000)


def _region(ms: int | None, bins: dict) -> str:
    if ms is None:
        return "unknown"
    if ms <= bins["far_region_open_ms_lte"]:
        return "far"
    if ms >= bins["later_region_open_ms_gte"]:
        return "later"
    return "between"


def _brief(line: dict, region: str) -> dict:
    return {
        "left_time": line.get("left_time"),
        "left_ms": _left_ms(line),
        "left_price": line.get("left_price"),
        "slope_per_bar": line.get("slope_per_bar"),
        "price_at_t": line.get("price_at_t"),
        "swing_touches": line.get("swing_touches"),
        "bar_episodes": line.get("bar_episodes"),
        "fit": line.get("fit"),
        "directional_breach": line.get("directional_breach"),
        "region": region,
    }


def _unique(lines: list[dict]) -> dict:
    pool = [line for line in lines if line["direction"] == "down" and not line["directional_breach"]]
    if not pool:
        return {"status": "uncertain", "reason": "no_unbreached_down_line", "line": None, "tied_touch_count": None, "tie_count": 0}
    best = max(line["swing_touches"] for line in pool)
    tied = [line for line in pool if line["swing_touches"] == best]
    if len(tied) == 1:
        return {"status": "unique", "reason": "strict_touch_count", "line": tied[0], "tied_touch_count": best, "tie_count": 1}
    return {"status": "uncertain", "reason": "touch_count_tie", "line": None, "tied_touch_count": best, "tie_count": len(tied)}


def _cand_s1(unique: dict, bins: dict) -> str:
    if unique["status"] != "unique":
        return "uncertain_no_unique_selected"
    region = _region(_left_ms(unique["line"]), bins)
    if region == "far":
        return "failed_far_start_is_unique_selected"
    if region == "later":
        return "far_start_is_not_the_unique_selected"
    return "uncertain_anchor_between_regions"


def _bundle(bars: pd.DataFrame, swing: str, tol: float, manifest: dict, bins: dict | None) -> dict:
    volatility = wilder_atr(bars["high"], bars["low"], bars["close"], 14).to_numpy(float)
    detected = detect_swings(bars, swing, "wick", bars.index[0])
    built = build_slope_candidates(detected["swings"], bars, volatility, tol, len(bars) - 1)
    lines = apply_seed_policy(built["lines"], manifest)
    ranked = select_direction(lines, "down", "close_cross")
    down = [line for line in lines if line["direction"] == "down"]
    briefs = [_brief(line, "not_labeled" if bins is None else _region(_left_ms(line), bins)) for line in down]
    far = sum(item["region"] == "far" for item in briefs)
    later = sum(item["region"] == "later" for item in briefs)
    between = sum(item["region"] == "between" for item in briefs)
    unique = _unique(lines)
    if unique["tied_touch_count"] is None:
        tied_lines = []
    else:
        tied_lines = [
            line for line in down
            if not line["directional_breach"] and line["swing_touches"] == unique["tied_touch_count"]
        ]
    tied_briefs = [_brief(line, "not_labeled" if bins is None else _region(_left_ms(line), bins)) for line in tied_lines]
    top = []
    for row in ranked["top"]:
        item = _brief(row, "not_labeled" if bins is None else _region(_left_ms(row), bins))
        item["preferred_by_round1_tie_break"] = bool(row.get("preferred"))
        top.append(item)
    engineering = next((item for item in top if item["preferred_by_round1_tie_break"]), None)
    strict = unique["status"] == "unique"
    return {
        "swing": swing,
        "tol_atr": tol,
        "status": "hypothesis",
        "not_a_yanchi_rule": True,
        "pool_down": len(down),
        "two_point_down": sum(line["fit"] == "two_point" for line in down),
        "top": top,
        "engineering_tie_break_preferred": engineering,
        "engineering_tie_break_is_cand_r2_unique": bool(engineering) and strict and engineering["swing_touches"] == unique["tied_touch_count"] and unique["tie_count"] == 1,
        "unique_selected": None if unique["line"] is None else _brief(unique["line"], _region(_left_ms(unique["line"]), bins)),
        "unique_status": unique["status"],
        "unique_reason": unique["reason"],
        "tie_count": unique["tie_count"],
        "tie_region_counts": {
            "far": sum(item["region"] == "far" for item in tied_briefs),
            "later": sum(item["region"] == "later" for item in tied_briefs),
            "between": sum(item["region"] == "between" for item in tied_briefs),
            "not_labeled": sum(item["region"] == "not_labeled" for item in tied_briefs),
        },
        "cand_s1": "not_applicable" if bins is None else _cand_s1(unique, bins),
        "later_region_in_pool": None if bins is None else later,
        "later_region_in_top": None if bins is None else sum(item["region"] == "later" for item in top),
        "far_region_in_pool": None if bins is None else far,
        "far_share_of_pool": None if bins is None or not down else far / len(down),
        "between_in_pool": None if bins is None else between,
        "in_set": claim_in_set(manifest["in_set_policy"]),
        "distance_to_drawn_line_at_t": None,
        "candidates": briefs,
    }


def _baseline_view(bars: pd.DataFrame, bins: dict | None) -> dict:
    baseline = run_baseline(bars)
    rows = []
    for row in baseline["pool"]:
        if row["side"] != "down":
            continue
        ms = int(pd.Timestamp(row["anchor_a_time"]).timestamp() * 1000)
        rows.append({
            "selected_by_keep_per_tf": row["selected"],
            "left_time": row["anchor_a_time"],
            "left_ms": ms,
            "left_price": row["anchor_a_price"],
            "right_time": row["anchor_b_time"],
            "right_price": row["anchor_b_price"],
            "extra_touches": row["extra_touches"],
            "price_at_t": row["price_at_t"],
            "region": None if bins is None else _region(ms, bins),
            "reason": row["selection_reason"],
        })
    return {"published": baseline["tracker_bands"], "down_pool": rows}


def evaluate_doge(bars: pd.DataFrame, manifest: dict) -> dict:
    bundle = manifest["display_bundle"]
    side = manifest["side_bundle"]
    bins = manifest["doge"]["evaluation_bins_not_algorithm_inputs"]
    display = _bundle(bars, bundle["swing"], bundle["tol_atr"], manifest, bins)
    fractal = _bundle(bars, side["swing"], side["tol_atr"], manifest, bins)
    return {
        "symbol": "DOGEUSDT",
        "venue": "binance_spot",
        "timeframe": "1h",
        "bars": int(len(bars)),
        "last_open_ms": int(bars["open_time"].iloc[-1]),
        "last_close_ms": int(bars["close_time"].iloc[-1]),
        "header_match_residual": 0.0,
        "line_mapping_residual": None,
        "in_set": "unknown",
        "display": display,
        "fractal": fractal,
        "baseline": _baseline_view(bars, bins),
        "cand_s2": "disabled",
        "later_region_note": "A later-region left anchor is an external time bin, not proof the drawn line is in the set.",
    }


def evaluate_btc(closed: pd.DataFrame, manifest: dict, *, provisional: bool) -> dict:
    bundle = manifest["display_bundle"]
    display = _bundle(closed, bundle["swing"], bundle["tol_atr"], manifest, None)
    spec = manifest["btc_479905"]
    return {
        "symbol": "BTCUSDT",
        "venue": "binance_um_futures",
        "timeframe": "1h",
        "provisional": provisional,
        "bars": int(len(closed)),
        "last_open_ms": int(closed["open_time"].iloc[-1]),
        "last_close_ms": int(closed["close_time"].iloc[-1]),
        "incomplete_bar_excluded": spec["incomplete_bar_open_ms"] not in set(closed["open_time"]),
        "close_discrepancy_usd": spec["close_discrepancy_usd"],
        "close_discrepancy_not_added_to_line_error": True,
        "kept_line_identity": "unknown",
        "top1_accuracy": "not_computed",
        "in_set": "unknown",
        "display": display,
        "baseline": _baseline_view(closed, None),
    }


def provisional_frame(closed: pd.DataFrame, manifest: dict) -> pd.DataFrame:
    spec = manifest["btc_479905"]
    ohlc = spec["provisional_sensitivity"]["ohlc_from_screenshot_only"]
    open_ms = spec["incomplete_bar_open_ms"]
    stamp = pd.to_datetime(open_ms, unit="ms", utc=True)
    extra = pd.DataFrame([{
        "open": ohlc[0], "high": ohlc[1], "low": ohlc[2], "close": ohlc[3], "volume": 0.0,
        "open_time": open_ms, "close_time": spec["incomplete_bar_close_ms"],
    }], index=pd.DatetimeIndex([stamp], name="open_dt"))
    return pd.concat([closed, extra])


def consistency_247712() -> dict:
    from experiments.drawing_geometry.run import build_payload
    payload = build_payload()
    versus = payload["comparison"]["display_versus_baseline"]
    return {
        "retuned": False,
        "baseline_max_abs_usd": versus["baseline_max_abs_usd"],
        "display_max_abs_usd": versus["display_max_abs_usd"],
        "noise_floor_usd": versus["noise_floor_usd"],
        "unchanged_from_round1_report": (
            abs(versus["baseline_max_abs_usd"] - 484.0104034074393) < 1e-6
            and abs(versus["display_max_abs_usd"] - 299.5767562668261) < 1e-6
        ),
    }


def run_locked() -> dict:
    manifest, digest = verify_manifest()
    doge = load_doge_spot(manifest)
    # Perpetual DOGE must not enter the spot frame.
    if manifest["doge"]["forbid_um"] and float(doge.loc[doge["open_time"] == manifest["doge"]["last_completed_open_ms"], "close"].iloc[0]) == manifest["doge"]["um_same_hour_ohlc_not_for_use"][3]:
        raise SourceError("DOGE frame is using the perpetual close")
    closed, _incomplete = load_btc_closed(manifest)
    provisional = provisional_frame(closed, manifest)
    return {
        "manifest_sha256": digest,
        "doge": evaluate_doge(doge, manifest),
        "btc_479905_closed": evaluate_btc(closed, manifest, provisional=False),
        "btc_479905_provisional": evaluate_btc(provisional, manifest, provisional=True),
        "btc_247712_consistency": consistency_247712(),
        "twelve_hour_market_score": "not_computed",
        "pixel_mapping": manifest["pixel_mapping"],
    }
