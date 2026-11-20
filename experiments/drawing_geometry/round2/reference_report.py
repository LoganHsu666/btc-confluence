"""Addendum text. in_set stays unknown. Diagnostic nearest lines are not selected."""
from __future__ import annotations


def _fmt(value, digits=4):
    if value is None:
        return "无"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _row(title: str, row: dict | None) -> str:
    if not row:
        return f"{title}无。"
    return (
        f"{title}左端 {row['left_time']}，触点 {row['swing_touches']}，"
        f"算法触点名次 {row['algorithm_touch_rank']}（同触点数 {row['tied_at_that_touch_count']}），"
        f"t 价格差 {_fmt(row['price_diff_at_t'])}，重叠 {row['overlap_bars']} 根，"
        f"最大绝对偏差 {_fmt(row['max_abs_on_overlap'])}，中位 {_fmt(row['median_abs_on_overlap'])}，"
        f"斜率差 {_fmt(row['slope_diff_per_bar'], 8)}，方向相同 {row['same_direction']}。"
        "这是事后诊断，不是 selected。"
    )


def build_addendum(payload: dict) -> str:
    doge = payload["doge"]
    btc = payload["btc_479905"]
    horizontal = next(line for line in btc["lines"] if line["type"] == "horizontal")
    lines = [
        "# R2 参考标注补记",
        "",
        "## 输入核对",
        "",
        f"参考包 12 个文件的 sha256 与 MANIFEST.txt 一致，原图和标签都在 `reference_bundle/` 下读到了。"
        f"上轮 manifest sha256 仍是 `{payload['manifest_sha256']}`。"
        f"上轮 candidates.json sha256 仍是 `{payload['candidates_sha256']}`，本补记没有重写它。"
        "算法、参数、候选集都没有重跑。CAND-S2 仍然禁用。`in_set` 仍然是 unknown，没有因为距离小而改成命中。",
        "",
        "## DOGE 当前段参考线",
        "",
        "标注只描 src0571.5 上已经画出的黑色下降射线。A=(564, 356) 落在一组高点上，时间保持 null，不指定唯一官方 1h。"
        "B=(931, 530) 在 t 之后的空白里，只作射线方向，比较区间停在截止柱，不用 B 当第二锚。"
        f"截止柱上参考价是 {_fmt(doge['reference_price_at_t'])}，对应像素 x={_fmt(doge['reference_x_at_t'], 2)}，小于 931。"
        f"价格轴刻度残差最大 {_fmt(doge['mapping_residual']['price_resid_max'], 6)}，"
        f"时间残差最大 {_fmt(doge['mapping_residual']['time_resid_hours_max'], 2)} 小时，"
        f"标签自己写的时间不确定度是 ±{doge['mapping_residual']['time_uncertainty_hours']} 小时。这些残差单独列出，不并进一条通过率。",
        "",
        f"同一候选集有 {doge['candidate_count']} 条下降线，触点状态 {doge['ambiguity']}，并列 {doge['tie_count']}，"
        f"并列组时间箱 {doge['tie_region_counts']}。",
        "",
        "算法前排仍是远段、触点 6 且已收盘穿越的那一组，t 上价格约 0.116。它们不是本补记新选的线。",
        "",
        _row("按 t 价格绝对差最近的候选：", doge["nearest_by_abs_price_at_t"]),
        _row("按重叠区间最大绝对偏差最近的候选：", doge["nearest_by_max_abs_on_overlap"]),
        _row("只在近段时间箱里、按 t 价格绝对差最近的候选：", doge["nearest_later_region_by_abs_price_at_t"]),
        "",
        "现有排序把远段留在前面，是因为代码先按摆动触点个数降序。"
        "保存下来的集合里，未穿越的远段线最多 5 个触点，而且有 15 条并列；未穿越的近段线最多 3 个触点。"
        "近段线在第一关键字上就排在后面。`select_direction` 的次序是触点数、左锚是否落在旧的「当前段」假设、柱接触段数、左锚位置。"
        "这些键都不读取参考射线的价格。触点更多的远段线即使在 t 上落到约 0.116，仍会排在参考当前段附近、触点更少的线前面。"
        "前三条展示线还有 6 个触点，但它们已经收盘穿越；排序仍先看触点，所以它们出现在列表顶部。这不是对作者意图的推断。",
        "",
        "## 479905 闭柱",
        "",
        f"闭柱最后开盘仍是 {btc['closed_open_ms']}。未闭 21 点柱的官方最终价没有进入这批柱。"
        "两条粉线的 selected 都是 null，本补记不指定哪一条被选用，也不把最近候选改成 selected。",
        "",
        "标签没有日期刻度的数值系数。本附录为了把已有像素方程放到柱时间上，在原图 y=884..905 测量了日期数字中心，"
        f"线性残差最大 {_fmt(btc['time_map_residual']['measured_time_resid_hours_max'], 3)} 小时。"
        "11 月 11 日没有形成单独的暗色数字团；x=1455 与 11 月 10 日相差约两日的间距，故记为 11 月 12 日，不把 1521 附近的团硬写成 11 日。"
        "这不是修改标签，也没有按候选误差去挪这些中心。",
        "",
    ]
    for block in btc["lines"]:
        if block["type"] == "horizontal":
            continue
        lines.append(f"### {block['line_id']} {block.get('which')}")
        lines.append("")
        lines.append(f"候选数 {block['candidate_count']}，触点状态 {block['tie_status']}，并列 {block['tie_count']}。selected={block['selected']}。")
        lines.append(_row("t 价格最近：", block["nearest_by_abs_price_at_t"]))
        lines.append(_row("重叠最大偏差最近：", block["nearest_by_max_abs_on_overlap"]))
        lines.append("")
    lines += [
        "## 水平线 111 USD 差",
        "",
        f"黑色水平线像素 y={horizontal['pixel_y']}，用标签里的价格拟合得到 {_fmt(horizontal['mapped_price_from_y'], 2)} USD。"
        f"轴标签是 {horizontal['labeled_price']} USD。"
        f"二者相差 {_fmt(horizontal['axis_label_minus_pixel_map_usd'], 2)} USD。"
        "图上同时留下像素映射线和轴标签，没有把线挪到轴标签上，也没有把这个差加进斜线偏差。",
        "",
        "## 仍然未知",
        "",
        "- 没有预定命中阈值，所以 in_set 保持 unknown。距离小不等于命中。",
        "- DOGE 的 A 仍是簇，不是唯一棒。B 仍不是历史锚。",
        "- 479905 两条粉线仍没有唯一选用关系。",
        "- 日期中心是本附录的测量。若它和画面阅读不一致，斜线的柱上距离就随之不确定，但不据此改标签。",
        "",
        "## 重复运行",
        "",
        "```bash",
        "cd /workspace",
        "PYTHONPATH=/workspace python3 -m experiments.drawing_geometry.round2.reference_run --out /workspace/artifacts/drawing_geometry_r2",
        "PYTHONPATH=/workspace python3 -m pytest tests/experiments/test_drawing_geometry_r2_reference.py -o addopts= -v --tb=line",
        "```",
        "",
    ]
    return "\n".join(lines)
