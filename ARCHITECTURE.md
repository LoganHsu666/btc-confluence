# 系统架构（ARCHITECTURE）

研究/回测专用系统：币安 BTCUSDT 公开数据 → 指标与价位 → 共振打分 → 策略信号 → 通用回测引擎 → 风险/防过拟合评估 → 实验登记 → 交互报告页。**不含任何下单/交易代码，不使用 API Key。**

## 模块地图（13 个模块）

| # | 模块（包） | 职责 | 作者 | 只依赖 |
|---|---|---|---|---|
| 0 | `core` | config 加载、日志、共享契约（`LevelBand`/`Zone`/`Strategy`/`SignalReviewer`）、多周期工具 `bars` | GrokBot + Codex(interfaces) | — |
| 1 | `data_ingest` | 全历史下载（归档+REST）、WS 增量、增量更新、缺口补齐、更新日志 | GrokBot | core, data_store |
| 2 | `data_store` | 统一清洗/对齐/去重、parquet 存储、1m→15m/1h/4h/1d 重采样与无未来函数对齐 | GrokBot | core |
| 3 | `data_quality` | 缺口/停机、插针、收益异常、量能异常检查，报告+逐根标记 | GrokBot | core |
| 4 | `indicators` | MACD、Vegas EMA、KDJ、ATR、摆动点、MACD 背离（纯函数） | Codex | — |
| 5 | `levels` | 波段切分（ZigZag/缠论笔/道氏/分形）、口径 A 摆动极值带、口径 B Floor Pivot、斐波那契、Volume Profile、趋势线、盘整区间与极性翻转、估算清算区 → 统一 `LevelBand`（带来源周期 tf） | Codex | core |
| 6 | `confluence` | 价位带聚类成共振区并打分（确认层不能单独成区；高周期权重更高）、关键价位质量分 | Codex | core |
| 7 | `strategies` | 统一策略接口；`MTFConfluenceStrategy`（两级结构，主设计）与 `ConfluenceStrategy`（旧 5m 对比版）；时机形态；可插拔复核层 | Codex | core, indicators, levels, confluence |
| 8 | `backtest` | 与策略无关的回测引擎：成交、手续费、滑点、仓位、止损止盈、指标；任意周期与时间区间 | Codex | core |
| 9 | `risk` | 最大连亏、最差单日、最长回撤时长、持仓暴露等 | Codex | core |
| 10 | `evaluation` | 样本内/外切分、小网格、逐年稳健性、未来函数检查、蒙特卡洛、形态事件研究、关键价位准确度验证、消融/组合研究 | Codex | core, backtest, risk（研究函数可调用 strategies） |
| 11 | `experiments` | 实验登记：config + git commit + 指标 + 产物 | GrokBot | — |
| 12 | 前端（交互报告页） | `reports/` 导出 JSON → Grok Bot Page（WriteCanvas） | GrokBot | 读取文件 |
| 13 | `ops` | 数据更新调度、运行日志、错误告警、信号推送占位 | GrokBot | core, data_ingest |

每个包都有自己的中文 `README.md`（用途 / 公共接口 / config 键 / 依赖）。模块之间只通过 `__init__.py` 导出的公共接口或数据文件交互；`tests/<模块>/` 按模块组织单测。

## 数据流

```
data.binance.vision 归档 ─┐                         ┌─> data_quality ─> reports/data_quality.json
REST /api/v3/klines ──────┼─> data_ingest ─> data_store (1m parquet → 按需重采样 15m/1h/4h/1d; OI parquet)
WS kline_1m ──────────────┘          ▲ ops 调度(5 分钟)        │ load_bars(cfg, tf, start, end)
                                                               ▼
                indicators ──┐                       strategies.ConfluenceStrategy
                levels ──────┼─> confluence zones ─>  (方向层 → 位置层 → 时机层 [→ 可选复核层])
                             │                               │ 信号表（时间/方向/价位/命中层/置信度）
                             │                               ▼
                             │                     backtest.run_backtest（策略无关）
                             │                               ▼
                             │            risk + evaluation（IS/OOS、逐年、蒙特卡洛、未来函数检查）
                             │                               ▼
                             └──────────────> experiments 登记  ─> reports/*.json/csv/png ─> 交互报告页
```

## 策略设计：两级结构（MTF 主设计）
| 层级 | 周期 | 作用 | 来源 |
|---|---|---|---|
| **大级别（big tier）** | 1d、4h（`tiers.big.tfs` = `mtf.level_tfs`） | 决定**在哪交易**（共振区）、**止损**（区外）、**止盈**（下一个大级别区） | 大周期“波段”起止点：ZigZag（ATR 倍数反转，默认主方法）/ 缠论笔 / 道氏结构 / 分形（对比）；口径 B 日线 Floor Pivot；斐波那契；Vegas；Volume Profile（确认层）；趋势线；盘整区间及极性翻转；估算清算区（确认层） |
| **方向层** | 4h 主、1d 仲裁（1h 次要） | 大趋势方向；长周期与短周期冲突以长周期为准 | MACD 背离 + Vegas/EMA；可选道氏趋势 |
| **小级别（small tier）** | 交易周期 15m / 1h（`mtf.entry_tf`） | **只决定入场时机**，且必须发生在大级别区内；小级别位**永不单独决定交易** | KDJ 超卖金叉、小级别位收回、突破小级别阻力、结构转换（LL→HL→HH）、假跌破收回（spring）、突破回踩再突破 |

旧版 5m 单周期策略（`strategies.ConfluenceStrategy`）保留为对比变体。关键价位准确度（`evaluation.level_validation_study` / `level_method_comparison`）在样本内比较各波段切分方法，选最准的方法再进入策略网格；样本外只报告。

## 关键约束
- 所有计算只用已收线 K 线；高周期值只在其最后一根低周期 K 线收线后可见；摆动点在 i+N 根收线后才确认；Floor Pivot 用前一个完整 UTC 自然日；OI 快照滞后 1 根才可用。
- 同一根 K 线只产生一次决策；同一次触及只产生一个信号；同时最多 1 个持仓。
- 参数全部在 `config.yaml`；代码不硬编码策略参数和路径（路径相对项目根，由 config 解析）。

## 扩展点
1. **新策略**：实现 `core.interfaces.Strategy.generate_signals(bars, aux) -> 信号表`，即可直接复用 `backtest`/`risk`/`evaluation`/`experiments`，周期与区间由 config/CLI 选择（`scripts/run_backtest.py --timeframe 15m --start ... --end ...`）。
2. **AI 复核/过滤层（未来，暂未实现）**：`core.interfaces.SignalReviewer.review(candidate, context) -> {approve, reason}`；context 含最近 K 线、指标值、可选的渲染图表路径（供看图 AI 判断）。策略在候选信号产生后依次调用 reviewers，被拒信号单独记录；响应按请求哈希缓存到 `experiments` 登记库（`reviewer_cache`），保证回测可复现。
3. **Web 应用（未来，暂未实现）**：各模块入口均为 config 驱动、输入输出可 JSON 序列化（`to_dict()`/记录列表）、无硬编码路径，未来的 FastAPI 后端可直接调用 `data_store.load_bars`、`backtest.run_backtest`、`evaluation.*`、`ExperimentRegistry.list_runs/load_run`；交互报告页的数据格式即 `reports/study_results.json`。
4. **信号推送（未来）**：`ops.alerts.push_signal` 占位，`ws_stream.run(on_closed_bar=...)` 回调接口；永不自动下单。
