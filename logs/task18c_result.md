# Task18c：交易查看页面 v1

输出：`reports/fbr/trade_viewer/index.html`，双击离线打开，保留相邻 `data/`。
大小：HTML 208,513 字节；全部文件 167,964,349 字节（167.96 MB）；最大单文件 10,529,111 字节。超过 60MB，按规格拆为 HTML + 本地 data/*.js，无 fetch。

| 入场周期 | IS | OOS | 合计 |
|---|---:|---:|---:|
| 15m | 5596 | 2987 | 8583 |
| 1h | 746 | 336 | 1082 |
| 4h | 415 | 229 | 644 |

合计 10,309 笔，仅 long_only。各周期从 reports/fbr/results.json 的 long_only IS grid 调用原 select 选优，重跑生产信号和回测；生成时断言各配置 IS 笔数与总收益和 study 记录一致。配置：15m_dow0_stop0、1h_dow1_stop0.008、4h_dow1_stop0。IS/OOS 沿用原 study 划分，而非 Task17b 的方向研究专用截断。

定义：日线直接由分钟数据重采样，使用原 dow_trend 并按日线收盘可用时刻对齐到信号收盘，初始化为震荡。次数为同一水平 ID 的多头完成跌破收回次数，含被过滤及持仓时未成交事件。MFE/MAE 与 Task17b 保持 OHLC 极值、实际成交价与初始风险分母定义；这里按需求取进场至退出完整 K 线（含退出 K 线），不声称盘中可实现。

验收：
- `.venv/bin/pytest tests/scripts/test_trade_viewer.py tests/strategies/test_fbr.py tests/experiments/test_fbr_selection.py -q`：10 项通过；仅既有 pandas 弃用提示。
- 自动测试遍历生成文件全部交易，核对跌破、收回、入场、每次部分止盈、最终退出的原始时间和价格，且各标记在交易原周期 K 线内存在。合成测试另外核对日线收盘边界因果性与 MFE/MAE 数值。
- Playwright 使用本机 Chrome 从 file:// 打开页面，验证三入场周期 × IS/OOS、有交易、四图表周期切换、前后按钮和左右键，无 JavaScript 错误。
- 默认首笔 15m 显示原周期 K 线、支撑来源与次数、跌破/收回、实际进场、止损/目标、部分与最终离场原因；中文说明含日线状态与 MFE/MAE。
- 策略只补充 detail 元数据，不改信号准入与回测执行规则。没有加入规格外功能。
