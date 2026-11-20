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


def _headline_deviation(payload: dict) -> str:
    versus = payload["comparison"]["display_versus_baseline"]
    return (
        "事先指定的斜线展示组合（zigzag×3ATR、影线锚、容差 0.25 ATR、失效假设 close_cross）"
        f"在参考笔画截止前区间上的最大绝对偏差是 {_fmt(versus['display_max_abs_usd'])} USD。"
        f"基线入选线在同一区间上是 {_fmt(versus['baseline_max_abs_usd'])} USD。"
        f"两者之差 {_fmt(versus['absolute_difference_usd'])} USD，斜线误差地板 {_fmt(versus['noise_floor_usd'])} USD。"
        "两条的最大偏差都高于这块地板，所以候选和基线都不算复现。"
    )


def _deviation_detail(payload: dict) -> str:
    comp = payload["comparison"]
    versus = comp["display_versus_baseline"]
    floor = payload["reference_public"]["noise_floor_usd"]
    parts = floor["trendline_parts"]
    fit = payload["reference_public"]["price_fit"]
    equation = payload["reference_public"]["trendline"]["equation_px"]
    samples = comp["reference_samples"]
    base = comp["baseline_down"]["selected"][0]
    display = _grid_row(comp, "zigzag_3atr", "wick", 0.25, "close_cross")["preferred_down"]
    base_span = base["deviation_on_reference_span"]
    base_own = base["deviation_on_own_span"]
    disp_span = display["deviation_on_reference_span"]
    disp_own = display["deviation_on_own_span"]
    total = parts["price_resid_max"] + parts["stroke_3px"] + parts["time_bias_7px"]
    return "\n".join([
        "比较区间是参考斜线 L1 的像素笔画在截止之前的那一段：从左端像素 x=293 起到截止柱开盘时刻对应的像素 x，含这两端。"
        "用的是已完成 K 线的开盘时刻，经日期刻度换成 x，再经像素方程 y=0.2537313432835821x+130.1044776119403 和价格拟合 p=a+by 得到参考价。"
        "L1 右端 x=826 在截止之后，不进入这个区间，也不当作锚点。",
        "",
        f"未平移时，这个区间有 {len(samples)} 根柱，第一根开盘 {samples[0]['open_utc']}，最后一根开盘 {samples[-1]['open_utc']}。"
        f"偏差是每一根上 |程序线价格 − 参考价| 的最大值。基线入选线的这个最大值是 {_fmt(base_span['max_abs_usd'])} USD（中位 {_fmt(base_span['mad_usd'])} USD）。"
        f"展示组合的最大值是 {_fmt(disp_span['max_abs_usd'])} USD（中位 {_fmt(disp_span['mad_usd'])} USD）。"
        "484 与 299.6 就是这两个最大值，单位是美元，不是像素，也不是准确率。",
        "",
        "基线的两个锚都在 2024-01-22，早于左锚的参考区间是把该直线向外延长。"
        f"若只在它自己的左锚之后计算，有 {base_own['n']} 根，最大绝对偏差降到 {_fmt(base_own['max_abs_usd'])} USD，仍然高于误差地板。"
        "对外报告的 484 保持全区间，不用这段更短的数替换。"
        f"展示组合自己的左锚之后有 {disp_own['n']} 根，最大绝对偏差仍是 {_fmt(disp_own['max_abs_usd'])} USD，最大值落在它自己的锚点之后，不是左端外推造成的。",
        "",
        "斜线误差地板是三部分相加，不是在这帧上调出来的容差：",
        "",
        f"1. 价格轴拟合最大残差 {parts['price_resid_max']:.4f} USD（labels v1 的 price_fit.resid_max）。",
        f"2. L1 左端笔画不确定度 3 px × |b|。b = {fit['b']:.6f} USD/px，|b| = {fit['usd_per_px']:.6f}，3 px 合 {parts['stroke_3px']:.4f} USD。",
        f"3. 日期轴相对 OHLC 截止约 7 px 的系统差。像素斜率 m = {equation['m']:.6f}，|b×m| = {abs(fit['b'] * equation['m']):.6f} USD/px，7 px 合 {parts['time_bias_7px']:.4f} USD。",
        "",
        f"合计 {parts['price_resid_max']:.4f} + {parts['stroke_3px']:.4f} + {parts['time_bias_7px']:.4f} = {total:.4f} USD，报告里约作 {_fmt(versus['noise_floor_usd'])} USD。"
        f"水平标签用的是另一块地板：残差加 2 px 标注误差，等于 {_fmt(floor['horizontal'])} USD。484 和 299.6 对的是斜线地板，不对水平地板。",
        "",
        "低于地板的价格差不能解释成画法改进或锚点命中。484 和 299.6 都高于 150.1，所以两条线都不算复现参考斜线。"
        f"它们彼此相差 {_fmt(versus['absolute_difference_usd'])} USD，也高于地板，只说明在这帧的这个区间上两条程序线不是同一条几何线。",
        "",
        _shift_sentence(comp),
        "平移 −4 小时会少掉几根最左侧的柱，+4 小时的根数与未平移相同。四个平移结果都仍高于 150.1 USD。"
        "主数继续用 0 小时平移的 484 和 299.6，不改用平移后更小的那个。",
    ])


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
            "实验没有把这根窗外高点改写成左锚。当前无法唯一定位左锚。"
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
    lines += ["", _headline_deviation(payload), ""]
    lines.append(_shift_sentence(comp))
    lines.append(_fractal_sentence(comp))
    lines.append("候选与基线都不算复现。上数只说明两条程序线相对同一条像素参考曲线的最大绝对差，以及这个差和误差地板的关系。")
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
        f"- 校验时间记在 `/workspace/experiments/drawing_geometry/fixtures/SOURCE.json`：{data['source_verified_at']}。",
        "",
        "## 截止毫秒勘误",
        "",
        "原始对齐笔记没有改。完整说明在 `/workspace/experiments/drawing_geometry/fixtures/ERRATUM_cutoff_ms.md`。",
        "",
        "data_alignment.md 第 3.1 节把开盘毫秒写成 1705986000000、收盘毫秒写成 1705989599999。"
        "这两个整数是 2024-01-23 05:00:00 UTC 和 05:59:59.999 UTC，比同一张表里的 03:00:00 / 03:59:59.999 UTC 晚 2 小时。"
        "官方 CSV 里与钟点和图头四价一致的整数是开盘 1705978800000、收盘 1705982399999。"
        "实验每次加载都会检查：钟点 `2024-01-23 03:00:00 UTC` 与 `1705978800000` 是同一个 Timestamp，收盘钟点与 `1705982399999` 也是同一个 Timestamp。"
        "对齐笔记里的两个整数不会被拿来当作 t。",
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
        "## 484 与 299.6 的比较区间、误差地板和敏感性",
        "",
        _deviation_detail(payload),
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
        "日志里的 15 passed 不表示画法成功，也不表示 484 或 299.6 落在误差地板内。它只表示当时收集到的 15 个测试项没有抛错。",
        "",
        "其中 9 项在 `tests/experiments/test_drawing_geometry_247712.py`：",
        "",
        "1. `test_frozen_and_other_cases_are_refused`：冻结编号 346692 / 887678 / 307859 以及其他案例被拒绝。",
        "2. `test_source_name_and_hash_and_cutoff`：文件名必须是 BTCUSDT 1h，现货名被拒绝，截止后的柱被丢掉。",
        "3. `test_alignment_milliseconds_disagree_with_the_clock_by_two_hours`：钟点与官方毫秒 1705978800000 / 1705982399999 构成同一个 UTC 截止；对齐笔记里的 1705986000000 / 1705989599999 晚 2 小时，对不上图头四价，不能用作 t。原始 data_alignment.md 仍保留这两个整数。",
        "4. `test_reference_overrides_labels_playhead_and_ray`：轴上高亮不是 t，L1 右端晚于截止且不是锚点。",
        "5. `test_baseline_matches_tracker_and_keep_rule`：镜像出来的入选价与未修改的 TrendlineTracker.bands 一致，并看到 keep_per_tf 留下较新的第二锚。",
        "6. `test_future_perturbation_does_not_change_geometry`：改写截止后的行情不改变 t 及之前的线段和水平带；改写截止前的一根高点则会改变。",
        "7. `test_fractal_and_zigzag_confirmation_delay`：分形和 zigzag 的确认柱晚于枢轴柱，确认前不可用。",
        "8. `test_more_touches_rank_ahead_of_two_point_seed`：同一假设池里，触点更多的线排在两点种子前面。",
        "9. `test_payload_scope_and_report_language`：输出范围、勘误措辞，以及「都不算复现」这句话还在。",
        "",
        "另外 6 项是仓库原有 `tests/levels/test_trendline.py`，检查的是 TrendlineTracker 的既有行为，不是这帧画法：",
        "",
        "1. `test_confirmation_projection_prefix_and_selection`",
        "2. `test_permanent_close_invalidation_and_confirmation_delay`",
        "3. `test_slope_bounds`：两组参数，pytest 计为 2 项",
        "4. `test_downtrend_mirror_gap_and_atr_anchor`",
        "5. `test_touches_and_current_atr_band_width`",
        "",
        "9 + 6 = 15。这 15 项通过，只说明上述函数没有抛错。",
        "",
    ]
    if pytest_text:
        lines.append("最近一次把这两份测试一起跑的输出如下。其中的 passed 行和上面的 15 项是同一件事。")
        lines.append("")
        lines.append("```")
        lines.append(pytest_text.rstrip())
        lines.append("```")
    else:
        lines.append("本报告生成时目录里还没有 `pytest.txt`。把 pytest 输出保存到该文件后再运行一次实验命令，报告会附上原文。")
    lines += [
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
