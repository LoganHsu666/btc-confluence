"""Candidate-set figures. They do not overlay a fitted copy of an unlabeled line."""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib import font_manager

font_manager.fontManager.addfont("/usr/share/fonts/truetype/wqy/wqy-microhei.ttc")
plt.rcParams["font.family"] = "WenQuanYi Micro Hei"
plt.rcParams["axes.unicode_minus"] = False


def _candles(ax, bars: pd.DataFrame) -> None:
    width = 0.03
    for ts, row in zip(pd.to_datetime(bars.index), bars.itertuples(index=False)):
        color = "#1b7f4e" if row.close >= row.open else "#b42318"
        ax.vlines(ts, row.low, row.high, color=color, linewidth=0.4)
        ax.bar(ts, abs(row.close - row.open), bottom=min(row.open, row.close), width=width, color=color, linewidth=0)


def _lines(ax, bars: pd.DataFrame, rows: list[dict], limit: int = 3) -> None:
    last = bars.index[-1]
    colors = ["#1d4e89", "#0f6e56", "#8a5a00"]
    for index, row in enumerate(rows[:limit]):
        if not row.get("left_time"):
            continue
        start = pd.Timestamp(row["left_time"])
        ax.plot(
            [start, last], [row["left_price"], row["price_at_t"]],
            color=colors[index % len(colors)], linewidth=1.4,
            label=f"触点{row['swing_touches']} {row['fit']} {row['region']}",
        )


def doge_figure(path: Path, bars: pd.DataFrame, result: dict, manifest: dict) -> None:
    view = bars.loc[pd.Timestamp("2025-01-15", tz="UTC"):]
    fig, ax = plt.subplots(figsize=(14, 6))
    _candles(ax, view)
    _lines(ax, bars, result["display"]["top"])
    far = pd.to_datetime(manifest["doge"]["evaluation_bins_not_algorithm_inputs"]["far_hover_open_ms"], unit="ms", utc=True)
    ax.axvline(far, color="#7a4eab", linestyle="--", linewidth=1, label="证据远起点悬停棒（不是算法输入）")
    ax.axvline(bars.index[-1], color="#444444", linestyle=":", linewidth=0.8)
    ax.set_title("DOGE 现货 1h 候选集。in_set=unknown。没有用像素误差反推他的线。")
    ax.set_ylabel("价格")
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)


def btc_figure(path: Path, bars: pd.DataFrame, result: dict) -> None:
    view = bars.loc[pd.Timestamp("2026-10-20", tz="UTC"):]
    fig, ax = plt.subplots(figsize=(14, 6))
    _candles(ax, view)
    _lines(ax, bars, result["display"]["top"])
    ax.axvline(bars.index[-1], color="#444444", linestyle=":", linewidth=0.8, label="最后一根已完成柱")
    ax.set_title("479905 BTC 永续 1h，只含 close_time 早于 21:59:46 UTC+8 的完整柱。不评 Top-1。")
    ax.set_ylabel("价格")
    ax.legend(loc="upper right", fontsize=8)
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)
