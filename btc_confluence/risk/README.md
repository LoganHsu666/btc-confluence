# 风险统计

用途：分析交易及净值，不生成信号。

公共接口：`risk_report(trades, equity) -> dict`，结果可 JSON 序列化。输入 trades 使用回测公开契约（pnl、entry_time、exit_time、bars_held）；equity 为 UTC 时间索引净值 Series。

输出：max_consecutive_losses/wins、worst_day（UTC 平仓日汇总，date/pnl）、worst_trade（净盈亏）、longest_drawdown_duration（bars/days/start/end）、time_in_market_pct（0–100，持仓进出 bar 均计入）、avg_bars_held、ulcer_index（百分比回撤均方根）。空输入返回零统计或 null。零盈亏打断连胜连败；回撤长度从峰值算至恢复 bar（含恢复），未恢复部分截至最后观测 bar；不推测第一根净值之前的峰值。

配置键：无；依赖 numpy/pandas，无跨包私有导入。
