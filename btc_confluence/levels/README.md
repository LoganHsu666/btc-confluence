# levels：逐时点定位层

## 用途
生成 `list[LevelBand]`，只使用截至决策线收盘已知的信息。返回对象支持 `.to_dict()`。价格正数、OHLCV 有限、成交量非负；输入时间有序。价位带计算不计算指标；可视对比导出辅助函数会延迟导入 indicators。

## 公共接口
从 `btc_confluence.levels` 导入：

- `swing_pivot_bands(events, t_pos, cfg) -> list[LevelBand]`：仅取 confirm_pos <= t_pos 的最后 keep_last_m 个事件，按排序价格的相邻比例间距单链聚类；price 是时间权重均价，边界为簇内最小/最大价格，weight 为确认以来指数衰减权重之和，标签 A:swing_high / A:swing_low / A:mixed。
- `SwingPivotBands(events, cfg)`：预排序和缓存事件；`bands(t_pos)`、`iter_bands(positions)`；位置必须不递减。每次仅摄入新确认事件，计算成本与 keep_last_m 有关，与总历史长度无关。
- `floor_pivots(bars) -> DataFrame[P,R1,S1,R2,S2,R3,S3]`：返回原索引。UTC 自然日 H/L/C 在下一自然日开盘才可用，不跨缺失日填充。第一天无值。完整日指日历已经结束，交易所缺线不补造；输入若从日中开始，首日使用已有观测。
- `floor_pivot_bands(row) -> list[LevelBand]`：有限的 P/S1/S2/S3/R1/R2/R3 转零宽带，标签 B:*。
- `vegas_bands(row, zone_bands=('ema_fast', 'ema_slow')) -> list[LevelBand]`：仅将指定 EMA 线转为零宽点带，标签 vegas:线名，均属同一 vegas 层。支持 ema_fast、ema_slow、ema_filter；跳过缺失值。不输出通道区间带，避免趋势中的宽通道扩大位置区域。通道上下沿仍可用于长周期状态判断。
- `fib_bands(events, t_pos, levels) -> list[LevelBand]`；`FibonacciBands(events, levels).bands(t_pos)` 为顺序版本。使用截至 t 最新一对相邻异类事件（不是任意一对极值），高低同一 pivot_time 时以事件顺序处理。上行从高点向下回撤，下行从低点向上回撤。标签 fib:比例。
- `volume_profile_bands(bars, t_pos, lookback=200, bin_pct=0.001, top_pct=0.30) -> list[LevelBand]`：包含 t，只有当前回看窗口。
- `RollingVolumeProfile(lookback=200, bin_pct=0.001, top_pct=0.30)`：`update(bar) -> self`，bar 为带 low/high/volume 的映射或 Series；`bands() -> list[LevelBand]`。固定全局 log1p(bin_pct) 网格，价格在每根 low/high 上按单位价格均匀分配成交量，边缘箱按实际覆盖长度分配。零振幅成交量全部落入一个箱。队列增删窗口贡献，避免每根重算历史。POC 最大量箱（平量取低价箱），密集箱按成交量降序选至累计占比达到 top_pct，再合并连续箱；POC 也可能属于密集带。标签 vp:poc / vp:dense，默认 weight=1。
- `LiquidationEstimator(cfg, oi=None, bar_ms=300_000)`：`step(bar, timestamp=None, oi_value=None) -> list[LevelBand]`；`bands(price) -> list[LevelBand]` 查询当前显著箱。timestamp 是本线开盘，省略则用 Series.name，必须严格递增。oi 为 UTC 索引、sum_open_interest 列（BTC）的 DataFrame。bar 至少含 high/low/close。oi_value 是调用方**已完成可用性过滤**的快照覆盖值，不代表原始未来快照。

VP（筹码集中度）仅供确认，不能定义关键价位；confluence 仅将其附加到容差扩展后与带重叠的核心区域，不改变区域边界、不桥接区域。核心区域受 confluence.max_zone_width_pct 限制。清算仅用于策略的附近加分和 TP 目标，不参与区域构建。

## 清算估算的约定与限制
这是持仓分布的免费近似，并非真实交易所清算账本或 Coinglass 数据。未知多空占比由 long_share 假定，各杠杆权重归一化。首个 OI 只建立基线，没有新增差量，因此没有带；没有 OI 数据则没有带。快照在本线收盘 >= 快照时间 + availability_lag_bars*bar_ms 时可用；每根只用最后一条可用快照，与旧基线求净差，适配更粗周期。快照间没有新数据时保留并衰减已有估算，不凭空推断缺失 OI。

处理顺序：衰减旧头寸，按本线 high/low 移除命中真实估算清算价的旧头寸，再以本线收盘价格处理 OI 变化。新头寸在本线收盘才创建，不能被同线更早的高低点清算。减仓按当前衰减后的总量等比缩减。全局乘数惰性衰减/减仓，两个价格堆跟踪精确移除价，按 log 箱聚合强度，避免逐根扫描历史头寸。显著分位数在所有正强度的（方向、价格箱）上计算；输出 weight 为衰减后 BTC 强度，side 为 long_liq/short_liq。仅输出整箱在现价下方/上方的带，标签 liq:long_liq / liq:short_liq；混合杠杆箱不伪造单一杠杆标签。

单根成本：更新与新增/触发头寸数量有关，输出与当前有效箱数有关；堆内存与未清算头寸批次数量有关。长期压力下仍需监测内存，未做真实市场全历史性能保证。

## 使用的 config 键
- 摆动 cfg 传 `indicators.swing_pivot`：keep_last_m、cluster_pct、time_decay_half_life_bars；n 由调用方生成事件时使用。
- Fibonacci 传 `indicators.fibonacci.levels`。
- Vegas 传 indicators 输出行与 confluence.vegas_zone_bands；周期由调用方配置。
- 成交量传 `indicators.volume_profile.lookback_bars` → lookback，bin_pct，value_area_top_pct → top_pct。
- floor_pivot.levels 由调用方筛选输出行/带（本函数默认返回全部七条）。
- 清算 cfg 传 `liquidation`：availability_lag_bars、long_share、leverage_tiers、leverage_weights、maintenance_margin、half_life_bars、bin_pct、cluster_quantile；bar_ms 传当前研究周期毫秒。enabled、proximity_pct、use_as_tp_target 是策略层职责。

便捷函数适合单点查询；长历史必须复用 SwingPivotBands、FibonacciBands、RollingVolumeProfile 和 LiquidationEstimator，避免反复预处理全历史。事件表应来自固定 n 的摆动点，按确认位置与枢轴位置排序，所有位置对应同一 bars。

## 依赖的其他模块
仅 `core` 公共导出的 LevelBand；第三方 numpy/pandas。

## MTF 价位

`LevelBand.tf` 默认为空字符串，兼容既有调用。MTF 策略把每条价位标记为来源周期，
同时将标签加前缀，例如 `4h:A:swing_low`、`1d:fib:0.618`、`1h:vegas:ema_slow`、
`1d:B:S1`。清算估计仍在入场周期步进，标记入场周期。
各周期分别计算摆动确认、相邻异类摆动对 Fibonacci、Vegas 和滚动 VP。
摆动点在其 confirm_pos 所在 HTF 柱收盘时可用；keep_last_m、聚类及半衰期均在
各自来源周期执行。每个来源周期每次收线只重建一次 bands，避免逐入场柱重复计算。
Floor pivots 使用前一 UTC 自然日的已收线 H/L/C，不使用当日形成中的日线。

### 价位准确性与历史区域
质量统计使用当前 `[lo, hi]` 与历史 K 线区间相交，而非历史 zone ID。连续触及只记一次；区间重算后仍按当前价格区域重新匹配。来源周期通过 band 标签的周期前缀保留，floor 属于独立层，清算层仅作确认，不改变区域边界。

### 客观趋势线

`TrendlineTracker(events, bars_tf, atr_tf, cfg_tl).bands(t_pos)` 返回 `LevelBand`，
只接受不递减查询。输入事件位置与本周期 bars 一致；ATR 由调用方计算。
每方向使用相邻已确认同类摆动点：低点抬高形成 up，高点降低形成 down。
第二点确认后才发布；锚点间距不超过 max_anchor_gap_bars，绝对斜率除以第二锚点
ATR 后须位于 slope_min_atr_per_bar 至 slope_max_atr_per_bar（含边界），水平线不算。
min_anchors 当前仅支持 2。确认延迟期间也检查后续柱，已破坏的线不会在确认时复活。

后续 low/high 距离线不超过 touch_tol_atr × 当柱 ATR 即增加触及数；
close 穿越超过 invalidate_close_atr × 当柱 ATR 永久删除该候选。
每方向选取 keep_per_tf 条最新第二锚点的有效线，同锚点优先触及更多者。
未入选的有效候选保留，较新线失效时允许选择较旧有效线。
投影带为 line(t) ± band_half_width_atr × ATR_t，层为 trendline。
MTF 显式传入 cfg_tl.tf，输出 `4h:TL:up` 等标签和 tf；独立调用也可传 tf，
或由 bars_tf.attrs.timeframe / 固定频率 DatetimeIndex 推断；无周期元数据时 tf 为空。

## 盘整区间与极性翻转

`RangeTracker(bars_tf, atr_tf, cfg_ranges, tf).bands(t_pos)` 接受不递减的
来源周期位置，只摄入截至 t_pos 已收线数据。最近 min_bars 窗口满足
`max(high)-min(low) < max_width_atr*ATR_t` 即形成区间；更长同终点窗口
不会更窄，因此无需逐长度扫描。每次采用最新合格窗口，不合格时保留最近区间。
先对上一已知边界检查突破，再更新窗口；仅当 close 越过边界且距离
≥ breakout_close_atr×当前 ATR 才翻转，影线不触发。
突破后至少等待 min_bars 根新柱再识别新区间；旧翻转边界独立保留。
年龄从该窗口识别时开始，超过 max_age_bars 后过期，突破不刷新年龄。

输出零宽 LevelBand，layer=range、tf 为输入周期，标签如
`4h:RANGE:top` / `4h:RANGE:bottom`；翻转追加 `:flipped`。
side 为 support/resistance，top 翻转成 support，bottom 翻转成 resistance。
区间识别和边界维护均只依赖前缀数据，跳跃查询会顺序处理遗漏柱。

## 波段可视对比导出

关键支撑阻力取 1d/4h 波段起止点；15m/1h 在这些大周期位附近入场，止损在位外，止盈参考下一大周期位。
SwingPivotBands、FibonacciBands、TrendlineTracker、质量分与价位验证均通过同一确认事件接口支持四种方法。

`segment_overlay(bars_1d_or_4h, cfg, methods=('zigzag','chan_bi','dow','fractal')) -> dict`
从 `btc_confluence.levels` 导入。每个方法对应 `[{time, price, kind, confirm_time}]`，时间为 ISO 字符串。
输入必须是已收线的单一来源周期；从时间间隔推断 1d/4h，也可用 `bars.attrs['tf']` 或 `['timeframe']` 指定
（空表或单柱必须指定）。不重采样、不改写 cfg、不输出未确认尾端。
`confirm_time` 沿用原柱开盘标签，图表须在该柱收盘之后展示为已确认点，不能在 pivot time 提前使用。
此导出辅助函数会延迟导入 indicators；价位带计算自身仍只消费事件。

## Task19：关键位 v2（可选）

`key_levels_v2.key_level_snapshots(bars, entry_tf, min_tests=2)` 返回每根已收盘
4h 的 `(available_time, tuple[KeyZone])` 快照，历史快照不会被改写。
仅1d/4h ATR14、3×ATR zigzag已确认端点；按当前4h ATR的0.5倍容差并入最近区间，
区间边界取端点最小/最大，不做链式合并。无过期或64数量截断。
新建区间不回数历史测试；4h high/low进入区间后，后续close向原角色方向离开
至少进入时1×ATR才算一次守住，连续停留不重复计数，穿越取消未完成测试。
收盘低于下沿变阻力，高于上沿变支撑，已确认次数保留；合并取消未完成测试。
`min_tests`只支持2或3。端点在确认柱收盘才发布，该柱不回算触碰。

FBR配置增加 `level_generator: v2`、`min_tests: 2` 即启用，省略则完全沿用旧实现。
入场仍收盘破位、12根内收回、下一开盘成交；目标用区间中心，至少两个前方目标，
75% TP1与余仓保本/第二目标沿用Task16。研究固定日线Dow开/关作对照，不选择开关。
运行 `.venv/bin/python scripts/run_fbr_v2_study.py`，只在IS选择2/3次，输出
`reports/fbr_v2/results.json`、中文summary及Task19日志；按周期独立保存多/空选中交易。
