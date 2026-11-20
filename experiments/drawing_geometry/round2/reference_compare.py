"""Compare the already saved R2-E1 candidate set to the reference labels.

Does not regenerate candidates, does not change the manifest, and does not
assign selected from geometric closeness.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .load import load_btc_closed, load_doge_spot, verify_manifest

ROOT = Path(__file__).resolve().parent
BUNDLE = ROOT / "reference_bundle"
CANDIDATES_PATH = Path("/workspace/artifacts/drawing_geometry_r2/candidates.json")
# Recorded before this addendum. The compare step must leave this file unchanged.
CANDIDATES_SHA256 = "14933be79debd7d7ea80cb96fcbaf8c4d2758d762e4847541e73cb5ff1b56a55"

# Date-glyph centers measured on the original 479905 still, not fitted to candidates.
# Times are 00:00 UTC+8. The published label has no numeric time coefficients.
BTC_DATE_CENTERS = [
    ("2026-10-20", 93.0),
    ("2026-10-21", 151.5),
    ("2026-10-22", 211.5),
    ("2026-10-23", 271.0),
    ("2026-10-24", 330.0),
    ("2026-10-25", 389.0),
    ("2026-10-26", 448.0),
    ("2026-10-27", 508.0),
    ("2026-10-28", 567.0),
    ("2026-10-29", 626.0),
    ("2026-10-30", 685.5),
    ("2026-10-31", 744.0),
    ("2026-11-02", 862.5),
    ("2026-11-05", 1040.5),
    ("2026-11-06", 1100.0),
    ("2026-11-07", 1159.0),
    ("2026-11-08", 1218.0),
    ("2026-11-09", 1277.0),
    ("2026-11-10", 1337.5),
    # 1455 is two day-steps after Nov 10, so Nov 12. The Nov 11 glyph did not form its own dark run.
    ("2026-11-12", 1455.0),
]


class ReferenceInputError(RuntimeError):
    pass


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify_bundle() -> list[dict]:
    manifest = (BUNDLE / "MANIFEST.txt").read_text()
    rows = []
    for line in manifest.splitlines():
        if "sha256=" not in line:
            continue
        rel = line.split("->", 1)[1].split("sha256=", 1)[0].strip()
        digest = re.search(r"sha256=([0-9a-f]+)", line).group(1)
        nbytes = int(re.search(r"bytes=(\d+)", line).group(1))
        path = BUNDLE / rel
        if not path.is_file():
            raise ReferenceInputError(f"missing reference file {rel}")
        actual = _sha(path)
        size = path.stat().st_size
        if actual != digest or size != nbytes:
            raise ReferenceInputError(f"checksum failed for {rel}: {actual} {size}")
        rows.append({"relative": rel, "sha256": actual, "bytes": size})
    required = [
        "originals/24771276725697_src0571.5.png",
        "originals/47990523414610_c01_in28.5s_src5287.5s.jpg",
        "labels.json",
    ]
    have = {row["relative"] for row in rows}
    for name in required:
        if name not in have:
            raise ReferenceInputError(f"manifest did not list {name}")
    return rows


def assert_prior_outputs_unchanged() -> str:
    manifest, digest = verify_manifest()
    if digest != "0244c417b437c8f268da022da2a7042040d09e424229c485a88493e05103d29d":
        raise ReferenceInputError("round-2 manifest hash changed")
    if not CANDIDATES_PATH.is_file():
        raise ReferenceInputError("previous candidates.json is missing")
    current = _sha(CANDIDATES_PATH)
    if current != CANDIDATES_SHA256:
        raise ReferenceInputError("candidates.json hash changed; refusing to score a different set")
    return digest


def _median(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    if len(ordered) % 2:
        return float(ordered[mid])
    return float(0.5 * (ordered[mid - 1] + ordered[mid]))


def _rank(candidates: list[dict], target: dict) -> dict:
    touches = target["swing_touches"]
    ahead = sum(item["swing_touches"] > touches for item in candidates)
    tied = sum(item["swing_touches"] == touches for item in candidates)
    return {"algorithm_touch_rank": ahead + 1, "tied_at_that_touch_count": tied}


def _candidate_prices(candidate: dict, positions: np.ndarray, t_pos: int) -> np.ndarray:
    return candidate["price_at_t"] + candidate["slope_per_bar"] * (positions - t_pos)


class TimePriceMap:
    def __init__(self, x_of_time, price_of_x, slope_per_bar: float, note: str, residual: dict):
        self.x_of_time = x_of_time
        self.price_of_x = price_of_x
        self.slope_per_bar = slope_per_bar
        self.note = note
        self.residual = residual

    def price_at(self, ts: pd.Timestamp) -> tuple[float, float]:
        x = float(self.x_of_time(ts))
        return x, float(self.price_of_x(x))


def doge_map(case: dict) -> TimePriceMap:
    price = case["price_fit"]
    equation = case["lines"][0]["equation_px"]
    clock = case["time_fit"]["seconds"]
    epoch = pd.Timestamp("2025-01-01 00:00:00", tz="Asia/Shanghai")

    def x_of_time(ts: pd.Timestamp) -> float:
        seconds = (pd.Timestamp(ts).tz_convert("Asia/Shanghai") - epoch).total_seconds()
        return (seconds - clock["a"]) / clock["b"]

    def price_of_x(x: float) -> float:
        y = equation["m"] * x + equation["c"]
        return price["a"] + price["b"] * y

    # One 1h bar moves x by sec_per_px inverse * 3600.
    dx_per_bar = 3600.0 / clock["b"]
    slope = price["b"] * equation["m"] * dx_per_bar
    return TimePriceMap(
        x_of_time, price_of_x, float(slope),
        "published label time and price coefficients",
        {
            "price_resid_max": price["resid_max"],
            "time_resid_hours_max": case["time_fit"]["resid_hours_max"],
            "time_uncertainty_hours": case["time_fit"]["uncertainty_hours"],
            "source": "labels.json",
        },
    )


def _btc_glyph_centers(path: Path) -> list[float]:
    import numpy as np
    from PIL import Image
    image = np.asarray(Image.open(path))
    dark = ((image[884:905, :, 0] < 90) & (image[884:905, :, 1] < 90) & (image[884:905, :, 2] < 90)).any(axis=0)
    runs, start = [], None
    for x, flag in enumerate(dark):
        if flag and start is None:
            start = x
        elif not flag and start is not None:
            runs.append((start, x - 1))
            start = None
    merged = []
    for item in runs:
        if merged and item[0] - merged[-1][1] <= 4:
            merged[-1] = (merged[-1][0], item[1])
        else:
            merged.append(item)
    return [0.5 * (left + right) for left, right in merged if right - left >= 2 and 40 <= left <= 1550]


def btc_map(case: dict, image_path: Path) -> TimePriceMap:
    detected = _btc_glyph_centers(image_path)
    for _day, center in BTC_DATE_CENTERS:
        if not any(abs(center - found) <= 1.5 for found in detected):
            raise ReferenceInputError(f"date glyph center {center} was not found on the original still")
    origin = pd.Timestamp("2026-10-20 00:00:00", tz="Asia/Shanghai")
    hours = np.array([
        (pd.Timestamp(day + " 00:00:00", tz="Asia/Shanghai") - origin).total_seconds() / 3600.0
        for day, _x in BTC_DATE_CENTERS
    ])
    xs = np.array([x for _day, x in BTC_DATE_CENTERS], dtype=float)
    slope, intercept = np.polyfit(xs, hours, 1)  # hours = slope * x + intercept
    fitted = slope * xs + intercept
    resid_hours = float(np.max(np.abs(hours - fitted)))
    price = case["price_fit"]

    def x_of_time(ts: pd.Timestamp) -> float:
        elapsed = (pd.Timestamp(ts).tz_convert("Asia/Shanghai") - origin).total_seconds() / 3600.0
        return (elapsed - intercept) / slope

    def price_of_x_factory(equation):
        def price_of_x(x: float) -> float:
            y = equation["m"] * x + equation["c"]
            return price["a"] + price["b"] * y
        return price_of_x

    # slope placeholder; each line replaces it
    dx_per_bar = 1.0 / slope
    return TimePriceMap(
        x_of_time, price_of_x_factory(case["lines"][0]["equation_px"]),
        float(price["b"] * case["lines"][0]["equation_px"]["m"] * dx_per_bar),
        "price equation from the label; date-glyph centers measured on the original still because the label has no time coefficients",
        {
            "price_resid_max": price["resid_max"],
            "measured_time_resid_hours_max": resid_hours,
            "hours_per_px": float(slope),
            "intercept_hours": float(intercept),
            "source": "label price_fit plus measured date centers",
            "not_a_label_edit": True,
        },
    ), price_of_x_factory


def _geometry(candidates, bars, mapper: TimePriceMap, x_left: float, x_right_limit: float, slope_per_bar: float) -> list[dict]:
    t_pos = len(bars) - 1
    positions = np.arange(len(bars))
    times = list(bars.index)
    xs, refs = [], []
    for ts in times:
        x, price = mapper.price_at(ts)
        xs.append(x)
        refs.append(price)
    xs = np.array(xs)
    refs = np.array(refs)
    historical = (xs >= x_left) & (xs <= x_right_limit + 1e-6)
    out = []
    for candidate in candidates:
        prices = _candidate_prices(candidate, positions, t_pos)
        left = pd.Timestamp(candidate["left_time"])
        if left.tzinfo is None:
            left = left.tz_localize("UTC")
        overlap = historical & np.array([pd.Timestamp(ts) >= left for ts in times])
        errors = np.abs(prices[overlap] - refs[overlap]) if overlap.any() else np.array([])
        ref_t = float(refs[-1])
        same_direction = (slope_per_bar < 0 and candidate["slope_per_bar"] < 0) or (slope_per_bar > 0 and candidate["slope_per_bar"] > 0)
        item = {
            "left_time": candidate["left_time"],
            "left_price": candidate["left_price"],
            "fit": candidate["fit"],
            "region": candidate["region"],
            "swing_touches": candidate["swing_touches"],
            "directional_breach": candidate["directional_breach"],
            "price_at_t": candidate["price_at_t"],
            "reference_price_at_t": ref_t,
            "price_diff_at_t": float(candidate["price_at_t"] - ref_t),
            "abs_price_diff_at_t": float(abs(candidate["price_at_t"] - ref_t)),
            "overlap_bars": int(overlap.sum()),
            "max_abs_on_overlap": None if errors.size == 0 else float(errors.max()),
            "median_abs_on_overlap": None if errors.size == 0 else float(np.median(errors)),
            "slope_per_bar": candidate["slope_per_bar"],
            "reference_slope_per_bar": slope_per_bar,
            "slope_diff_per_bar": float(candidate["slope_per_bar"] - slope_per_bar),
            "same_direction": bool(same_direction),
            "in_set": "unknown",
            "selected": False,
        }
        item.update(_rank(candidates, candidate))
        out.append(item)
    return out


def _nearest(rows: list[dict], key: str) -> dict | None:
    usable = [row for row in rows if row[key] is not None]
    if not usable:
        return None
    found = min(usable, key=lambda row: row[key])
    return {**found, "diagnostic_only": True, "not_selected": True, "rule": f"smallest {key} after the candidate set was frozen"}


def compare() -> dict:
    verified = verify_bundle()
    manifest_sha = assert_prior_outputs_unchanged()
    labels = json.loads((BUNDLE / "labels.json").read_text())
    saved = json.loads(CANDIDATES_PATH.read_text())
    manifest, _digest = verify_manifest()
    doge_case = labels["cases"][0]
    btc_case = labels["cases"][1]
    doge_bars = load_doge_spot(manifest)
    btc_bars, _incomplete = load_btc_closed(manifest)
    doge_mapper = doge_map(doge_case)
    btc_mapper, btc_price_factory = btc_map(
        btc_case, BUNDLE / "originals/47990523414610_c01_in28.5s_src5287.5s.jpg"
    )
    doge_left = doge_case["lines"][0]["points"][0]
    doge_right = doge_case["lines"][0]["points"][1]
    x_t = doge_mapper.x_of_time(doge_bars.index[-1])
    doge_rows = _geometry(
        saved["doge"]["display"]["candidates"], doge_bars, doge_mapper,
        doge_left["x"], x_t, doge_mapper.slope_per_bar,
    )
    btc_results = []
    for line in btc_case["lines"]:
        if line["type"] == "horizontal":
            mapped = btc_case["price_fit"]["a"] + btc_case["price_fit"]["b"] * line["y"]
            btc_results.append({
                "line_id": line["line_id"],
                "type": "horizontal",
                "selected": line.get("selected"),
                "labeled_price": line["labeled_price"],
                "mapped_price_from_y": mapped,
                "label_mapped_price": line["mapped_price"],
                "axis_label_minus_pixel_map_usd": float(line["labeled_price"] - mapped),
                "pixel_y": line["y"],
                "not_used_to_move_the_line": True,
                "in_set": "unknown",
            })
            continue
        mapper = TimePriceMap(
            btc_mapper.x_of_time, btc_price_factory(line["equation_px"]),
            float(btc_case["price_fit"]["b"] * line["equation_px"]["m"] / btc_mapper.residual["hours_per_px"]),
            btc_mapper.note, btc_mapper.residual,
        )
        x_cutoff = mapper.x_of_time(btc_bars.index[-1])
        rows = _geometry(
            saved["btc_479905_closed"]["display"]["candidates"], btc_bars, mapper,
            line["points"][0]["x"], x_cutoff, mapper.slope_per_bar,
        )
        btc_results.append({
            "line_id": line["line_id"],
            "type": line["type"],
            "which": line.get("which"),
            "selected": line.get("selected"),
            "right_endpoint_is_historical_anchor": False,
            "mapping_residual": mapper.residual,
            "candidate_count": len(rows),
            "tie_status": saved["btc_479905_closed"]["display"]["unique_status"],
            "tie_count": saved["btc_479905_closed"]["display"]["tie_count"],
            "nearest_by_abs_price_at_t": _nearest(rows, "abs_price_diff_at_t"),
            "nearest_by_max_abs_on_overlap": _nearest(rows, "max_abs_on_overlap"),
            "in_set": "unknown",
            "rows_omitted_from_summary": True,
        })
    # Keep full DOGE rows; they are the comparison. BTC rows are large too but two lines * 152 is fine.
    # The summary above dropped BTC rows. Store them under a key without the huge duplicate note.
    btc_full = []
    for line in btc_case["lines"]:
        if line["type"] == "horizontal":
            continue
        mapper = TimePriceMap(
            btc_mapper.x_of_time, btc_price_factory(line["equation_px"]),
            float(btc_case["price_fit"]["b"] * line["equation_px"]["m"] / btc_mapper.residual["hours_per_px"]),
            btc_mapper.note, btc_mapper.residual,
        )
        rows = _geometry(
            saved["btc_479905_closed"]["display"]["candidates"], btc_bars, mapper,
            line["points"][0]["x"], mapper.x_of_time(btc_bars.index[-1]), mapper.slope_per_bar,
        )
        btc_full.append({"line_id": line["line_id"], "comparisons": rows})
    return {
        "manifest_sha256": manifest_sha,
        "candidates_sha256": CANDIDATES_SHA256,
        "candidates_rewritten": False,
        "bundle_files": verified,
        "in_set": "unknown",
        "selected_changed": False,
        "doge": {
            "reference_line_id": "L1",
            "A_is_unique_bar": False,
            "B_is_historical_anchor": False,
            "B_pixel": {"x": doge_right["x"], "y": doge_right["y"], "role": doge_right["role"]},
            "A_cluster": doge_left["first_anchor_cluster"]["time_range_utc8"],
            "reference_x_at_t": doge_mapper.x_of_time(doge_bars.index[-1]),
            "reference_price_at_t": doge_mapper.price_at(doge_bars.index[-1])[1],
            "label_mapped_price_at_A": doge_left["mapped_price"],
            "mapping_residual": doge_mapper.residual,
            "candidate_count": len(doge_rows),
            "ambiguity": saved["doge"]["display"]["unique_status"],
            "tie_count": saved["doge"]["display"]["tie_count"],
            "tie_region_counts": saved["doge"]["display"]["tie_region_counts"],
            "algorithm_top": saved["doge"]["display"]["top"],
            "nearest_by_abs_price_at_t": _nearest(doge_rows, "abs_price_diff_at_t"),
            "nearest_by_max_abs_on_overlap": _nearest(doge_rows, "max_abs_on_overlap"),
            "nearest_later_region_by_abs_price_at_t": _nearest(
                [row for row in doge_rows if row["region"] == "later"], "abs_price_diff_at_t"
            ),
            "in_set": "unknown",
            "comparisons": doge_rows,
        },
        "btc_479905": {
            "selected": None,
            "closed_open_ms": int(btc_bars["open_time"].iloc[-1]),
            "incomplete_bar_not_included": True,
            "time_map_note": btc_mapper.note,
            "time_map_residual": btc_mapper.residual,
            "lines": btc_results,
            "full_line_comparisons": btc_full,
            "in_set": "unknown",
        },
    }


def write_outputs(out_dir: Path) -> dict:
    before = _sha(CANDIDATES_PATH)
    payload = compare()
    after = _sha(CANDIDATES_PATH)
    if before != after or after != CANDIDATES_SHA256:
        raise ReferenceInputError("candidates.json changed during the reference comparison")
    out_dir.mkdir(parents=True, exist_ok=True)
    # Drop the very large per-candidate BTC/DOGE lists from the plotted path; the json keeps them.
    (out_dir / "reference_comparison.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    from .reference_plots import write_figures
    from .reference_report import build_addendum
    figures = write_figures(out_dir, payload)
    report = out_dir / "REPORT_R2_REFERENCE_ADDENDUM.md"
    report.write_text(build_addendum(payload))
    return {"report": str(report), "comparison": str(out_dir / "reference_comparison.json"), **figures}
