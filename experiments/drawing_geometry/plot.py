"""Comparison figures. Reference, baseline, and hypothesis lines stay visually distinct."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
import pandas as pd

from .constants import CUTOFF_OPEN, VISIBLE_START

font_manager.fontManager.addfont("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
plt.rcParams["font.family"] = "WenQuanYi Micro Hei"
plt.rcParams["axes.unicode_minus"] = False


def _candles(ax, bars: pd.DataFrame) -> None:
    width = 0.03
    index = pd.to_datetime(bars.index)
    for ts, row in zip(index, bars.itertuples(index=False)):
        color = "#1b7f4e" if row.close >= row.open else "#b42318"
        ax.vlines(ts, row.low, row.high, color=color, linewidth=0.6)
        ax.bar(
            ts, abs(row.close - row.open), bottom=min(row.open, row.close),
            width=width, color=color, align="center", linewidth=0,
        )


def _segment(record, bars, t_open):
    if not record.get("left_time"):
        return [], []
    start = pd.Timestamp(record["left_time"])
    times = [ts for ts in bars.index if start <= ts <= t_open]
    if len(times) < 2:
        return [], []
    prices = [
        record["anchor_price"] + record["slope_per_bar"] * (int(bars.index.get_loc(ts)) - record["anchor_pos"])
        for ts in times
    ]
    return times, prices


def _reference_curve(reference, bars, t_open):
    x_left = reference["trendline"]["left"]["x"]
    x_t = reference["x_of_time"](t_open)
    times, prices = [], []
    for ts in bars.index:
        if ts < VISIBLE_START:
            continue
        x = reference["x_of_time"](ts)
        if x_left <= x <= x_t + 1e-9:
            times.append(ts)
            prices.append(reference["price_of_x"](x))
    ray_times, ray_prices = [], []
    right = reference["trendline"]["right"]["mapped_time_utc"]
    cursor = t_open
    while cursor < right:
        cursor += pd.Timedelta(hours=6)
        if cursor > right:
            cursor = pd.Timestamp(right)
        ray_times.append(cursor)
        ray_prices.append(reference["price_of_x"](reference["x_of_time"](cursor)))
        if cursor >= right:
            break
    return times, prices, ray_times, ray_prices


def _draw_reference(ax, reference, bars):
    times, prices, ray_t, ray_p = _reference_curve(reference, bars, CUTOFF_OPEN)
    ax.plot(times, prices, color="black", linewidth=1.6, label="参考 L1（像素方程，截止前）", zorder=4)
    if ray_t:
        ax.plot(
            [times[-1], *ray_t] if times else ray_t,
            [prices[-1], *ray_p] if prices else ray_p,
            color="black", linewidth=1.0, linestyle="--",
            label="L1 射线右端（截止后，不是锚点）", zorder=4,
        )
    for level in reference["horizontal"]:
        ax.axhline(
            level["labeled_price"], color="black", linewidth=1.0,
            label=f"参考 {level['line_id']} 轴标签 {level['labeled_price']:.1f}",
        )
    left = reference["trendline"]["left"]["mapped_time_utc"]
    half = pd.Timedelta(hours=reference["trendline"]["left"]["time_uncertainty_hours"])
    ax.axvspan(left - half, left + half, color="#f4c430", alpha=0.25, label="L1-A 时间窗 ±4 小时", zorder=0)
    ax.axvline(CUTOFF_OPEN, color="#444444", linewidth=0.8, linestyle=":")


def _draw_baseline(ax, bars, baseline):
    labeled = {"selected": False, "other": False}
    for row in baseline["pool"]:
        if row["side"] != "down":
            continue
        record = {
            "left_time": row["anchor_a_time"],
            "anchor_price": row["anchor_b_price"],
            "anchor_pos": row["anchor_b_pos"],
            "slope_per_bar": row["slope_per_bar"],
        }
        times, prices = _segment(record, bars, CUTOFF_OPEN)
        if not times:
            continue
        if row["selected"]:
            label = None if labeled["selected"] else "基线入选（keep_per_tf）"
            labeled["selected"] = True
            ax.plot(times, prices, color="#b42318", linewidth=1.4, label=label, zorder=5)
        else:
            label = None if labeled["other"] else "基线未入选候选"
            labeled["other"] = True
            ax.plot(times, prices, color="#ef8c3a", linewidth=1.0, linestyle="--", label=label, zorder=5)


def _draw_candidates(ax, bars, block, color, label_prefix):
    for row in block["top"]:
        times, prices = _segment(row, bars, CUTOFF_OPEN)
        if not times:
            continue
        preferred = row.get("preferred", False)
        ax.plot(
            times, prices,
            color=color,
            linewidth=1.8 if preferred else 1.0,
            linestyle="-" if preferred else "--",
            label=f"{label_prefix} {'当前更采用' if preferred else '候选'} 触点{row['swing_touches']}",
            zorder=6 if preferred else 3,
        )


def slope_figure(path: Path, bars, reference, baseline, generated) -> None:
    view = bars.loc[VISIBLE_START:]
    fig, axes = plt.subplots(2, 1, figsize=(14, 11), sharex=True)
    panels = (
        (axes[0], generated["display_slope"], "假设组合 zigzag×3ATR / 影线锚 / 容差 0.25ATR"),
        (axes[1], generated["display_slope_fractal"], "并列摆动定义 fractal 左右 3 / 影线锚 / 容差 0.25ATR"),
    )
    for ax, cell, title in panels:
        _candles(ax, view)
        _draw_reference(ax, reference, bars)
        _draw_baseline(ax, bars, baseline)
        _draw_candidates(ax, bars, cell["down"], "#1d4e89", "下降")
        _draw_candidates(ax, bars, cell["up"], "#0f6e56", "上升")
        reason = cell["down"]["reason"]
        ax.text(
            0.01, 0.02, "取舍：" + reason,
            transform=ax.transAxes, fontsize=8, va="bottom",
            bbox={"boxstyle": "round", "facecolor": "white", "alpha": 0.85},
        )
        ax.set_title(title + "（事先指定，不是按本帧误差挑的）")
        ax.set_ylabel("价格")
        ax.legend(loc="upper right", fontsize=7, ncol=2)
        ax.set_ylim(38000, 49000)
    axes[-1].set_xlabel("K 线开盘（UTC）。虚线右端没有使用截止后的行情。")
    fig.suptitle("247712 BTCUSDT 永续 1h  参考线 / 仓库基线 / 多候选", fontsize=14)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def _display_horizontal_cells(generated):
    spec = generated["display_horizontal_spec"]
    found = []
    for cell in generated["horizontal"]:
        hypo = cell["hypothesis"]
        if (
            hypo["bandwidth_atr"] == spec["bandwidth_atr"]
            and hypo["stall"] == spec["stall"]
            and hypo["min_stalls"] == spec["min_stalls"]
            and hypo["merge_slope_touches"] == spec["merge_slope_touches"]
        ):
            found.append(cell)
    return found


def _interval_distance(price, band) -> float:
    if band["lo"] <= price <= band["hi"]:
        return 0.0
    return min(abs(price - band["lo"]), abs(price - band["hi"]))


def _bands_for_chart(bands, reference):
    """Nearest band to each reference label, plus separated high-stall bands."""
    chosen = []
    used = []
    for level in reference["horizontal"]:
        if not bands:
            break
        nearest = min(bands, key=lambda band: (_interval_distance(level["labeled_price"], band), -band["stall_episodes"]))
        chosen.append((level["line_id"], nearest))
        used.append(nearest)
    for band in bands:
        if len(chosen) >= 4:
            break
        if any(not (band["hi"] < other["lo"] or band["lo"] > other["hi"]) for other in used):
            continue
        chosen.append(("其他", band))
        used.append(band)
    return chosen


def horizontal_figure(path: Path, bars, reference, baseline, generated) -> None:
    view = bars.loc[VISIBLE_START:]
    cells = _display_horizontal_cells(generated)
    fig, axes = plt.subplots(len(cells) or 1, 1, figsize=(14, 5.2 * max(len(cells), 1)), sharex=True)
    if len(cells) <= 1:
        axes = [axes]
    colors = {"fractal_3_wick": "#1d4e89", "zigzag_3atr_wick": "#0f6e56"}
    roles = {"support": "支撑", "resistance": "阻力", "undecided": "未定"}
    for ax, cell in zip(axes, cells):
        _candles(ax, view)
        for level in reference["horizontal"]:
            ax.axhline(
                level["labeled_price"], color="black", linewidth=1.2,
                label=f"参考 {level['line_id']} {level['labeled_price']:.1f}",
            )
        color = colors.get(cell["hypothesis"]["anchor"], "#1d4e89")
        for tag, band in _bands_for_chart(cell["bands"], reference):
            ax.axhspan(band["lo"], band["hi"], color=color, alpha=0.22, zorder=0)
            ax.text(
                view.index[8], band["hi"],
                f"{tag} {roles.get(band['role'], band['role'])} 停滞{band['stall_episodes']}",
                fontsize=8, color=color, va="bottom",
            )
        labeled_swing = False
        for band in baseline["swing_pivot_bands"]:
            ax.axhline(
                band["price"], color="#7a4eab", linewidth=0.7, linestyle=":", alpha=0.7,
                label=None if labeled_swing else "仓库摆动聚类",
            )
            labeled_swing = True
        ax.axvline(CUTOFF_OPEN, color="#444444", linewidth=0.8, linestyle=":")
        ax.set_title(
            f"水平聚合假设 {cell['hypothesis']['anchor']} / 带宽 {cell['hypothesis']['bandwidth_atr']} ATR"
            " / 影线停滞 / 最少 2 次。图上只标离参考标签最近的带，其余带在 JSON。"
        )
        ax.set_ylabel("价格")
        ax.legend(loc="upper right", fontsize=8)
        ax.set_ylim(38000, 49000)
    axes[-1].set_xlabel("停滞只计可见窗口。12 月 K 线不作为锚。紫点线是仓库聚类，不是这组假设。")
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def deviation_figure(path: Path, comparison: dict) -> None:
    rows = comparison["hypothesis_grid_preferred_down"]
    labels, values = [], []
    invalidation_name = {"close_cross": "cross", "close_cross_and_retest": "retest"}
    swing_name = {"fractal_3": "frac", "zigzag_3atr": "zigzag"}
    for row in rows:
        dev = row["preferred_down"]["deviation_on_reference_span"]
        labels.append(
            f"{swing_name[row['swing']]} {row['anchor']} {row['tol_atr']} {invalidation_name[row['invalidation']]}"
        )
        values.append(None if not dev else dev["max_abs_usd"])
    fig, ax = plt.subplots(figsize=(16, 6))
    floor = comparison["display_versus_baseline"]["noise_floor_usd"]
    positions = list(range(len(values)))
    colors = ["#9aa0a6" if value is not None and value <= floor else "#1d4e89" for value in values]
    ax.bar(positions, [0 if value is None else value for value in values], color=colors)
    base = comparison["display_versus_baseline"]["baseline_max_abs_usd"]
    if base is not None:
        ax.axhline(base, color="#b42318", linewidth=1.2, label=f"基线入选线最大偏差 {base:.0f} USD")
    ax.axhline(floor, color="black", linestyle="--", linewidth=1.0, label=f"映射不确定度地板 {floor:.0f} USD")
    ax.set_xticks(positions)
    ax.set_xticklabels(labels, rotation=90, ha="center", fontsize=7)
    ax.set_ylabel("相对参考 L1 的最大绝对偏差（USD）")
    ax.set_title("假设网格的偏差。灰色不超过地板。没有按最小偏差挑选，也不是准确率。")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def write_figures(directory: Path, bars, reference, baseline, generated, comparison) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    paths = {
        "slope_plot": directory / "slope_compare.png",
        "horizontal_plot": directory / "horizontal_compare.png",
        "deviation_plot": directory / "deviation_grid.png",
    }
    slope_figure(paths["slope_plot"], bars, reference, baseline, generated)
    horizontal_figure(paths["horizontal_plot"], bars, reference, baseline, generated)
    deviation_figure(paths["deviation_plot"], comparison)
    return {key: str(path) for key, path in paths.items()}
