"""Chinese R2-E1 report. Pass counts are not drawing success, and unknown is not a hit."""
from __future__ import annotations


def _fmt(value, digits=4):
    if value is None:
        return "无"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _line_sentence(prefix: str, line: dict | None) -> str:
    if not line:
        return f"{prefix}没有可单列的线。"
    return (
        f"{prefix}左端 {line['left_time']} 价格 {_fmt(line['left_price'])}，"
        f"斜率每根 {_fmt(line['slope_per_bar'], 8)}，t 上价格 {_fmt(line['price_at_t'])}，"
        f"摆动触点 {line['swing_touches']}，拟合 {line['fit']}，外部时间箱 {line['region']}。"
    )


def build_report(result: dict, manifest: dict) -> str:
    doge = result["doge"]
    display = doge["display"]
    fractal = doge["fractal"]
    btc = result["btc_479905_closed"]
    provisional = result["btc_479905_provisional"]
    prior = result["btc_247712_consistency"]
    bins = manifest["doge"]["evaluation_bins_not_algorithm_inputs"]
    lines = [
        "# R2-E1 候选集评价",
        "",
        "## 结论",
        "",
        f"这一轮只跑预注册的 R2-E1。manifest sha256 是 `{result['manifest_sha256']}`。"
        "CAND-S2 两段检测保持禁用。人工方框只作为外部时间箱，不进入选点。"
        "没有新的价格门槛，也没有用参考误差挑选参数。`in_set` 全部是 unknown，unknown 不是命中。",
        "",
        f"DOGE 现货 1h 用微秒 CSV 换成毫秒后，最后一根完成柱开盘 {doge['last_open_ms']}，收盘 {doge['last_close_ms']}。"
        f"图头四价与这根完全一致，棒身份残差 {doge['header_match_residual']}。线的像素映射没有做成，残差是空。"
        f"zigzag×3ATR、影线、0.25 ATR 这条假设下降候选 {display['pool_down']} 条，其中两点种子 {display['two_point_down']} 条。"
        f"远段占比 {_fmt(display['far_share_of_pool'])}，近段箱 {display['later_region_in_pool']} 条，两箱之间 {display['between_in_pool']} 条。"
        f"触点严格最多的状态是 {display['unique_status']}（{display['unique_reason']}，并列 {display['tie_count']}）。"
        f"这 {display['tie_count']} 条未穿越线的外部时间箱是 {display['tie_region_counts']}。"
        f"CAND-S1 观察：{display['cand_s1']}。",
        "",
        _line_sentence("触点严格唯一的线：", display["unique_selected"]),
        _line_sentence("旧 H-T7 次序打出来的工程标记：", display["engineering_tie_break_preferred"]),
        "",
        "近段箱里有候选，只说明有线的左端落在证据所写的第二段时间之后。CAND-S2 没有启用，不能把这件事写成自动分段成功，也不能写成他的线已经 in_set。",
        "",
        f"479905 永续 1h 的默认结果只用 close_time 早于截图 1793627986000 的完整柱，共 {btc['bars']} 根，最后开盘 {btc['last_open_ms']}。"
        f"21:00 UTC+8 那根已排除：{btc['incomplete_bar_excluded']}。官方收盘和截图读数差 {btc['close_discrepancy_usd']} USD，记在映射项，没有加进任何画线误差。"
        f"1h 两条线哪条被选用仍然未知，Top-1 准确率没有计算。下降候选 {btc['display']['pool_down']} 条，触点状态 {btc['display']['unique_status']}。",
        "",
        f"部分柱敏感性使用截图 OHLC 77779.3 / 78236.4 / 77580.0 / 77936.6，标记 provisional，不是官方完成柱。"
        f"它的触点状态是 {provisional['display']['unique_status']}，最后开盘 {provisional['last_open_ms']}。它不替换默认闭柱结果。",
        "",
        f"247712 BTC 永续按原容差重跑：基线最大绝对偏差 {_fmt(prior['baseline_max_abs_usd'], 4)} USD，"
        f"展示组合 {_fmt(prior['display_max_abs_usd'], 4)} USD，地板 {_fmt(prior['noise_floor_usd'], 4)} USD，"
        f"与首轮数字一致：{prior['unchanged_from_round1_report']}。没有重调 150 USD。",
        "",
        "12 小时不做行情级评分。截图里的改锚只说明截止没有锁定，不进入分数。",
        "",
        "## 锁定的选择",
        "",
        "CAND-S1、CAND-R1、CAND-R2 是定性规则。怎么切两段是 CAND-S2，本轮禁用。0.25 ATR、zigzag×3ATR、分形左右 3 都是沿用首轮的工程假设，不是颜驰规则。两点历史种子保留。未来空白上的投影端不作为淘汰两点种子的理由。",
        "",
        f"DOGE 远段箱：左端开盘 ≤ {bins['far_region_open_ms_lte']}（2025-01-31 13:00 UTC+8）。"
        f"近段箱：左端开盘 ≥ {bins['later_region_open_ms_gte']}（2025-02-14 05:00 UTC+8）。中间是歧义，不算近段命中。",
        "",
        "479905 的 README 写过 open_time ≤ 1793624400000。那个开盘时刻的 close_time 是 1793627999999，晚于截图 21:59:46 UTC+8（1793627986000）。默认评测改用 close_time 严格早于截图时刻。这个选择写在 manifest 里，不是事后按误差改的。",
        "",
        "## 连续几何量",
        "",
        "DOGE 没有锁定的像素方程，所以没有「他的线在 t 的价格」可以相减。下表是程序线自己的 t 价格、斜率和左端。距离列是空。",
        "",
    ]
    for row in display["top"]:
        lines.append(
            f"- zigzag 前排：左端 {row['left_time']} / {_fmt(row['left_price'])}，t 价格 {_fmt(row['price_at_t'])}，"
            f"斜率 {_fmt(row['slope_per_bar'], 8)}，触点 {row['swing_touches']}，箱 {row['region']}，到参考线的距离：无。"
        )
    lines += [
        "",
        f"分形左右 3、同一 0.25 ATR：下降候选 {fractal['pool_down']} 条，远段占比 {_fmt(fractal['far_share_of_pool'])}，"
        f"近段箱 {fractal['later_region_in_pool']}，触点状态 {fractal['unique_status']}，"
        f"并列组时间箱 {fractal['tie_region_counts']}，CAND-S1 观察 {fractal['cand_s1']}。"
        "这是并列假设，不是按误差选出的更好定义。zigzag 的并列组全在远段，分形的并列组大多在近段箱，两套假设并不给出同一个远近结论。",
        "",
        "479905 同样没有把 80287.1 或 79620.2 指定成被保留的那条。候选的 t 价格如下，不计算 Top-1。",
        "",
    ]
    for row in btc["display"]["top"]:
        lines.append(
            f"- 闭柱前排：左端 {row['left_time']} / {_fmt(row['left_price'])}，t 价格 {_fmt(row['price_at_t'])}，"
            f"斜率 {_fmt(row['slope_per_bar'], 8)}，触点 {row['swing_touches']}。"
        )
    base_rows = [row for row in doge["baseline"]["down_pool"] if row["selected_by_keep_per_tf"]]
    lines += ["", "仓库基线 TrendlineTracker 仍是每方向最多一条，只作对照。", ""]
    if base_rows:
        row = base_rows[0]
        lines.append(
            f"DOGE 基线入选左端 {row['left_time']} 价格 {_fmt(row['left_price'])}，外部时间箱 {row['region']}，t 价格 {_fmt(row['price_at_t'])}。"
        )
    else:
        lines.append("DOGE 基线没有入选的下降线。")
    btc_base = [row for row in btc["baseline"]["down_pool"] if row["selected_by_keep_per_tf"]]
    if btc_base:
        row = btc_base[0]
        lines.append(f"479905 闭柱基线入选左端 {row['left_time']}，t 价格 {_fmt(row['price_at_t'])}。它是 keep_per_tf 的一条，不是他的选用声明。")
    else:
        lines.append("479905 闭柱基线没有入选的下降线。")
    lines += [
        "",
        "## 失败与不确定",
        "",
        "- 静帧文件不在交接包里，声明路径也不存在。没有做像素映射，也没有用算法拟合误差反推标签。",
        "- `in_set` 是 unknown。候选集再大也不记成命中。",
        "- DOGE 的当前段线有没有进入集合，缺可靠的线方程，不能判真或假。近段箱计数不是这个判断。",
        f"- DOGE zigzag 的 CAND-S1 观察是 {display['cand_s1']}。若它是 uncertain，就没有唯一首选，远起点也就不是唯一首选；这不是自动切段成功。",
        "- 479905 1h 选用哪一条不是唯一标签，不评 Top-1。32.4 USD 收盘差不进入画线误差。",
        "- 12h 截止不明，本轮不评分。454111 没有 Coinbase 同源数据，不做棒级对照。",
        "- 冻结编号 346692、887678、307859 没有打开。",
        "",
        "## 测试所指",
        "",
        "本轮测试只检查 manifest 哈希、现货/永续拒绝、微秒与毫秒是同一时刻、未来柱不改变 t 前输出、未完成柱的官方最终价不漏进闭柱结果、两点种子不被空白端删除、以及把 in_set 写成命中会被拒绝。通过这些测试不表示画法成功。",
        "",
        "## 重复运行",
        "",
        "```bash",
        "cd /workspace",
        "PYTHONPATH=/workspace python3 -m experiments.drawing_geometry.round2.run_r2e1 --out /workspace/artifacts/drawing_geometry_r2",
        "PYTHONPATH=/workspace python3 -m pytest tests/experiments/test_drawing_geometry_r2.py -o addopts= -v --tb=line",
        "```",
        "",
    ]
    return "\n".join(lines)
