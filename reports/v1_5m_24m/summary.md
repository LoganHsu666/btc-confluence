# 回测汇总（2026-11-13T16:14 UTC）

窗口：2024-11-13 → 2026-11-13（样本内至 2026-03-13），共测试 36 组参数，只用样本内选择。

样本内选出：`{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both", "risk.take_profit": "r_multiple", "risk.tp_r": 1.5, "risk.sizing": "risk_pct"}`

## 最终配置
| 配置 | 交易数 | 胜率 | 盈亏比 | 净R合计 | 总收益 | 最大回撤 | 盈利月占比 |
|---|---|---|---|---|---|---|---|
| 样本内 IS | 33 | 54.5% | 0.48 | -10.5 | -4.4% | 5.6% | 23.5% |
| 样本外 OOS | 17 | 52.9% | 0.37 | -6.8 | -2.9% | 4.6% | 22.2% |

## 全部变体（IS / OOS）
| 阶段 | 覆盖参数 | IS 交易 | IS 净R | IS 收益 | OOS 交易 | OOS 净R | OOS 收益 |
|---|---|---|---|---|---|---|---|
| 1_pivot_liq | `{"confluence.pivot_config": "A", "liquidation.enabled": false}` | 243 | -191.8 | -44.6% | 133 | -112.4 | -33.7% |
| 1_pivot_liq | `{"confluence.pivot_config": "A", "liquidation.enabled": true}` | 243 | -191.8 | -44.6% | 133 | -112.4 | -33.7% |
| 1_pivot_liq | `{"confluence.pivot_config": "B", "liquidation.enabled": false}` | 256 | -251.3 | -55.1% | 138 | -107.5 | -29.3% |
| 1_pivot_liq | `{"confluence.pivot_config": "B", "liquidation.enabled": true}` | 256 | -251.3 | -55.1% | 138 | -107.5 | -29.3% |
| 1_pivot_liq | `{"confluence.pivot_config": "A+B", "liquidation.enabled": false}` | 284 | -229.1 | -53.5% | 163 | -119.4 | -36.0% |
| 1_pivot_liq | `{"confluence.pivot_config": "A+B", "liquidation.enabled": true}` | 284 | -229.1 | -53.5% | 163 | -119.4 | -36.0% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 2}` | 153 | -81.0 | -23.7% | 87 | -62.3 | -22.4% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3}` | 61 | -28.6 | -9.7% | 38 | -8.9 | -4.0% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 2}` | 233 | -177.5 | -42.3% | 128 | -107.7 | -32.4% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 3}` | 94 | -65.7 | -20.5% | 55 | -21.9 | -6.3% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 2}` | 392 | -426.7 | -66.5% | 190 | -212.2 | -44.4% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 3}` | 172 | -165.3 | -36.6% | 90 | -71.6 | -15.8% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 2}` | 158 | -86.4 | -25.5% | 89 | -62.8 | -22.9% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3}` | 64 | -30.9 | -10.6% | 38 | -8.9 | -4.0% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 2}` | 243 | -191.8 | -44.6% | 133 | -112.4 | -33.7% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 3}` | 99 | -70.4 | -21.4% | 56 | -22.1 | -6.4% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 2}` | 409 | -451.9 | -68.4% | 203 | -231.4 | -47.3% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 48, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 3}` | 183 | -179.9 | -38.5% | 96 | -76.8 | -16.9% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 2}` | 168 | -94.5 | -27.1% | 92 | -65.4 | -23.8% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3}` | 70 | -39.3 | -12.8% | 40 | -10.1 | -4.4% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 2}` | 258 | -205.3 | -46.6% | 143 | -124.8 | -35.9% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 6, "confluence.min_core_hits": 3}` | 106 | -77.5 | -23.2% | 64 | -30.2 | -8.7% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 2}` | 441 | -501.2 | -71.7% | 216 | -249.0 | -49.4% |
| 2_signal_grid | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 96, "signals.kdj_window_bars": 12, "confluence.min_core_hits": 3}` | 201 | -208.1 | -42.8% | 106 | -85.1 | -19.1% |
| 3_direction_rule | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_ema576"}` | 61 | -28.6 | -9.7% | 38 | -8.9 | -4.0% |
| 3_direction_rule | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos"}` | 42 | -20.1 | -6.8% | 19 | -0.2 | 0.0% |
| 3_direction_rule | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_only"}` | 13 | -5.1 | -0.9% | 8 | -2.1 | -0.4% |
| 3_long_tf | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "1h"}` | 42 | -20.1 | -6.8% | 19 | -0.2 | 0.0% |
| 3_long_tf | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "4h"}` | 39 | -19.4 | -7.2% | 19 | -0.9 | 0.4% |
| 3_long_tf | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both"}` | 33 | -12.4 | -4.7% | 15 | -1.6 | -0.4% |
| 3_take_profit | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both", "risk.take_profit": "r_multiple", "risk.tp_r": 2.0}` | 33 | -12.4 | -4.7% | 15 | -1.6 | -0.4% |
| 3_take_profit | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both", "risk.take_profit": "r_multiple", "risk.tp_r": 1.5}` | 33 | -10.5 | -4.4% | 17 | -6.8 | -2.9% |
| 3_take_profit | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both", "risk.take_profit": "next_zone"}` | 33 | -12.4 | -4.7% | 15 | -1.6 | -0.4% |
| 4_sizing | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both", "risk.take_profit": "r_multiple", "risk.tp_r": 1.5, "risk.sizing": "risk_pct"}` | 33 | -10.5 | -4.4% | 17 | -6.8 | -2.9% |
| 4_sizing | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both", "risk.take_profit": "r_multiple", "risk.tp_r": 1.5, "risk.sizing": "full"}` | 33 | -10.5 | -4.4% | 17 | -6.8 | -2.9% |
| final | `{"confluence.pivot_config": "A", "liquidation.enabled": false, "indicators.divergence.validity_bars": 24, "signals.kdj_window_bars": 0, "confluence.min_core_hits": 3, "signals.direction_rule": "div_or_dif_pos", "timeframes.long_tf": "both", "risk.take_profit": "r_multiple", "risk.tp_r": 1.5, "risk.sizing": "risk_pct"}` | 33 | -10.5 | -4.4% | 17 | -6.8 | -2.9% |

## 逐年稳健性（固定参数，不调参）
| 年份 | 交易 | 胜率 | 总收益 | 最大回撤 | 同期 BTC 涨跌 | OI 可用 |
|---|---|---|---|---|---|---|
| 2017 | 10 | 40.0% | -2.3% | 3.2% | 221.9% | 否 |
| 2018 | 1 | 100.0% | 1.3% | 0.9% | -72.8% | 否 |
| 2019 | 6 | 33.3% | -2.3% | 2.9% | 94.7% | 否 |
| 2020 | 6 | 50.0% | -1.7% | 2.2% | 302.8% | 是 |
| 2021 | 7 | 28.6% | -2.6% | 3.6% | 59.5% | 是 |
| 2022 | 1 | 100.0% | 0.4% | 0.2% | -64.3% | 是 |
| 2023 | 26 | 34.6% | -6.6% | 6.6% | 155.7% | 是 |
| 2024 | 22 | 45.5% | -4.6% | 5.5% | 120.7% | 是 |
| 2025 | 27 | 55.6% | -3.3% | 4.0% | -6.4% | 是 |
| 2026 | 19 | 47.4% | -4.6% | 6.4% | -18.5% | 是 |

未来函数检查不一致数：0；重复信号：{'duplicate_signal_times': 0, 'max_signals_per_bar': 1}