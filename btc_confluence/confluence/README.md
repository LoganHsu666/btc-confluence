# confluence：共振聚类

## 用途
将价位带合并成区间，只按不同层计数与计分，确认层不能独立形成区域。输入 LevelBand 列表，输出 Zone 列表，可通过 `.to_dict()` 输出 JSON。

## 公共接口
从 `btc_confluence.confluence` 导入：

- `build_zones(bands, tol_pct=0.003, *, core_layers, confirm_layers, weights) -> list[Zone]`
- `nearest_support(zones, price, min_core_hits) -> Zone | None`
- `next_resistance(zones, price, min_core_hits) -> Zone | None`

按 lo 排序，下一带 lo <= 当前簇最大 hi*(1+tol_pct) 则加入，单链传递。这个约定将 0.3% 理解为两原始区间之间允许的总间隙，而非两边各扩展 0.3%（避免实际容差翻倍）。区域边界取原始带并集的包络，不加入容差；中心取边界中点。layers 和去重 labels 排序，core_hits 为不同核心层数，confirm_hits 排除已计入核心的层。分数是不同层配置权重之和，不乘 LevelBand.weight，缺失权重为 0。确认带可连接多个核心带，但纯确认簇丢弃。

支撑按 center <= price 选择最近中心，阻力按 center > price 选择最近中心；均要求 core_hits >= min_core_hits，没有结果返回 None。方向/触及容差由未来策略层处理。

## 使用的 config 键
`confluence.zone_tolerance_pct` → tol_pct，core_layers，confirm_only_layers → confirm_layers，weights；查询传 min_core_hits。构建函数不读取配置文件。

## 依赖的其他模块
仅 core 公共导出的 Zone。
