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
