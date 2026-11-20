"""Reference lines for 247712, with the alignment cutoff overriding labels v1."""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pandas as pd

from .constants import CASE_ID, CUTOFF_OPEN, FROZEN_POST_IDS


class FrozenCaseError(RuntimeError):
    """The frozen validation posts must not be fetched or used to tune."""


class ScopeError(ValueError):
    """Only the reviewed 247712 development frame is in this experiment."""


def assert_allowed_case(case_id: str) -> None:
    text = str(case_id)
    for frozen in FROZEN_POST_IDS:
        if frozen in text:
            raise FrozenCaseError(
                f"frozen validation id {frozen} is out of scope; not fetched and not used"
            )
    if text != CASE_ID:
        raise ScopeError(f"this experiment only reads {CASE_ID}, refused {text}")


def _case(labels: dict) -> dict:
    matches = [item for item in labels["cases"] if item["case_id"] == CASE_ID]
    if len(matches) != 1:
        raise ScopeError(f"expected one {CASE_ID} case, found {len(matches)}")
    return matches[0]


def _date_ticks(alignment: str) -> list[tuple[int, int]]:
    match = re.search(r"12=57.*?31=997", alignment)
    if not match:
        raise ScopeError("data_alignment.md is missing the date-tick centers")
    pairs = [(int(day), int(x)) for day, x in re.findall(r"(\d+)=(\d+)", match.group(0))]
    days = [day for day, _ in pairs]
    if days[0] != 12 or days[-1] != 31 or 23 in days or 24 in days:
        raise ScopeError(f"unexpected date ticks: {pairs}")
    return pairs


def load_reference(fixtures: Path) -> dict:
    """Pixel reference plus the alignment corrections. Labels v1 cutoff is not used."""
    fixtures = Path(fixtures)
    labels = json.loads((fixtures / "labels_v1.json").read_text())
    alignment = (fixtures / "data_alignment.md").read_text()
    case = _case(labels)
    if case["symbol_on_chart"] != "BTCUSDT.P" or case["timeframe"] != "1h":
        raise ScopeError("247712 chart header is not BTCUSDT.P 1h")
    if "2024-01-24T10:00:00+08:00" not in case["time_fit"]["playhead_utc8"]:
        raise ScopeError("labels v1 playhead text changed; refusing to guess a new t")
    if "2024-01-24 10:00" not in alignment or "不得作 t" not in alignment and "不能当作 t" not in alignment:
        raise ScopeError("alignment note no longer rejects the axis highlight as t")

    fit = case["price_fit"]
    ticks = _date_ticks(alignment)
    hours = np.array([(day - 12) * 24 for day, _ in ticks], dtype=float)
    xs = np.array([x for _, x in ticks], dtype=float)
    slope, intercept = np.polyfit(xs, hours, 1)  # hours after 2024-01-12 00:00 UTC+8
    origin = pd.Timestamp("2024-01-12 00:00:00", tz="Asia/Shanghai")

    def x_of_time(ts: pd.Timestamp) -> float:
        stamp = pd.Timestamp(ts)
        if stamp.tzinfo is None:
            stamp = stamp.tz_localize("UTC")
        elapsed = (stamp.tz_convert("Asia/Shanghai") - origin).total_seconds() / 3600.0
        return float((elapsed - intercept) / slope)

    def time_of_x(x: float) -> pd.Timestamp:
        elapsed = float(slope * x + intercept)
        return origin + pd.Timedelta(hours=elapsed)

    def price_of_y(y: float) -> float:
        return float(fit["a"] + fit["b"] * y)

    lines = {item["line_id"]: item for item in case["lines"]}
    horizontal = []
    for line_id in ("H1", "H2"):
        item = lines[line_id]
        horizontal.append({
            "line_id": line_id,
            "type": "horizontal",
            "labeled_price": float(item["labeled_price"]),
            "mapped_price": float(item["mapped_price"]),
            "y": float(item["y"]),
            "y_err": float(item["y_err"]),
            "role": "reference_axis_label",
            "note": "轴标签价，不是某根 K 线的 OHLC，也不是光标价",
        })

    trend = lines["L1"]
    equation = trend["equation_px"]
    points = {point["id"]: point for point in trend["points"]}
    left, right = points["A"], points["B"]
    line_m = float(equation["m"])
    line_c = float(equation["c"])

    def y_of_x(x: float) -> float:
        return float(line_m * x + line_c)

    def price_of_x(x: float) -> float:
        return price_of_y(y_of_x(x))

    left_time = time_of_x(float(left["x"]))
    right_time = time_of_x(float(right["x"]))
    usd_per_px = abs(float(fit["b"]))
    # Uncertainty model, not a fitted tolerance. Components are stated in the alignment note.
    l1_floor = float(fit["resid_max"]) + 3.0 * usd_per_px + 7.0 * abs(float(fit["b"]) * line_m)
    h_floor = float(fit["resid_max"]) + 2.0 * usd_per_px
    l1a_center = left_time.tz_convert("UTC")
    return {
        "case_id": CASE_ID,
        "symbol": "BTCUSDT",
        "venue": "binance_um_futures",
        "timeframe": "1h",
        "t_open_utc": CUTOFF_OPEN,
        "rejected_labels_v1_playhead_utc8": case["time_fit"]["playhead_utc8"],
        "rejected_reason": "轴上高亮落在最后一根已完成 K 线右侧的空白里，不是 t",
        "price_fit": {
            "a": float(fit["a"]),
            "b": float(fit["b"]),
            "resid_max": float(fit["resid_max"]),
            "usd_per_px": usd_per_px,
        },
        "time_fit": {
            "ticks": ticks,
            "hours_per_px": float(slope),
            "px_per_hour": float(1.0 / slope),
            "intercept_hours": float(intercept),
            "source": "data_alignment.md 日期刻度中心，覆盖 labels v1 未拟合时间函数的说法",
        },
        "noise_floor_usd": {
            "trendline": l1_floor,
            "horizontal": h_floor,
            "trendline_parts": {
                "price_resid_max": float(fit["resid_max"]),
                "stroke_3px": 3.0 * usd_per_px,
                "time_bias_7px": 7.0 * abs(float(fit["b"]) * line_m),
            },
            "note": "低于该地板的价格差不能解释成画法改进或锚点命中",
        },
        "horizontal": horizontal,
        "trendline": {
            "line_id": "L1",
            "type": "downtrend_line",
            "equation_px": {"m": line_m, "c": line_c, "form": "y = m*x + c"},
            "left": {
                "id": "A",
                "role": "visible_left_endpoint",
                "x": float(left["x"]),
                "y": float(left["y"]),
                "mapped_price": float(left["mapped_price"]),
                "mapped_time_utc": l1a_center,
                "time_uncertainty_hours": 4.0,
                "labels_v1_time": None,
                "is_historical_anchor": False,
                "note": "对齐文件给的是约 ±3–4 小时的时间窗，不是一根已锁定的 K 线",
            },
            "right": {
                "id": "B",
                "role": "future_ray_extent_not_anchor",
                "x": float(right["x"]),
                "y": float(right["y"]),
                "mapped_price": float(right["mapped_price"]),
                "mapped_time_utc": right_time.tz_convert("UTC"),
                "labels_v1_time": None,
                "is_historical_anchor": False,
                "note": "右端是穿过当前 K 线后的射线延长，晚于截止，不能当作历史第二锚",
            },
        },
        "x_of_time": x_of_time,
        "time_of_x": time_of_x,
        "price_of_y": price_of_y,
        "price_of_x": price_of_x,
        "y_of_x": y_of_x,
    }


def reference_samples(reference: dict, bars: pd.DataFrame) -> list[dict]:
    """Prices of the pixel line on completed bars from the left pixel to t.

    The ray past t is not sampled from future OHLC.
    """
    trend = reference["trendline"]
    t_open = reference["t_open_utc"]
    x_left = trend["left"]["x"]
    x_t = reference["x_of_time"](t_open)
    samples = []
    for ts, _row in bars.iterrows():
        x = reference["x_of_time"](ts)
        if x < x_left or x > x_t + 1e-6:
            continue
        samples.append({
            "open_utc": pd.Timestamp(ts).isoformat(),
            "x": x,
            "price": reference["price_of_x"](x),
            "span": "visible_stroke_through_t",
        })
    return samples
