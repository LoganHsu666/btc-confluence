# confluence：共振聚类

## 用途
将价位带合并成区间，只按不同层计数与计分，确认层不能独立形成区域。输入 LevelBand 列表，输出 Zone 列表，可通过 `.to_dict()` 输出 JSON。

## 公共接口
从 `btc_confluence.confluence` 导入：

- `build_zones(bands, tol_pct=0.003, *, max_zone_width_pct=0.006, core_layers, confirm_layers, weights) -> list[Zone]`
- `nearest_support(zones, price, min_core_hits) -> Zone | None`
- `next_resistance(zones, price, min_core_hits) -> Zone | None`

仅对 core_layers 的带按 lo 排序聚类：下一带 lo <= 当前簇最大 hi*(1+tol_pct)，且合并后 hi/lo-1 <= max_zone_width_pct 才加入，否则新建簇。单个核心原始带若已超过宽度上限则忽略，不裁剪或虚构边界。区域边界仅取核心带包络，不加入容差；中心取边界中点。

随后将 confirm_layers 中非核心层的带，附加到与其重叠的扩展区间 [zone.lo*(1-tol_pct), zone.hi*(1+tol_pct)]。确认带可同时确认多个区域，但不能连接、创建或扩大区域；无关层忽略。VP（筹码集中度）与 liquidation 均仅确认。layers 和去重 labels 排序，core_hits 为不同核心层数，confirm_hits 为不同附加确认层数。score 是不同层配置权重之和，不乘 LevelBand.weight，缺失权重为 0。

支撑按 center <= price 选择最近中心，阻力按 center > price 选择最近中心；均要求 core_hits >= min_core_hits，没有结果返回 None。方向/触及容差由未来策略层处理。

## 使用的 config 键
`confluence.zone_tolerance_pct` → tol_pct，max_zone_width_pct，core_layers，confirm_only_layers → confirm_layers，weights；查询传 min_core_hits。构建函数不读取配置文件。

## 依赖的其他模块
仅 core 公共导出的 Zone。

## MTF 打分兼容接口

`build_zones(..., tf_weights=None)` 保持原默认行为。传入周期权重时，每个不同层
得分为 `weights[layer] * max(tf_weights[band.tf])`，仅考虑该区域成员；未配置周期权重
默认为 1，清算层乘数固定为 1。`core_hits` 仍按不同层计数，同层在多个周期出现
只算一次，不按层×周期累加。确认层可附着并贡献分数，但不能创建或拓宽核心区域。
MTF 策略预计算无权重几何，在生成信号时按同样规则应用层权重及周期权重，便于实验复用。

### 时点质量分
公开 API：`zone_quality(zone, history, t_pos, cfg_lq)` 返回 `score`（0–100）和 `components`；history 为包含 OHLCV、atr 的 DataFrame 或 `ZoneHistoryTracker`。增量调用 `tracker.update(bar, atr)`，再调用 `tracker.quality(zone, t_pos=None, side=None)`。仅追加已收盘 K 线；查询扫描固定回看长度，不重建指标。

`Q = clip(100 × Σ w_i c_i, 0, 100)`，不重新归一化配置权重。六个分量均为 0–1：
- tf：来源周期权重最大值（标签前缀；缺失周期为 0）。
- prior_reactions：`min(成功反应次数/3, 1)`。
- reaction_strength：`min(成功反应的平均最大有利幅度/3 ATR, 1)`。
- volume：已成熟触及中，触及成交量 ≥ volume_spike_mult × 前 96 根成交量中位数的比例（不含触及本根）。
- recency：`0.5 ** ((t - 最近成功反应确认位置)/recency_half_life_bars)`；无成功反应为 0。
- layers：`min(不同层数/5, 1)`，包括 floor/liquidation。

每次触及冻结该根 ATR，从下一根起判定：先有 close 穿越外沿 break_atr×ATR 则失败；先有 high/low 相对触及 close 的有利运动 reaction_atr×ATR 则成功。同根两者同时发生按失败。成功后的最大幅度继续统计到穿越或 reaction_max_bars。保守排除整个 reaction_max_bars 尚未走完的触及，即使已提前反应，保证前缀一致性。回看按触及位置计算；连续相交只计一个 episode。
