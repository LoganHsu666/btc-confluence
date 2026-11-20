"""Run the isolated 247712 geometry comparison and write artifacts."""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from .baseline import run_baseline
from .candidate import _preferred_record, generate
from .constants import (
    ALIGNMENT_CLOSE_MS_AS_WRITTEN,
    ALIGNMENT_OPEN_MS_AS_WRITTEN,
    CASE_ID,
    CSV_SHA256,
    CUTOFF_CLOSE,
    CUTOFF_OPEN,
    DISPLAY_HORIZONTAL,
    FIXTURES,
    FORBIDDEN_FROM,
    HEADER_CLOSE_MS,
    HEADER_OHLC,
    HEADER_OPEN_MS,
    SYMBOL,
    VISIBLE_START,
    ZIP_SHA256,
)
from .data import apply_cutoff, load_reviewed_months
from .geometry import compare, dropped_higher_touch
from .plot import write_figures
from .reference import assert_allowed_case, load_reference
from .report import build_report


def to_builtin(value):
    if callable(value):
        return None
    if isinstance(value, dict):
        return {str(key): to_builtin(item) for key, item in value.items() if not callable(item)}
    if isinstance(value, (list, tuple)):
        return [to_builtin(item) for item in value]
    if isinstance(value, pd.Timestamp):
        return value.isoformat()
    if isinstance(value, np.ndarray):
        return to_builtin(value.tolist())
    if isinstance(value, np.floating):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, np.integer):
        return int(value)
    if isinstance(value, np.bool_):
        return bool(value)
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value


def _write(path: Path, payload) -> None:
    path.write_text(json.dumps(to_builtin(payload), ensure_ascii=False, indent=2) + "\n")


def _failures(reference, comparison, horizontal_rows, visible_left, display_left) -> list[str]:
    failures = []
    resolution = comparison["l1a_resolution"]
    if not resolution["resolved_to_one_bar"]:
        failures.append(
            "L1-A 的时间窗和映射价不能同时落到唯一一根已完成 K 线。实验停止在这个不确定度上，没有改锚。"
        )
    right = pd.Timestamp(reference["trendline"]["right"]["mapped_time_utc"])
    if right <= CUTOFF_OPEN:
        failures.append("时间映射把 L1 右端放在截止之前，和「射线右端不是历史锚点」冲突。斜线锚点对照失败。")
    else:
        failures.append(
            f"L1 右端映射到 {right.isoformat()}，晚于截止。它只画成射线延长，不进入候选锚点。"
        )
    failures.append("轴上高亮 2024-01-24 10:00 UTC+8 位于未来空白，实验使用的 t 是 2024-01-23 03:00 UTC 开盘的已完成柱。")
    versus = comparison["display_versus_baseline"]
    if versus["difference_exceeds_noise_floor"]:
        failures.append(
            "展示组合和基线相对参考曲线的最大偏差之差大于映射地板。这只记录本帧几何差，没有据此改参数，也不能写成画法已改进。"
        )
    else:
        failures.append(
            "展示组合和基线的偏差差没有超过映射地板。不能声称候选画法更接近参考线。"
        )
    for cell in horizontal_rows:
        for line_id, item in cell["levels"].items():
            if item["within_noise_floor"]:
                failures.append(
                    f"{cell['hypothesis']['anchor']} 对 {line_id} 的区间距离落在水平标注地板内。"
                    "地板内的重合不能写成已经复现该水平线。"
                )
            else:
                failures.append(
                    f"{cell['hypothesis']['anchor']} 在事先指定的 0.5 ATR 影线假设下，"
                    f"{line_id} 轴标签距最近带 {_fmt(item['distance_usd'])} USD，超出水平地板。"
                    "实验没有为了盖住这个标签去改带宽。"
                )
    if visible_left != display_left:
        failures.append(
            f"摆动检测若只用可见窗口，下降线左端是 {visible_left}；若用截止前全部已加载柱再丢掉画面外锚点，左端是 {display_left}。"
            "两种历史范围都保留，没有选更接近参考线的一种。"
        )
    if ALIGNMENT_OPEN_MS_AS_WRITTEN - HEADER_OPEN_MS != 7_200_000 or ALIGNMENT_CLOSE_MS_AS_WRITTEN - HEADER_CLOSE_MS != 7_200_000:
        failures.append("data_alignment.md 的毫秒整数与官方 K 线的差值不是预期的 2 小时，截止对照需要重查。")
    else:
        failures.append(
            "data_alignment.md 第 3 节把开盘毫秒写成 1705986000000、收盘毫秒写成 1705989599999，"
            "比同一格里的 03:00 / 03:59:59.999 UTC 以及官方 K 线各晚 2 小时。"
            "实验采用钟点和官方 OHLC 命中的那根，没有改用那两个整数。"
        )
    failures.append("冻结验证编号 346692、887678、307859 未获取、未打开、未调参。")
    failures.append(
        "当前无法唯一定位左锚。候选与基线在参考笔画截止前的比较区间上，最大绝对偏差都高于斜线误差地板，两者都不算复现。"
    )
    failures.append("本实验不报告复现准确率，也不报告交易是否有效。pytest 的通过数只表示列出的测试函数没有抛错。")
    return failures


def _fmt(value):
    if value is None:
        return "无"
    return f"{value:.1f}"


def _horizontal_rows(comparison):
    rows = []
    for cell in comparison["horizontal_grid"]:
        hypo = cell["hypothesis"]
        if (
            hypo["bandwidth_atr"] == DISPLAY_HORIZONTAL["bandwidth_atr"]
            and hypo["stall"] == DISPLAY_HORIZONTAL["stall"]
            and hypo["min_stalls"] == DISPLAY_HORIZONTAL["min_stalls"]
            and hypo["merge_slope_touches"] is False
        ):
            rows.append(cell)
    return rows


def build_payload(fixtures: Path = FIXTURES) -> dict:
    assert_allowed_case(CASE_ID)
    raw = load_reviewed_months(fixtures)
    future = int((raw.index >= FORBIDDEN_FROM).sum())
    bars = apply_cutoff(raw)
    reference = load_reference(fixtures)
    if bars.index.max() != reference["t_open_utc"]:
        raise RuntimeError("cutoff bar and reference t diverged")
    baseline = run_baseline(bars)
    generated = generate(bars)
    comparison = compare(reference, bars, baseline, generated)
    preferred = _preferred_record(generated["display_slope"], "down")
    visible = generated["visible_window_only_preferred_down"]
    visible_row = None
    if visible:
        for row in visible["top"]:
            if row["id"] == visible["preferred_id"]:
                visible_row = row
    display_left = None if preferred is None else preferred["left_time"]
    visible_left = None if visible_row is None else visible_row["left_time"]
    horizontal_rows = _horizontal_rows(comparison)
    published = baseline["tracker_bands"]
    down_pool = [row for row in baseline["pool"] if row["side"] == "down"]
    up_pool = [row for row in baseline["pool"] if row["side"] == "up"]
    payload = {
        "case_id": CASE_ID,
        "symbol": SYMBOL,
        "venue": "binance_um_futures",
        "timeframe": "1h",
        "t_open_utc": CUTOFF_OPEN,
        "t_close_utc": CUTOFF_CLOSE,
        "header_ohlc": HEADER_OHLC,
        "data": {
            "symbol": SYMBOL,
            "zip_sha256": ZIP_SHA256,
            "csv_sha256": CSV_SHA256,
            "source_verified_at": "2026-11-20T08:10:00Z",
            "bars_per_month": 744,
            "future_bars_in_january_file": future,
            "cutoff_bars": int(len(bars)),
            "visible_bars": int((bars.index >= VISIBLE_START).sum()),
            "forbidden_from_utc": FORBIDDEN_FROM,
        },
        "reference_public": {
            "rejected_labels_v1_playhead_utc8": reference["rejected_labels_v1_playhead_utc8"],
            "noise_floor_usd": reference["noise_floor_usd"],
            "horizontal": reference["horizontal"],
            "trendline": reference["trendline"],
            "time_fit": reference["time_fit"],
            "price_fit": reference["price_fit"],
        },
        "baseline_summary": {
            "published_down": sum(1 for row in published if row["label"].endswith("TL:down")),
            "published_up": sum(1 for row in published if row["label"].endswith("TL:up")),
            "pool_down": len(down_pool),
            "pool_up": len(up_pool),
            "rejected_count": baseline["rejected_count"],
            "min_anchors_other_than_two_raises": baseline["min_anchors_other_than_two_raises"],
            "trendline_config": baseline["trendline_config"],
            "pivot_method": baseline["pivot_method"],
            "down_dropped_higher_touch": dropped_higher_touch(baseline["pool"], "down"),
            "up_dropped_higher_touch": dropped_higher_touch(baseline["pool"], "up"),
            "called_yanchi_rule": False,
        },
        "baseline_published": published,
        "baseline_down_pool": down_pool,
        "baseline_up_pool": up_pool,
        "baseline_swing_bands": baseline["swing_pivot_bands"],
        "display_down_reason": generated["display_slope"]["down"]["reason"],
        "display_left_time": display_left,
        "visible_only_left_time": visible_left,
        "display_slope": generated["display_slope"],
        "display_slope_fractal": generated["display_slope_fractal"],
        "display_horizontal_spec": DISPLAY_HORIZONTAL,
        "comparison": comparison,
        "generated_horizontal": generated["horizontal"],
        "generated_slope_cells": generated["slope"]["cells"],
        "failures": [],
    }
    payload["failures"] = _failures(reference, comparison, horizontal_rows, visible_left, display_left)
    payload["_bars"] = bars
    payload["_reference"] = reference
    payload["_baseline"] = baseline
    payload["_generated"] = generated
    return payload


def write_artifacts(payload: dict, out_dir: Path, pytest_text: str | None = None) -> dict:
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    figures = write_figures(
        out_dir, payload["_bars"], payload["_reference"], payload["_baseline"], payload["_generated"], payload["comparison"]
    )
    segments = {
        "case_id": CASE_ID,
        "t_open_utc": CUTOFF_OPEN,
        "t_close_utc": CUTOFF_CLOSE,
        "ray_right_is_anchor": False,
        "reference_horizontal": payload["reference_public"]["horizontal"],
        "reference_trend_endpoints": payload["reference_public"]["trendline"],
        "reference_trend_samples": payload["comparison"]["reference_samples"],
        "baseline_pool": payload["baseline_down_pool"] + payload["baseline_up_pool"],
        "display_zigzag": payload["display_slope"],
        "display_fractal": payload["display_slope_fractal"],
        "display_horizontal": [
            cell for cell in payload["generated_horizontal"]
            if cell["hypothesis"]["bandwidth_atr"] == 0.5
            and cell["hypothesis"]["stall"] == "wick"
            and cell["hypothesis"]["min_stalls"] == 2
            and cell["hypothesis"]["merge_slope_touches"] is False
        ],
    }
    deviation = {
        "noise_floor_usd": payload["reference_public"]["noise_floor_usd"],
        "l1a_resolution": payload["comparison"]["l1a_resolution"],
        "display_versus_baseline": payload["comparison"]["display_versus_baseline"],
        "baseline_down": payload["comparison"]["baseline_down"],
        "hypothesis_grid_preferred_down": payload["comparison"]["hypothesis_grid_preferred_down"],
        "horizontal_grid": payload["comparison"]["horizontal_grid"],
        "repository_swing_bands": payload["comparison"]["repository_swing_bands"],
        "failures": payload["failures"],
    }
    artifacts = {
        "report": str(out_dir / "REPORT.md"),
        "segments": str(out_dir / "segments.json"),
        "deviation": str(out_dir / "deviation.json"),
        "baseline": str(out_dir / "baseline.json"),
        "candidates": str(out_dir / "candidates.json"),
        **figures,
    }
    payload["artifacts"] = artifacts
    pytest_path = out_dir / "pytest.txt"
    if pytest_text is None and pytest_path.exists():
        pytest_text = pytest_path.read_text()
    report = build_report(payload, pytest_text)
    (out_dir / "REPORT.md").write_text(report)
    _write(out_dir / "segments.json", segments)
    _write(out_dir / "deviation.json", deviation)
    _write(out_dir / "baseline.json", {
        "summary": payload["baseline_summary"],
        "published": payload["baseline_published"],
        "down_pool": payload["baseline_down_pool"],
        "up_pool": payload["baseline_up_pool"],
        "swing_bands": payload["baseline_swing_bands"],
    })
    _write(out_dir / "candidates.json", {
        "status": "hypothesis",
        "not_a_yanchi_rule": True,
        "display_slope": payload["display_slope"],
        "display_slope_fractal": payload["display_slope_fractal"],
        "slope_cells": payload["generated_slope_cells"],
        "horizontal": payload["generated_horizontal"],
        "visible_only_left_time": payload["visible_only_left_time"],
    })
    return artifacts


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="247712 offline trendline and horizontal geometry comparison")
    parser.add_argument("--out", default="artifacts/drawing_geometry_247712")
    parser.add_argument("--fixtures", default=str(FIXTURES))
    args = parser.parse_args(argv)
    payload = build_payload(Path(args.fixtures))
    artifacts = write_artifacts(payload, Path(args.out))
    print(json.dumps({"artifacts": artifacts, "failures": payload["failures"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
