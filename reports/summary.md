# 回测汇总（2026-11-13T16:01 UTC）

窗口：2025-11-13 → 2026-11-13（样本内至 2026-07-13），共测试 36 组参数，只用样本内选择。

样本内选出：`{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h", "risk.take_profit": "r_multiple", "risk.tp_r": 2.0, "risk.sizing": "risk_pct"}`

## 最终配置
| 配置 | 交易数 | 胜率 | 盈亏比 | 净R合计 | 总收益 | 最大回撤 | 盈利月占比 |
|---|---|---|---|---|---|---|---|
| 样本内 IS | 25 | 40.0% | 0.73 | -14.1 | -5.3% | 5.6% | 33.3% |
| 样本外 OOS | 19 | 57.9% | 0.87 | -3.7 | 0.9% | 2.5% | 60.0% |

## 全部变体（IS / OOS）
| 阶段 | 覆盖参数 | IS 交易 | IS 净R | IS 收益 | OOS 交易 | OOS 净R | OOS 收益 |
|---|---|---|---|---|---|---|---|
| 1_pivot_liq | `{"confluence.pivot_config": "A", "liquidation.enabled": false}` | 112 | -113.5 | -33.6% | 68 | -44.9 | -15.1% |
| 1_pivot_liq | `{"confluence.pivot_config": "A", "liquidation.enabled": true}` | 112 | -113.5 | -33.6% | 68 | -44.9 | -15.1% |
| 1_pivot_liq | `{"confluence.pivot_config": "B", "liquidation.enabled": false}` | 107 | -92.0 | -27.1% | 76 | -59.6 | -15.4% |
| 1_pivot_liq | `{"confluence.pivot_config": "B", "liquidation.enabled": true}` | 107 | -92.0 | -27.1% | 76 | -59.6 | -15.4% |
| 1_pivot_liq | `{"confluence.pivot_config": "A+B", "liquidation.enabled": false}` | 130 | -123.9 | -39.8% | 88 | -55.6 | -14.8% |
| 1_pivot_liq | `{"confluence.pivot_config": "A+B", "liquidation.enabled": true}` | 130 | -123.9 | -39.8% | 88 | -55.6 | -14.8% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 2}` | 73 | -41.1 | -14.2% | 50 | -26.8 | -9.6% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3}` | 46 | -25.0 | -9.7% | 32 | -16.1 | -5.3% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 2}` | 106 | -90.6 | -26.5% | 74 | -58.1 | -14.7% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 3}` | 59 | -41.4 | -14.5% | 46 | -39.6 | -10.1% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 2}` | 164 | -178.0 | -39.1% | 103 | -103.0 | -20.4% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 3}` | 96 | -85.2 | -21.5% | 65 | -74.2 | -14.6% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 2}` | 73 | -40.8 | -14.4% | 51 | -28.2 | -10.4% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3}` | 46 | -24.6 | -9.9% | 32 | -16.1 | -5.3% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 2}` | 107 | -92.0 | -27.1% | 76 | -59.6 | -15.4% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 3}` | 59 | -41.1 | -14.7% | 47 | -39.6 | -10.1% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 2}` | 168 | -185.4 | -40.3% | 109 | -112.3 | -21.9% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 3}` | 99 | -90.9 | -22.5% | 69 | -82.8 | -15.7% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 2}` | 74 | -40.6 | -14.3% | 52 | -29.3 | -11.1% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3}` | 46 | -24.6 | -9.9% | 33 | -17.2 | -6.1% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 2}` | 111 | -95.2 | -27.4% | 78 | -62.9 | -16.5% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 3}` | 62 | -44.4 | -15.0% | 49 | -43.0 | -11.2% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 2}` | 178 | -196.8 | -41.0% | 115 | -123.1 | -24.0% |
| 2_signal_grid | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 3}` | 108 | -102.4 | -23.5% | 75 | -91.4 | -17.2% |
| 3_direction_rule | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_ema576"}` | 46 | -24.6 | -9.9% | 32 | -16.1 | -5.3% |
| 3_direction_rule | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos"}` | 28 | -16.1 | -6.2% | 23 | -9.6 | -1.7% |
| 3_direction_rule | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only"}` | 25 | -14.1 | -5.3% | 19 | -3.7 | 0.9% |
| 3_long_tf | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h"}` | 25 | -14.1 | -5.3% | 19 | -3.7 | 0.9% |
| 3_long_tf | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "4h"}` | 14 | -9.6 | -3.1% | 17 | -6.0 | -0.3% |
| 3_long_tf | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "both"}` | 14 | -9.6 | -3.1% | 17 | -5.9 | -0.1% |
| 3_take_profit | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h", "risk.take_profit": "r_multiple", "risk.tp_r": 2.0}` | 25 | -14.1 | -5.3% | 19 | -3.7 | 0.9% |
| 3_take_profit | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h", "risk.take_profit": "r_multiple", "risk.tp_r": 1.5}` | 25 | -14.2 | -5.7% | 19 | -6.8 | -1.0% |
| 3_take_profit | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h", "risk.take_profit": "next_zone"}` | 25 | -14.1 | -5.3% | 19 | -3.7 | 0.9% |
| 4_sizing | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h", "risk.take_profit": "r_multiple", "risk.tp_r": 2.0, "risk.sizing": "risk_pct"}` | 25 | -14.1 | -5.3% | 19 | -3.7 | 0.9% |
| 4_sizing | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h", "risk.take_profit": "r_multiple", "risk.tp_r": 2.0, "risk.sizing": "full"}` | 25 | -14.1 | -5.3% | 19 | -3.7 | 0.9% |
| final | `{"confluence.pivot_config": "B", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only", "timeframes.long_tf": "1h", "risk.take_profit": "r_multiple", "risk.tp_r": 2.0, "risk.sizing": "risk_pct"}` | 25 | -14.1 | -5.3% | 19 | -3.7 | 0.9% |

## 逐年稳健性（固定参数，不调参）
| 年份 | 交易 | 胜率 | 总收益 | 最大回撤 | 同期 BTC 涨跌 | OI 可用 |
|---|---|---|---|---|---|---|
| 2017 | 2 | 0.0% | -2.0% | 2.4% | 221.9% | 否 |
| 2018 | 4 | 0.0% | -2.8% | 2.8% | -72.8% | 否 |
| 2019 | 10 | 20.0% | -5.3% | 6.0% | 94.7% | 否 |
| 2020 | 15 | 33.3% | -5.0% | 5.0% | 302.8% | 是 |
| 2021 | 3 | 0.0% | -2.8% | 3.0% | 59.5% | 是 |
| 2022 | 12 | 33.3% | -1.5% | 2.6% | -64.3% | 是 |
| 2023 | 30 | 36.7% | -8.2% | 8.3% | 155.7% | 是 |
| 2024 | 28 | 28.6% | -10.3% | 10.9% | 120.7% | 是 |
| 2025 | 42 | 33.3% | -12.1% | 12.7% | -6.4% | 是 |
| 2026 | 41 | 48.8% | -3.2% | 7.9% | -18.5% | 是 |

未来函数检查不一致数：0；重复信号：{'duplicate_signal_times': 0, 'max_signals_per_bar': 1}