# 共振策略

用途：离线、逐时点的方向→位置→时机策略；默认只做多，不包含下单或 AI 调用。

公共接口：

- `ConfluenceStrategy(cfg, reviewers=None, cache=None)`：复制配置；reviewers 遵守 core.SignalReviewer，cache 提供 get/put。
- `features_key(cfg) -> str`，也可通过策略同名静态方法调用。只标识特征配置；调用方必须按输入 bars、OI、timeframe 隔离缓存，不能跨数据集直接复用。
- `precompute(bars, aux) -> Features`：包含 frame、zones、touches_long、touches_short、liquidation、key；frame 含 EMA、MACD、KDJ、ATR、背离年龄、已确认结构高低点及 ltf_1h/ltf_4h。均只用决策收盘前信息。
- `generate_signals(bars, aux, features=None) -> DataFrame`：UTC 决策开盘时间索引，列 side/ref_price/stop/take_profit/confidence/layers/detail；可 `.reset_index().to_dict('records')`，时间戳需转 ISO。detail 为 JSON。debug 暴露双长周期状态，rejected 记录被审核拒绝的候选及原因。

输入 bars 为 UTC、递增且唯一的 OHLCV；aux 可含 timeframe、oi（sum_open_interest）、chart_image_path。特征只支持不大于 1h 的基础周期；回测引擎无此限制。

配置键：indicators 全部、confluence 全部、liquidation 全部、signals、timeframes.long_tf、risk 的止损及止盈键、data.interval；可选 reviewer.window_bars（审核上下文长度，缺省 100）。validity_bars、KDJ 窗口及阈值、方向、long_tf、TP、权重不重算特征。禁用清算时忽略其余清算配置。

触碰判定使用 `confluence.touch_tolerance_pct`（纳入 `features_key`），仅在缺少该键时回退到聚类容差 `confluence.zone_tolerance_pct`。设触碰容差为 tt，多头要求 `zone.center <= close*(1+tt)`、`low <= zone.hi*(1+tt)` 且 `close >= zone.lo*(1-tt)`；空头镜像要求 `zone.center >= close*(1-tt)`、`high >= zone.lo*(1-tt)` 且 `close <= zone.hi*(1+tt)`。显式设为 0 时不扩展触碰范围：最低价仍高于 zone.hi 的 K 线不算多头触碰，最高价仍低于 zone.lo 的 K 线不算空头触碰。聚类仍使用 zone_tolerance_pct。

审核上下文含 recent_bars（截至当前的窗口 DataFrame）、indicators 字典、可选 chart_image_path。返回 `{'approve': bool, 'reason': str}`；键为含决策时间的候选与审核器名称的 SHA1。审核器名称应含实现版本；同名版本及候选必须代表同一判断规则。拒绝消耗该触碰机会。PassThroughReviewer 仅在测试内定义。

相同标签且连续触碰视作一次 episode；中断后重触允许新信号。清算在几何聚类之后加分，不能创建/扩大 zone；VP（筹码集中度）仅在与容差扩展区域重叠时附加确认，不能定义边界或桥接区域。仅 core_layers 聚类，合并后宽度 hi/lo-1 不超过 confluence.max_zone_width_pct；过宽的原始核心带忽略。Vegas 位置层仅使用 confluence.vegas_zone_bands 指定 EMA 线的零宽带，不使用整个通道区间；双长周期通道状态逻辑保持不变。max_zone_width_pct 与 vegas_zone_bands 均纳入 features_key。摆动价格带几何仅在新确认事件时更新；时间衰减权重不参与按层计分，因此无需逐根重算。双长周期始终预计算；无已收盘长周期数据时为 neutral。

依赖：core、indicators、levels、confluence 公共接口，numpy/pandas。OI 清算是近似模型，详见 levels。

旧版性能实测（本次聚类修复前，2026-11-13，本运行环境，固定 seed=42 的对数随机游走，逐根 OI，默认配置，清算开启）：115,000 根 precompute 29.486 秒，峰值 RSS 676.08 MiB；970,000 根 252.814 秒，峰值 RSS 4657.05 MiB。均保留全量特征，1h/4h 同时计算，无网络。不同价格振幅、VP 分箱数及清算活跃箱数量会影响耗时和内存；这些不是实盘历史数据测量。

复现：`PYTHONPATH=. .venv/bin/python tests/strategies/profile_precompute.py 115000`（或 970000）；不纳入常规 pytest。缓存几何及增量 VP/清算使吞吐约 3,800–3,900 根/秒，无需裁剪远端 zone，因此 next_zone 目标仍完整。

## 多周期 MTF

`MTFConfluenceStrategy(cfg, reviewers=None, cache=None)` 是独立策略，名称为
`mtf_confluence`；原 `ConfluenceStrategy` 保留为 5m 对比版本，行为不变。
输入必须是 `mtf.entry_tf` 的已收线 OHLCV，`aux['timeframe']` 与之相同；
可传 `aux['oi']`。不包含联网或下单逻辑。

```python
from btc_confluence.strategies import MTFConfluenceStrategy
strategy = MTFConfluenceStrategy(cfg, reviewers=reviewers, cache=review_cache)
features = strategy.precompute(bars, {'timeframe': cfg['mtf']['entry_tf'], 'oi': oi})
signals = strategy.generate_signals(bars, {'timeframe': cfg['mtf']['entry_tf'], 'oi': oi}, features)
```

方向使用 `mtf.direction_tf` 的 MACD 背离或 Vegas 通道 / DIF；背离有效期以方向
周期的根数计。仲裁周期中任意一个看空都禁止做多，空头镜像可由 `signals.enable_short`
启用。定位来自各 `level_tfs` 上配置的 swing / Fibonacci / Vegas / VP，以及前一 UTC
日 floor pivots。时机使用入场周期 KDJ，结构止损用入场周期已确认摆动点，ATR 也用入场周期。
每次连续触及同一区域的事件最多产生一个信号，每根柱最多一个信号。

HTF 只经 `resample_closed` 生成，经 `align_htf_to_base` 在其收盘时生效；摆动点需右侧
N 根 HTF 收线。每周期价位缓存只在该周期收线更新，区域几何仅在来源更新时重建。
`features_key(cfg)` 包括影响预计算的参数。方向规则、背离有效期、仲裁周期、KDJ 窗口、
层权重/周期权重及止盈在信号阶段应用，可复用 features；仲裁在信号阶段按所选周期重采样，
因此切换仲裁集合无需重算价位。外部特征缓存还须区分 bars 和 aux，不能仅凭参数 key 缓存。
`debug` 暴露对齐后的方向指标及 `ltf_<tf>` 仲裁状态；审核接口与单周期版本一致。
信号列契约不变，detail JSON 增加命中周期 `tfs`，并包含区域边界、带周期前缀的 labels
和按层分解的 `sub_scores`。VP 只作确认，清算区只加分或提供 TP，不扩展区域。

离线性能测量：`PYTHONPATH=. .venv/bin/python tests/strategies/profile_mtf.py 110000`。

### 可配置形态时机

`timing.mode` 支持 `kdj`（缺省）、`spring`、`retest`、`kdj_or_patterns`、
`kdj_and_pattern`。全部保留方向、关键区域和 VP 确认要求。后两者仅使用 enabled
的形态；AND 要求同方向、区域重叠且间隔不超过配置窗口，在较晚柱收盘发信号。
形态从上一收盘仍处于支撑/阻力正确一侧开始，冻结起始柱区域；同标签同方向的
未完成形态只保留最早一次，首次收回/再突破后即消耗。超过最大穿透直接取消；
回踩和再突破必须是不同柱。空头镜像需要 enable_short。

`stop_for_patterns=pattern_low` 使用起始至形态完成的最低价减 ATR 缓冲，
再与结构止损取更远值；空头使用最高价加缓冲。`zone` 沿用 KDJ 止损。
TP 规则不变，layers/detail 记录 timing 类型。所有 timing 参数均不进入特征键。

`strategy.pattern_events(bars, aux, features=None)` 返回每次 spring/retest/
kdj_cross_in_zone，含 time、side、zone_lo/hi、direction_ok、ltf_blocked、atr；
方向或仲裁失败仍保留事件。time 是完成柱的索引（柱开盘标签，决策在收盘）。
DataFrame attrs 保留全期 ATR 和支撑触碰位置，供事件研究抽样；导出再读入时应保留
这些元数据，或改传 Features。形态检测共享 helper 位于 strategies/patterns.py，
单周期 ConfluenceStrategy 尚保持原有 KDJ 行为。

### ATR 形态与质量过滤
存在 pattern_atr 时优先于 timing.spring/retest 的百分比和期限；保留 enabled、mode、retest_depth 等开关。多头 spring 在 b 收盘满足 `penetration_min_atr ≤ (lo-close_b)/ATR_b ≤ penetration_max_atr`，之后 reclaim_within_bars 内收盘严格高于 lo。retest 在 b 收盘满足同样范围的 `(close_b-hi)/ATR_b`，随后 K 线区间进入 zone（below_zone 模式要求 close<lo），再于 b 后 rebreak_within_bars 内的后续 K 线收盘严格高于 hi。首次穿越还要求上一根收盘在边界另一侧；ATR 冻结在 b，影线不作为初始突破。空头镜像。不存在 pattern_atr 时保持百分比兼容。

MTF 策略逐根更新 ZoneHistoryTracker，信号 detail JSON 增加 quality、quality_components，清算确认层纳入 layers 分量。`level_quality.enabled` 启用时，quality < min_quality_for_signal 拒绝信号；0 不过滤。不增加信号列，也不改变几何预计算缓存键。质量只在候选信号评分，预计算无需逐区重复扫描历史。

### 趋势线核心层与研究缓存

MTF 在 `trendline.enabled` 且周期属于 `trendline.tfs ∩ mtf.level_tfs`、
`mtf.level_layers_per_tf` 含 trendline 时计算趋势线。使用各自 HTF 已确认枢轴与 ATR，
每根已收 HTF 柱重新投影，再重建区域；形成中的 HTF 不可见。
trendline 属于 confluence.core_layers，参与聚类、min_core_hits 和 score；
信号分数使用 confluence.weights.trendline × 该层最高命中周期权重。
`trendline.weight` 不覆盖共振层权重。标签如 `1d:TL:down`；空/多线都是客观价位来源，
方向过滤仍由生产方向层负责。趋势线配置纳入 MTF features_key。

`Features.bands` 为可选附加字段，MTF 保存每个入场柱当时可用的未聚类来源带，
相邻 HTF 更新之间共享同一列表；单周期策略保持默认 None。清算带仍在 liquidation 字段。
消融研究只做一次全部来源预计算，再按 layer 筛选重建区域，不能对已有混合区域
简单删除层名（会留下被删除来源的价格边界）。研究私有分量剔除控制只由 evaluation 使用。

本次趋势线版本实测：110,000 根合成 15m 柱、seed=42、默认配置、逐根 OI，
MTF precompute 19.85 秒，复用特征 generate_signals 2.93 秒。
复现及全部 77 变体研究基准：`PYTHONPATH=. .venv/bin/python tests/strategies/profile_ablation.py`。

## 大波段定位与区间核心层

MTF 的 swing A、Fibonacci 锚点、趋势线统一经 pivot_events 分派；
pivots.method 缺省 zigzag，以来源周期 ATR 自适应阈值确认大波段。
fractal 只作对照，N 使用 pivots.fractal_n，缺失回退 mtf.swing_n。
以上替代“所有周期固定小 N”的定位逻辑；背离与入场结构止损仍使用各自 indicators 参数。
只有确认柱收盘后才向入场周期对齐，形成中 HTF 不可见。

ranges.enabled 时，无需修改 confluence.core_layers 或 level_layers_per_tf，
代码自动加入 range 核心层，并在 ranges.tfs 上计算边界（可独立于 level_tfs）。
range 独立计核心命中；信号层权重缺省 1.0，显式 confluence.weights.range 可覆盖，
乘命中来源周期的最高 level_tf_weights。标签保留来源周期和翻转标记。
含翻转边界的区域质量额外增加 100×ranges.flip_quality_bonus，components.flip
暴露该 0–1 分量；不按 component_weights 再加权，总分封顶 100。

pivots/ranges 配置纳入 MTF 特征键，避免不同定位方法复用错误缓存。
消融研究重建生产区域时也自动加入启用的 range，以保持完整模型一致。

`mtf.direction_rule: dow`：仅当方向周期已确认的道氏趋势等于交易方向时通过
（做多 +1，做空 -1，未定义 0 不通过）。计算不依赖定位层所选 pivots.method，
使用 pivots.dow 的基础 ATR 摆动；通过既有高周期收线对齐后才进入交易周期。
其它方向规则保持原语义。

## 两级结构：大级别定位，小级别择时

大级别 `tiers.big.tfs = mtf.level_tfs`（当前为 1d、4h）负责 WHERE：原有
大周期价位与区域构建保持不变，止损须在区域之外，`risk.take_profit=next_zone`
沿用下一个大级别区域目标及原有回退规则。小级别价位绝不加入区域或 TP 候选。

小级别使用 `mtf.entry_tf` 已收线柱，经同一个 `pivot_events` 波段分派器切分。
方法由 `tiers.small.pivot_method` 指定，zigzag 使用
`tiers.small.zigzag_atr_mult` 的 ATR 阈值。枢轴仅在 confirm_pos 收盘后可见。
`precompute` 一次计算并保存 `small_low/high` 和 `small_shift_low/high`；方法及阈值
进入 `features_key`，enabled、triggers、触碰窗口及 timing.mode 可在信号阶段切换。

`tiers.small.enabled` 打开后，`small_structure` 使用 triggers 中除 kdj 外的触发，
`kdj_or_small` 使用所启用的 KDJ 或小结构触发；既有模式保持原行为。
多头 `small_reclaim` 为收盘跌破最近确认的小摆动低点后收回，`small_break`
为收盘突破最近确认的小摆动高点，`structure_shift` 为确认 LL→HL 后突破最近
小摆动高点；空头镜像。所有小结构触发必须关联大级别区域触碰，并在最近触碰后的
`mtf.kdj_window_bars` 内完成（含触碰柱）；没有大区域触碰不能独立交易。
这实现 `must_be_inside_big_zone=true` 的区内／刚触及后语义，关闭该键也不允许
小级别独立交易。方向层、仲裁和 VP 确认继续生效。

小结构止损使用触碰至触发的形态极值、已确认的小结构极值加 ATR 缓冲，
与大区域止损取更远值；每个连续触碰 episode 最多发一个信号。
`layers` 包含 `timing:small_break` 等标记，detail.timing 保存同名触发类型；
`pattern_events` 也可返回小结构发生记录（保留方向失败的发生记录）。公共方法签名
和信号列不变。

### Fibonacci 出场（blogger_dow_vegas_fib 预设）

`risk.stop_mode` 缺省为 `zone`，保留原有区域、形态及结构止损。
`fib_retracement` 使用大周期定位层同一批 `pivot_events` 的相邻已确认枢轴：
多头取最近完成的低→高波段，空头取高→低波段；在有该方向完整波段的
`mtf.level_tfs` 中选择 `level_tf_weights` 最高的周期（同权按配置顺序）。
各周期波段在 HTF 确认柱收盘后才生效，不使用尚未确认的极值。

多头止损为 `min(low, low+(1-fib_stop_level)*(high-low)) - stop_atr_mult*ATR`，
即回撤位外与波段低点外取更远值；空头镜像取更高价格再加 ATR 缓冲。
该模式有波段时替代区域／形态止损，无波段时回退原有 zone 规则。
`risk.take_profit: fib_extension` 对同一波段计算 `fib_tp_levels` 扩展价格，
多头为 `low+e*(high-low)`，空头为 `high-e*(high-low)`；选择距参考价最近且
至少达到 1R 的目标。无波段或无合格扩展位时使用 `next_zone_fallback_r`。
`detail.stop_method` 和 `detail.tp_method` 记录实际采用的方法及回退。
止损模式、回撤比例、扩展列表和周期权重均为信号参数，可复用已有 features。

定位遵守 `confluence.core_layers` 覆盖；Fibonacci 未列入 core_layers 或
confirm_only_layers 时，其价格带完全排除在区域之外，仅可用于出场。
因此预设的 `[swing_pivot, vegas]` 不会被 Fibonacci 改变区域边界或核心命中数。

`presets.yanchibit_rules` 对应颜驰Bit 音频转写提取的规则，启用 blogger.enabled 后生效：方向周期最近已收盘 MACD 线在零轴上方，且最近有效上升趋势线在回看期内未被收盘跌破（默认 20 根方向周期）。位置遵守 confluence.core_layers，可选 swing_pivot、range、flip；区间和翻转位使用已收盘大周期生成。

blogger 时机接受区间下沿、区间突破回踩、spring、retest 任一触发。区间下沿以 edge_frac 定义，right_side_confirm 打开时需当根 KDJ 金叉、spring 收回或小级别结构转强。突破需大周期收盘越过上沿指定 ATR，再由入场周期回踩旧上沿并收回确认。全部入场为收盘确认后的下一根开盘；left_side_only_preset_levels 不增加任何挂单或左侧入场。

大周期影线上刺已确认前高或既有区间上沿，随后在期限内收盘跌回，会从确认收盘起禁止指定数量入场周期的做多，diagnostics.vetoes 记录受禁 K 线数。资金费率从 data.funding_path 读取，仅在 calc_time 结算时刻及以后可见，缺文件警告并停用过滤；高费率可阻止做多，连续下降增加分数。diagnostics.funding_blocked 记录被费率拦截的候选。信号 detail 包含触发、费率、veto 状态和区间 ID，no_reentry_zone_id 将目标命中后的追单限制交给回测引擎。

Vegas、斐波那契、筹码（VP）和清算不属于颜驰Bit 本人的方法；它们是本项目独立扩展，不能据此归因于博主。

## False breakdown reclaim (Task16)

`FalseBreakdownReclaimStrategy(cfg)` is independent of required confluence. Pass the
full config or its `false_breakdown_reclaim` section; `precompute(bars)` and
`generate_signals(bars, features=...)` consume closed entry-TF OHLCV.
1d/4h ATR zigzag endpoints (plus 1h for 15m entry) become visible only at their
confirmation candle close. Both endpoints can act as support/resistance after
polarity changes. Each endpoint defines a ±0.1% zone. A close must cross below
the entire zone, then a later close must reclaim above the entire zone within
12 entry bars. Shorts mirror every inequality. The first reclaim consumes the
attempt even when a filter rejects it. Levels retain the most recent 64 confirmed
endpoints; quality is a causal 0–100 prominence/TF proxy (3×ATR = 60 points,
plus 20 for daily / 10 for 4h), exposed in signal detail, with optional threshold.
It is not a validated probability or hindsight performance score.

Stops use the breakdown-to-reclaim extreme plus 0.05% buffer. Signals require
two known target levels in the trade direction; 75% exits at the next level,
then the runner stop moves to entry and its target is the following level.
No synthetic R target replaces a missing key level. Signal labels are bar-open
timestamps, decisions occur at close, execution occurs at the next actual bar
open. The minimum-stop guard is checked at decision and again after entry
slippage. Dow is the only optional direction filter; no MACD/KDJ/Vegas/VP or
funding filter is required. Chan remains available explicitly but is excluded
from the default study grid.

Run `.venv/bin/python scripts/run_fbr_study.py` for the 18-config grid, independent
long-only/short-only/both selection, chronological 2/3 IS and 1/3 OOS, and three
expanding-window walk-forward tests (40–60%, 60–80%, 80–100%). Each mode selects
its own IS winner. Settings and full configs are saved with the results.
