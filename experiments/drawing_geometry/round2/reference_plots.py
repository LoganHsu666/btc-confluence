"""Updated comparison figures. Old figures are not overwritten."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager

from .load import load_btc_closed, load_doge_spot, verify_manifest
from .reference_compare import BUNDLE, doge_map, btc_map

font_manager.fontManager.addfont("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
plt.rcParams["font.family"] = "WenQuanYi Micro Hei"
plt.rcParams["axes.unicode_minus"] = False


def _candles(ax, bars):
    for ts, row in zip(pd.to_datetime(bars.index), bars.itertuples(index=False)):
        color = "#1b7f4e" if row.close >= row.open else "#b42318"
        ax.vlines(ts, row.low, row.high, color=color, linewidth=0.4)
        ax.bar(ts, abs(row.close - row.open), bottom=min(row.open, row.close), width=0.03, color=color, linewidth=0)


def _segment(ax, row, bars, **style):
    if not row or not row.get("left_time"):
        return
    start = pd.Timestamp(row["left_time"])
    if start.tzinfo is None:
        start = start.tz_localize("UTC")
    ax.plot([start, bars.index[-1]], [row["left_price"], row["price_at_t"]], **style)


def doge_figure(path: Path, payload: dict) -> None:
    import json
    manifest, _ = verify_manifest()
    bars = load_doge_spot(manifest)
    case = json.loads((BUNDLE / "labels.json").read_text())["cases"][0]
    mapper = doge_map(case)
    epoch = pd.Timestamp("2025-01-01 00:00:00", tz="Asia/Shanghai")
    clock = case["time_fit"]["seconds"]
    view = bars.loc[pd.Timestamp("2025-01-15", tz="UTC"):]
    fig, ax = plt.subplots(figsize=(14, 6.5))
    _candles(ax, view)
    xs = []
    times = []
    prices = []
    x_t = payload["doge"]["reference_x_at_t"]
    x = 564.0
    while x <= x_t:
        seconds = clock["a"] + clock["b"] * x
        ts = epoch + pd.Timedelta(seconds=seconds)
        times.append(ts.tz_convert("UTC"))
        prices.append(mapper.price_of_x(x))
        xs.append(x)
        x += 8
    ax.plot(times, prices, color="black", linewidth=1.8, label="原参考当前段线（到 t，不含 B）", zorder=5)
    # Ray control end, not an anchor.
    seconds_b = clock["a"] + clock["b"] * 931
    t_b = (epoch + pd.Timedelta(seconds=seconds_b)).tz_convert("UTC")
    ax.plot(
        [times[-1], t_b], [prices[-1], mapper.price_of_x(931)],
        color="black", linestyle="--", linewidth=1, label="B 射线控制端，不是历史锚", zorder=5,
    )
    for index, row in enumerate(payload["doge"]["algorithm_top"]):
        _segment(
            ax, row, bars, color="#b42318", linewidth=1.2,
            linestyle="-" if index == 0 else "--",
            label="算法触点前排（远段，不是 selected）" if index == 0 else None, zorder=4,
        )
    nearest = payload["doge"]["nearest_by_abs_price_at_t"]
    _segment(
        ax, nearest, bars, color="#1d4e89", linewidth=1.6, linestyle=":",
        label="事后诊断：t 价格最近，不是 selected", zorder=6,
    )
    later = payload["doge"]["nearest_later_region_by_abs_price_at_t"]
    if later and (not nearest or later["left_time"] != nearest["left_time"]):
        _segment(
            ax, later, bars, color="#0f6e56", linewidth=1.5,
            label="事后诊断：近段箱内 t 价格最近，不是 selected", zorder=6,
        )
    ax.axvline(bars.index[-1], color="#444444", linestyle=":", linewidth=0.8)
    ax.set_title("DOGE：算法远段前排 与 原参考当前段线。蓝/绿虚线或点线只是事后距离，不改变候选集。")
    ax.set_ylabel("价格")
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def btc_figure(path: Path, payload: dict) -> None:
    import json
    manifest, _ = verify_manifest()
    bars, _ = load_btc_closed(manifest)
    case = json.loads((BUNDLE / "labels.json").read_text())["cases"][1]
    mapper, factory = btc_map(case, BUNDLE / "originals/47990523414610_c01_in28.5s_src5287.5s.jpg")
    view = bars.loc[pd.Timestamp("2026-10-20", tz="UTC"):]
    fig, ax = plt.subplots(figsize=(14, 6.5))
    _candles(ax, view)
    origin = pd.Timestamp("2026-10-20 00:00:00", tz="Asia/Shanghai")
    hours_per_px = mapper.residual["hours_per_px"]
    intercept = mapper.residual["intercept_hours"]
    colors = {"L1": "#b42318", "L2": "#8a5a00"}
    x_t = mapper.x_of_time(bars.index[-1])
    for line in case["lines"]:
        if line["type"] == "horizontal":
            mapped = case["price_fit"]["a"] + case["price_fit"]["b"] * line["y"]
            ax.axhline(mapped, color="black", linewidth=1.1, label=f"水平线像素映射 {mapped:.1f}")
            ax.axhline(line["labeled_price"], color="black", linestyle=":", linewidth=1,
                       label=f"轴标签 {line['labeled_price']}（不挪线）")
            continue
        price_of_x = factory(line["equation_px"])
        times, prices = [], []
        x = line["points"][0]["x"]
        while x <= x_t:
            hours = hours_per_px * x + intercept
            ts = (origin + pd.Timedelta(hours=hours)).tz_convert("UTC")
            times.append(ts)
            prices.append(price_of_x(x))
            x += 12
        ax.plot(times, prices, color=colors[line["line_id"]], linewidth=1.5, label=f"原参考 {line['line_id']}（selected=null）")
    with open("/workspace/artifacts/drawing_geometry_r2/candidates.json") as handle:
        top = json.load(handle)["btc_479905_closed"]["display"]["top"]
    for index, row in enumerate(top):
        _segment(
            ax, row, bars, color="#1d4e89", linewidth=1.1, linestyle="--" if index else "-",
            label="算法触点前排（不是 selected）" if index == 0 else None,
        )
    for block in payload["btc_479905"]["lines"]:
        if block.get("type") == "horizontal":
            continue
        nearest = block["nearest_by_abs_price_at_t"]
        _segment(
            ax, nearest, bars, color="#0f6e56", linewidth=1.2, linestyle=":",
            label=f"事后诊断最近 {block['line_id']}，不是 selected",
        )
    ax.axvline(bars.index[-1], color="#444444", linestyle=":", linewidth=0.8)
    ax.set_ylim(70000, 95000)
    ax.set_title("479905 闭柱：原参考两线 selected=null。绿点线是事后距离，不升成 selected。")
    ax.set_ylabel("价格")
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def write_figures(out_dir: Path, payload: dict) -> dict:
    doge = out_dir / "doge_candidates_with_reference.png"
    btc = out_dir / "btc479905_closed_with_reference.png"
    doge_figure(doge, payload)
    btc_figure(btc, payload)
    return {"doge_with_reference": str(doge), "btc_with_reference": str(btc)}
