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
