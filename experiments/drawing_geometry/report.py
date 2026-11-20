"""Chinese experiment report. Numbers come from the payload, not from a fitted narrative."""
from __future__ import annotations


def _preferred_sentence(payload: dict) -> str:
    preferred = None
    for row in payload["display_slope"]["down"]["top"]:
        if row.get("preferred"):
            preferred = row
    if preferred is None:
        return "事先指定的 zigzag 展示组合在下降方向没有候选。"
    return (
        f"被标成当前更采用的下降线从 {preferred['left_time']} 的 {preferred['left_price']:.1f} 起，"
        f"拟合 {preferred['fit']}，摆动触点 {preferred['swing_touches']}，"
        f"t 上价格 {_fmt(preferred['price_at_t'])}。"
        f"收盘相对阻力方向穿越：{preferred['directional_breach']}；"
        f"收到线的另一侧超过缓冲：{preferred['fell_through_other_side']}。"
        "失效标记来自假设 H-T8，线本身仍留在图上。"
    )


def _grid_row(comp, swing, anchor, tol, invalidation):
    for row in comp["hypothesis_grid_preferred_down"]:
        if (row["swing"], row["anchor"], row["tol_atr"], row["invalidation"]) == (swing, anchor, tol, invalidation):
            return row
    return None


def _shift_sentence(comp) -> str:
    display = _grid_row(comp, "zigzag_3atr", "wick", 0.25, "close_cross")
    selected = comp["baseline_down"]["selected"]
    if not display or not selected:
        return "时间平移对照缺少展示线或基线。"
    def brief(rows):
        return " / ".join(f"{item['shift_hours']:+d}小时 {_fmt(item['max_abs_usd'])}" for item in rows)
    return (
        "把日期刻度平移 ±4 小时后，展示组合最大偏差为 "
        + brief(display["preferred_down"]["time_shift_sensitivity"])
        + "；基线为 "
        + brief(selected[0]["time_shift_sensitivity"])
        + "。主结论仍用未平移的刻度，不取平移后更小的数。"
    )


def _fractal_sentence(comp) -> str:
    fractal = _grid_row(comp, "fractal_3", "wick", 0.25, "close_cross")
    zigzag = _grid_row(comp, "zigzag_3atr", "wick", 0.25, "close_cross")
    if not fractal or not zigzag:
        return ""
    return (
        f"同一容差下，分形左右 3 的当前更采用线有 {fractal['preferred_down']['swing_touches']} 个摆动触点，"
        f"最大偏差 {_fmt(fractal['preferred_down']['deviation_on_reference_span']['max_abs_usd'])} USD；"
        f"zigzag 的当前更采用线有 {zigzag['preferred_down']['swing_touches']} 个摆动触点，"
        f"最大偏差 {_fmt(zigzag['preferred_down']['deviation_on_reference_span']['max_abs_usd'])} USD。"
        "触点个数只在同一套摆动定义里排序，不能拿来跨定义宣称更接近参考线。"
    )


def _fmt(value, digits=1):
    if value is None:
        return "无"
    return f"{value:.{digits}f}"


def _display_horizontal_rows(payload):
    spec = payload["display_horizontal_spec"]
    rows = []
    for cell in payload["comparison"]["horizontal_grid"]:
        hypo = cell["hypothesis"]
        if (
            hypo["bandwidth_atr"] == spec["bandwidth_atr"]
            and hypo["stall"] == spec["stall"]
            and hypo["min_stalls"] == spec["min_stalls"]
            and hypo["merge_slope_touches"] is False
            and hypo["anchor"].endswith("wick")
        ):
            rows.append(cell)
    return rows


def build_report(payload: dict, pytest_text: str | None = None) -> str:
    data = payload["data"]
    base = payload["baseline_summary"]
    comp = payload["comparison"]
    resolution = comp["l1a_resolution"]
    versus = comp["display_versus_baseline"]
    nearest = resolution["nearest_visible_high"]
    lines = [
        "# 247712 趋势线与水平位隔离几何对照",
        "",
        "## 结论",
        "",
        "这是一次离线几何对照，只使用已审阅的 247712 BTCUSDT 永续 1 小时开发样本。"
        "截止停在最后一根已完成 K 线：开盘 2024-01-23 03:00:00 UTC，收盘 2024-01-23 03:59:59.999 UTC。"
        "开盘不早于 2024-01-23 04:00:00 UTC 的柱没有进入选点、确认、拟合或排序。",
        "",
        f"图头四价 40059.0 / 40121.2 / 39972.5 / 40000.1 在两月官方 UM 1h 里只命中这一根。"
        f"工作帧 {data['cutoff_bars']} 根，其中可见窗口从 2024-01-11 16:00 UTC（2024-01-12 00:00 UTC+8）起有 {data['visible_bars']} 根。"
        "12 月 K 线只留在 ATR 预热里，默认不作为画面上的锚点。",
        "",
        "labels v1 把轴上高亮「2024-01-24 10:00 UTC+8」写成当时 t。data_alignment.md 覆盖这条截止："
        "该高亮在最后一根可见 K 线右侧的空白轴上，实验没有把它当作 t，也没有把 L1 的右端当作历史锚点。",
        "",
    ]
    if resolution["resolved_to_one_bar"]:
        lines.append("L1-A 的价格和时间窗同时落在一根已完成 K 线上。")
    else:
        lines.append(
            "L1-A 没有解析到唯一的历史 K 线。"
            f"对齐文件给出的点估计约 2024-01-16 18:20 UTC+8，不确定度 ±4 小时；"
            f"在这个窗口里，高点落在映射价 {resolution['mapped_price']:.1f} 的标注地板内的 K 线有 {len(resolution['bars_inside_price_floor'])} 根。"
            f"可见窗口里离该映射价最近的高点在 {nearest['open_utc']}，高点 {nearest['high']:.1f}，"
            f"距点估计 {nearest['hours_from_point_estimate']:.1f} 小时，"
            f"{'落在窗口内' if nearest['inside_stated_window'] else '落在窗口外'}。"
            "实验没有把这根窗外高点改写成左锚。"
        )
    lines += [
        "",
        f"仓库 `TrendlineTracker` 在本帧发布 {base['published_down']} 条下降线和 {base['published_up']} 条上升线。"
        f"下降方向进入保留池的线有 {base['pool_down']} 条，构造时被间距、斜率或收盘穿越丢掉的尝试有 {base['rejected_count']} 次。"
        f"`min_anchors` 不是 2 时构造函数拒绝初始化：{base['min_anchors_other_than_two_raises']}。"
        "这是把现有代码跑在截止帧上的观察。它不证明两锚点或每周期一条就是本帧画法和参考线有偏差的唯一原因。",
        "",
    ]
    drop = base["down_dropped_higher_touch"]
    if drop["observed"]:
        lines.append(
            f"下降池里，入选线的第二锚在 {drop['selected_anchor_b']}，额外触点 {drop['selected_extra_touches']}。"
            f"有 {len(drop['dropped'])} 条额外触点更多、但第二锚更旧的线没有被 `keep_per_tf=1` 发布。"
            "排序键先看第二锚新旧，触点只在第二锚相同时才比较。本帧能看到这个取舍；不能把同一句话外推到其他视频。"
        )
    else:
        lines.append("本帧下降池里，没有出现「触点更多却因为第二锚更旧而被丢掉」的线。两锚点和单候选限制是否造成偏差，不能靠这一条观察定论。")
    lines += ["", f"事先指定的斜线展示组合是 zigzag×3ATR、影线锚、容差 0.25 ATR、失效假设 close_cross。它在参考斜线时间跨度上的最大绝对偏差是 {_fmt(versus['display_max_abs_usd'])} USD。基线入选线的同一指标是 {_fmt(versus['baseline_max_abs_usd'])} USD。两者之差 {_fmt(versus['absolute_difference_usd'])} USD，映射地板 {_fmt(versus['noise_floor_usd'])} USD。"]
    if versus["display_max_abs_usd"] is not None and versus["baseline_max_abs_usd"] is not None:
        if versus["display_max_abs_usd"] > versus["noise_floor_usd"] and versus["baseline_max_abs_usd"] > versus["noise_floor_usd"]:
            lines.append("两条线的最大偏差都高于地板。数值较小的一条仍然落在标注不确定度外面，不能写成已经画出参考斜线。")
    lines.append(_shift_sentence(comp))
    lines.append(_fractal_sentence(comp))
    if versus["difference_exceeds_noise_floor"]:
        lines.append("两条程序线之间的差大于不确定度地板，所以本帧上能看出它们不是同一条几何线。这只是这一张开发图上的差，假设组合是事先指定的。")
    else:
        lines.append("两条程序线之间的差没有超过不确定度地板。实验不能据此声称候选画法比基线更接近参考线。")
    lines += [
        "",
        "水平位和斜线分开生成。水平带按摆动价聚合，斜线候选允许多个触点，两点种子可以留在池里，但触点更少时排在后面。图上的线是展示组合，不是按本帧偏差挑出来的赢家。",
        "",
        "本报告不给出复现准确率，也不给出交易盈亏。冻结验证编号 346692、887678、307859 没有获取，也没有用来调参。",
        "",
        "## 原话证据与工程假设",
        "",
        "候选规格 `machine_spec_candidate_v1` 把来源支持的要求留在定性层：水平位是多次停下或上不去的位置，可以是一条带；斜线按接触点连接，接触点多则更有参考价值；可以先有多条再标当前更采用的一条；起点过远时看当前这一段；跌破后还看回抽。",
        "",
        "下面这些数字都是假设，状态为 hypothesis，不称作颜驰规则：水平带宽 0.25 / 0.5 / 1.0 ATR，停滞次数 2 和 3，影线进入或收盘进入，斜线触点是否并入水平带；斜线锚用影线或实体，摆动用分形左右 3 或 ZigZag 3 ATR，容差 0.15 / 0.25 / 0.50 ATR，每方向先留 3 条，失效用收盘穿越或穿越后再回抽。排序主关键字是摆动触点个数，其次是左锚是否落在「当前段」假设里。当前段起点用可见窗口内倒数第三个已确认摆动，这也是假设。近水平的种子交给水平聚合，斜率绝对值超过 1 ATR/根的种子被排除，避免把单根插针当成趋势线。",
        "",
        "仓库 `config.yaml` 里的 `trendline` 与 `indicators.swing_pivot` 是本仓库的工程配置。实验只读取它们来跑基线，没有改配置，也没有把它们写成颜驰规则。",
        "",
        "## 数据与来源",
        "",
        f"- 品种与场所：{data['symbol']} UM futures，1h。文件名不含 SPOT。CSV 没有品种列，身份由文件名、官方月度路径和校验和确定。",
        f"- 官方 zip SHA256 与 data_alignment.md 一致：2023-12 `{data['zip_sha256']['2023-12']}`，2024-01 `{data['zip_sha256']['2024-01']}`。",
        f"- 上传 CSV 与 zip 内成员字节一致：2023-12 `{data['csv_sha256']['2023-12']}`，2024-01 `{data['csv_sha256']['2024-01']}`。",
        f"- 两月各 {data['bars_per_month']} 根，间隔 1 小时，12 月最后一根与 1 月第一根连续。",
        f"- 校验时间记在 fixtures/SOURCE.json：{data['source_verified_at']}。",
        "",
        "## 基线在本帧的行为",
        "",
        "基线用仓库默认 zigzag（3 ATR）已确认摆动，调用未修改的 `TrendlineTracker`。镜像函数把发布前的池子记下来，并在测试里核对入选价与 `bands()` 一致。",
        "",
    ]
    for row in payload["baseline_published"]:
        lines.append(
            f"- 发布 `{row['label']}`，t 上的价格 {_fmt(row['price'])}，权重 {_fmt(row['weight'], 2)}。"
        )
    if not payload["baseline_published"]:
        lines.append("- 截止时刻没有发布趋势线。")
    lines += ["", "下降池：", ""]
    for row in payload["baseline_down_pool"]:
        lines.append(
            f"- {'入选' if row['selected'] else '未入选'} {row['anchor_a_time']} → {row['anchor_b_time']}，"
            f"价格 {row['anchor_a_price']:.1f} → {row['anchor_b_price']:.1f}，"
            f"额外触点 {row['extra_touches']}，t 上价格 {row['price_at_t']:.1f}。{row['selection_reason']}"
        )
    lines += [
        "",
        "仓库摆动聚类（分形 n=3、最近 10 个、0.3% 间距）是另一套水平输出，图上用紫色点线。它不是水平聚合假设。",
        "",
        "## 候选斜线与水平带",
        "",
        payload["display_down_reason"],
        "",
        _preferred_sentence(payload),
        "",
        f"画面外的已确认摆动没有当作锚点：zigzag 展示组合排除 {payload['display_slope'].get('offscreen_anchors_excluded')} 个，"
        f"分形展示组合排除 {payload['display_slope_fractal'].get('offscreen_anchors_excluded')} 个。",
        "",
        f"只在可见窗口上重新检测摆动时，下降方向当前更采用的左端是 {payload['visible_only_left_time']}。"
        f"用全截止帧检测、再丢掉画面外锚点时，左端是 {payload['display_left_time']}。"
        "两套检测都写在结果里。实验没有挑选更接近参考线的那一套当作方法。",
        "",
        "水平展示组合是带宽 0.5 ATR、影线停滞、最少 2 次、不并入斜线触点。分形和 zigzag 两种种子并列。",
        "",
    ]
    for cell in _display_horizontal_rows(payload):
        anchor = cell["hypothesis"]["anchor"]
        for line_id, item in cell["levels"].items():
            lines.append(
                f"- {anchor} 相对 {line_id}：区间距离 {_fmt(item['distance_usd'])} USD，"
                f"到中心 {_fmt(item['distance_to_center_usd'])} USD，"
                f"落在水平地板内：{item['within_noise_floor']}。"
                + (
                    f" 最近带 {item['band']['lo']:.1f}–{item['band']['hi']:.1f}，停滞 {item['band']['stall_episodes']}，角色 {item['band']['role']}。"
                    if item["band"] else " 没有满足最少停滞次数的带。"
                )
            )
    lines += [
        "",
        "其余带宽、停滞定义、最少次数和是否并入斜线触点都在 `deviation.json` 的 `horizontal_grid` 里，按假设编号排列，不按距离排序。",
        "",
        "## 几何偏差",
        "",
        f"斜线地板由三部分相加：价格拟合最大残差、左端 3 像素笔画、日期轴约 7 像素系统差。"
        f"合计 {_fmt(versus['noise_floor_usd'])} USD。水平地板用 2 像素标注误差加价格残差，见 `deviation.json`。",
        "",
        "偏差在参考笔画的截止前时段上计算，也就是像素左端到 t，不把 L1-B 的时刻拿来拟合。线如果比这段短，另报它自己锚点之后的偏差，避免只用外推段说话，也不把较短的那段换成主结论。",
        "",
        "主结论使用未平移的日期刻度。±4 小时平移只作为不确定度，写在各条 `time_shift_sensitivity` 里，不取其中更小的偏差。",
        "",
        "## 失败点与不确定度",
        "",
    ]
    for item in payload["failures"]:
        lines.append(f"- {item}")
    lines += [
        "",
        "## 重复运行",
        "",
        "```bash",
        "cd /workspace",
        "PYTHONPATH=/workspace python3 -m experiments.drawing_geometry.run --out artifacts/drawing_geometry_247712",
        "PYTHONPATH=/workspace python3 -m pytest tests/experiments/test_drawing_geometry_247712.py -q",
        "```",
        "",
        "两次运行应得到相同的线段 JSON。命令不连接交易所下单接口，不跑盈亏回测，不改 `TrendlineTracker`。",
        "",
        "## 测试",
        "",
    ]
    if pytest_text:
        lines.append("```")
        lines.append(pytest_text.rstrip())
        lines.append("```")
    else:
        lines.append("本报告生成时还没有附上 pytest 输出。运行上面的 pytest 命令后，把输出保存到本目录的 `pytest.txt` 再执行一次实验命令，报告会附上该输出。")
    lines += [
        "",
        "单测覆盖：截止后的行情被改写时，t 及之前的线段和水平带不变；摆动点在右侧确认之前不可用，确认柱晚于枢轴柱；文件名、1h 间隔、官方 CSV 校验和和截止四价不符时拒绝；冻结编号和其他案例不能进入拟合；L1 右端的映射时间晚于截止。",
        "",
        "## 产物",
        "",
    ]
    for key, value in payload["artifacts"].items():
        lines.append(f"- {key}: `{value}`")
    lines += [
        "",
        "## 未做",
        "",
        "- 未改策略、风控、调度和 `TrendlineTracker`。",
        "- 未接实盘，未跑盈亏回测，未合并主分支。",
        "- 未打开或下载冻结清单 346692 / 887678 / 307859。",
        "- 未用本帧挑选假设，未把开发样本的几何差写成可外推的准确率。",
        "",
    ]
    return "\n".join(lines)
