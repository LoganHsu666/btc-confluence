# 回测引擎

用途：与策略无关的单持仓离线模拟，任意基础周期。

公共接口：`run_backtest(bars, signals, risk_cfg, start=None, end=None) -> BacktestResult`；结果包含 trades DataFrame、equity Series、meta 字典，`.to_dict()` 可严格 JSON 序列化。`compute_metrics(trades, equity, initial_capital) -> dict`。

输入 bars 为递增唯一 UTC OHLCV；signals 为 core 的 side/ref_price/stop/take_profit/confidence/layers/detail 契约。start 包含、end 不包含，信号及成交均须在窗口内。下一实际 bar 开盘成交；跳空已穿越止损/止盈则跳过。持仓期间忽略信号；同根止损优先，穿止损按不利开盘价成交。最后一根收盘强平。

输出 trades 列：signal_time、entry_time、entry、exit_time、exit、side、qty、stop、take_profit、pnl、pnl_pct、r_multiple、fees、exit_reason、bars_held、confidence、layers、detail。收益已扣双边费用；R 分母为实际成交价与计划止损的距离乘数量。equity 为逐根收盘盯市，未退出前不预扣退出费用。

配置键：risk.initial_capital、sizing、risk_pct、fee_rate、slippage_rate、max_open_positions（仅 1）。固定 next_open、stop_first、无持仓上限/冷却。full 仓位按 equity/(entry*(1+fee)) 精确预留费用；risk_pct 同样受现金上限约束。short 是合成镜像研究收益，不代表现货融券可执行性。

指标：trades、win_rate、payoff_ratio、profit_factor、total_return、max_drawdown、total_r、avg_r、expectancy（平均净货币盈亏）、monthly_returns（month/return 列表）、pct_positive_months（0–1）、monthly_return_std（总体标准差）。无亏损时比值为 null。月收益以初始资金作为首月基数；最大回撤也包含初始资金。

依赖：numpy/pandas，无策略依赖。

颜驰Bit 转写规则组件：`risk.breakeven` 以初始止损距离为 R，收盘浮盈达到 trigger_r 后，从下一根 K 线起将止损移到 entry ± offset_r×R；不在触发当根回溯执行。`risk.partial_tp` 在首目标平掉 tp1_fraction，余仓采用保本止损和 runner_r 目标；首目标当根若也触及保本位，保守按余仓保本退出。同根止损优先，跳空止损按开盘不利成交，每一腿分别计滑点和费用。最终仍输出一条交易，partial_exits 记录首次减仓，净 pnl 和 r_multiple 合并各腿，R 始终使用初始风险。信号可用 partial_tp / breakeven 字典覆盖引擎配置。

信号的 no_reentry_zone_id 在目标成交后锁定；同一 ID 后续信号被忽略（包括 runner 随后保本出场的情况）。这些组件源于博主转写的保本、分批止盈和不追同一区间原则；Vegas、斐波那契、筹码和清算不是他的原方法。默认全部关闭时保留原交易计算。

Task15：`run_backtest(..., intrabar_bars=None, bar_timeframe=None)` 可传入同一权威 1m parquet 的 K 线和交易周期。交易 K 线同时命中止损/止盈时，完整的 1m 序列决定先后；同一分钟双命中或缺分钟时仍按止损优先。研究入口与单次回测均传入此数据。分批止盈当根的余仓仍沿用上述保守处理。

Task16: `run_backtest(..., funding_rates=series)` settles signed perpetual
funding on remaining notional using settlement-bar open as mark proxy. Positive
rates debit longs and credit shorts; negative rates reverse that. Existing
positions settle before exits/new entries at that open. Settlement timestamps
inside bars are rejected: provide a finer timeframe instead. Missing funding is
not extrapolated. Trade `funding` is signed cost, included in PnL and equity.
`runner_target` overrides the legacy R runner after partial TP. Breakeven means
entry price, before costs. Intrabar ambiguity retains conservative stop-first
handling; a new runner target cannot execute on the TP1 bar.
Settlement during a missing bar is deferred to the next available open, using
that open as a price proxy; it is not silently dropped.
