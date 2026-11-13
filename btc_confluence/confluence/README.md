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
