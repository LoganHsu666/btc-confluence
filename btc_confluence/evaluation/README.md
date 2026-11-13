# 防过拟合评估

用途：固定参数分段评估、网格选择、因果检查和 Monte Carlo；不会自动在 OOS 上调参。

公共接口：

- `split_is_oos(start, end, is_fraction) -> dict`：is/oos 两组 ISO 起止时间，共享切点，右端不包含。
- `run_grid(strategy_factory, bars, aux, base_cfg, grid, window, risk_cfg, features_cache=None) -> DataFrame`：grid 是点分隔配置覆盖列表；window 为 (start,end) 或 start/end 字典。结果包含指标、overrides、config、n_combos，可 `.to_dict('records')` 严格 JSON 序列化。缓存可为 dict 或 get/put 对象；键为 strategy.features_key(cfg)，必须由调用方按 bars/aux 隔离。
- `select_best(results, metric='total_r', min_trades=0) -> dict | None`：稳定选取符合交易数的最优一条；仅选择，不自动执行 OOS。
- `per_year(strategy, bars, aux, cfg) -> list[dict]`：同一信号历史及固定参数，逐 UTC 年独立资金窗口回测。
- `lookahead_check(strategy, bars, aux, cut_points) -> list[dict]`：cut_points 为前缀长度，比较严格早于前缀最后 bar 的信号；空列表表示无不一致。
- `monte_carlo(trades, initial_capital, n=1000, seed=None) -> dict`：对 pnl_pct 顺序打乱和有放回抽样，按复利得到 final_returns/max_drawdowns、5/50/95 分位数、prob_loss。空交易给零；seed 固定可复现。

配置键：传入 strategy_factory 的 base_cfg/grid；risk_cfg；per_year 使用 cfg.risk。不读取路径。除显式返回的 DataFrame 外均可 JSON 序列化。特征缓存命中时策略需支持 features 参数；普通 Strategy 不要求实现预计算。

依赖：backtest 公共接口、numpy/pandas；策略通过对象/工厂注入，不导入 strategies。

### 形态事件研究

`pattern_event_study(bars, features_or_events, cfg) -> dict` 接受 MTF Features 或
`MTFConfluenceStrategy.pattern_events` 返回的 DataFrame；返回值支持严格 JSON。
按 spring/retest/kdj_cross_in_zone 分别输出 all 和 direction_ok_not_blocked 子集。
下一柱开盘入场，1R 使用事件柱 ATR × r_mult；入场柱开始最多观察 max_bars。
同柱触及两侧视作失败；完整窗口未触及 +1R 也算失败。尾部窗口不足且未触发的
样本排除概率分母并计入 censored；各收益周期分别报告可用 n，按下一开盘到第 h
根入场柱收盘计算方向调整后的毛收益百分比。

随机基线从全输入期间 ATR 有效且存在下一开盘的柱有放回抽样；区域基线从同期间
支撑触碰柱抽样。数量由 random_baseline_samples 控制，seed 固定可复现，两组
均按多头收益统计。返回 Wilson 95% 概率区间、与两组基线比较的二项比例 z-score
及概率差 95% 区间；样本重叠/重复使显著性仅适合探索性分析。
传事件表但缺少区域元数据时区域基线为空并显式标记，不伪造触碰位置。
