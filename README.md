# BTCUSDT 多周期共振策略 —— 研究 / 回测系统

> **仅用于研究与回测。** 不含任何下单、自动交易代码，不使用交易所 API Key，只读币安公开数据。回测通过前不接实盘。

模块结构、数据流和扩展点见 [ARCHITECTURE.md](ARCHITECTURE.md)；每个模块目录下有自己的 README（用途 / 接口 / config 键 / 依赖）。

## 分工（谁写了什么）
| 部分 | 作者 |
|---|---|
| 环境、`data_ingest`（全历史下载/REST/WS/增量）、`data_store`（清洗/对齐/重采样/存储）、`data_quality`、`experiments`（登记+主研究流程 `study.py`）、`ops`（调度/日志/告警）、`reports`、全部 `scripts/`、config.yaml、本 README / ARCHITECTURE、数据与登记模块的单测 | **GrokBot** |
| `core/interfaces.py`（共享契约）、`indicators`、`levels`（含估算清算区）、`confluence`、`strategies`、`backtest`、`risk`、`evaluation` 及其单测和 README | **Codex CLI**（由 GrokBot 按 `docs/CODEX_SPEC.md` 分 4 次下达任务，并逐次审查） |

GrokBot 审查后让 Codex 返工的问题：
1. 共振区过宽（如 110,027–111,679，宽 1.5%）：单链聚类把一串价位连成一片，且 Volume Profile 被放进聚类图“桥接”核心价位——违反“筹码集中度只作确认层、不得定点”。改为：只用核心层（A/B/Vegas/斐波那契）聚类，单区宽度上限 0.6%，确认层（VP/清算区）只“挂靠”到已有区上；Vegas 只用 EMA144/EMA169 两条线作价位，不再把整个通道区间当一个价位带。
2. “触及共振区”判定复用了 0.3% 的聚类容差，导致约 79% 的 5m K 线都算“在支撑区”。新增 `confluence.touch_tolerance_pct`（默认 0：最低价必须真实进入区内、收盘不跌破区下沿）。

## 口径说明
- **标的/周期**：币安现货 BTCUSDT；最短交易周期 15m；15m/1h/4h/1d 均从唯一的 1m parquet 按需重采样。
- **时间**：全部 UTC，按 K 线开盘时间对齐、去重；只用已收线 K 线。
- **方向层**：MACD(12,26,9) 背离——价格摆动低点创新低而 MACD 柱（2×(DIF−DEA)）在对应摆动点抬高=底背离，在第二个摆动点被确认（右侧 3 根收线）那根 K 线生效，有效期 `validity_bars`；方向规则三选一（见下）。长周期（1h/4h/两者）以其 EMA144/169 通道判多空：收盘在通道上方=多、下方=空、中间=中性；长周期为空时禁止做多（长周期优先）。
- **位置层**：核心层 = 口径 A 摆动极值带 / 口径 B Floor Pivot / Vegas EMA144、EMA169 / 斐波那契；确认层 = Volume Profile（最近 200 根，POC + 成交量前 30% 价格带）、估算清算区。价位间距 ≤0.3% 聚成同一共振区（单区宽 ≤0.6%），核心层命中数 ≥ `min_core_hits` 才算共振区；规格第 6 节要求做多必须有筹码密集区（VP）确认。
- **口径 A（主）**：最高价高于左 3 根且不低于右 3 根=摆动高点（右侧并列算本根，保证唯一性），低点镜像；在第 i+3 根收线时才确认；取最近 10 个，按 0.3% 聚类，按确认时间半衰期 576 根（2 天）加权。
- **口径 B（辅）**：前一个**完整** UTC 自然日的 H/L/C 计算 P、S1–S3、R1–R3；缺日不前向填充。
- **斐波那契**：最近一对相邻的、已确认的摆动高低点（口径 A 算法）；上涨段取 高−r×(高−低)，下跌段取 低+r×(高−低)，r ∈ {0.382, 0.5, 0.618, 0.786}。
- **时机层**：KDJ(9,3,3)，中式递推（K、D 初值 50）；超卖金叉 = K 上穿 D 且交叉前后 K 最小值 <20；J<0 为强超卖加分。金叉必须在触及共振区后 `kdj_window_bars` 根内出现。
- **出场**：信号 K 线收盘决策，下一根开盘价入场；止损 = min(共振区下沿 − 0.5×ATR14, 最近已确认摆动低点 × (1−0.05%))，取更远者；止盈 2R / 1.5R / 上方下一个共振区（可选含估算空头清算区）。同一根 K 线同时触及止损止盈按止损算；跳空穿过止损按开盘价成交；不限持仓时间；止损后不冷却；同时最多 1 笔持仓，持仓期间的新信号忽略。
- **置信度**：共振区内各层权重之和（核心层各 1.0、VP 0.5、清算区 0.5）+ 背离 1.0 + 强超卖 0.5。
- **估算清算区（Coinglass 热力图的免费近似）**：用币安 USD-M 每 5 分钟 OI 快照；OI 增加 ΔOI 时按 50/50 分给多空，按杠杆 10/25/50/100x（权重 35/30/20/15%）放到爆仓价 P×(1∓1/L±0.4%)；OI 减少时按比例削减；3 天半衰期衰减；价格穿过即移除；0.25% 分箱，强度 ≥90 分位的箱为显著清算区。快照 T 只在 T 之后那根 K 线收盘时可用。**这是粗略近似**：不知道真实杠杆分布、多空比例与开仓价，只能作为确认加分和止盈候选，不能单独定点/触发。OI 历史从 2020-09 开始，之前的年份该层自动缺失。

## 已采用的假设（用户授权“你来决定、多方案对比”）
1. 未定项先用默认值，再在**样本内**做小网格/逐项对比，只按样本内选，样本外只报告；记录测试组合数。
2. 方向偏多默认 = 底背离（有效期内）或 收盘 > EMA576；备选：底背离或 DIF>0；仅底背离。
3. 长周期默认 1h；备选 4h、1h 与 4h 都不看空。
4. 共振区最少核心命中默认 2；备选 3。背离有效期 24/48/96 根（2/4/8 小时），默认 48。金叉窗口 0/6/12 根，默认 6。
5. 仓位默认每笔风险 1% 账户（现货不加杠杆，名义仓位不超过权益）；备选全仓。仓位方式不改变信号，用样本内“收益/最大回撤”选择。
6. 选择指标：样本内净 R 合计（扣费后、与仓位无关），且样本内交易数 ≥15。
7. 本金 1000 USDT；手续费 0.1%/边；滑点 0.05%/边（往返合计约 0.3%）。
8. 主研究窗口：截至 2026-11-13 00:00 UTC 的最近 12 个月，前 8 个月样本内、后 4 个月样本外；若样本内交易 <30 笔则扩到 24 个月（保持 2/3 : 1/3）。另有逐年稳健性测试（全历史、固定参数、不调参）。
9. 做空按镜像实现，默认启用；永续资金费率按结算事件计入成本/收益。
10. 长周期多空用其 EMA144/169 通道判定（规格未定义，GrokBot 假设）。
11. 共振区宽度上限 0.6%、触及容差 0（GrokBot 审查后新增，见上）。

## 数据
- 现货 1m：2017-08-17 04:00 UTC 起至今，约 485 万根（`data/raw/BTCUSDT_1m.parquet`），仅保存 1m K 线。来源：`data.binance.vision` 月度/日度归档 + `data-api.binance.vision` REST 补齐（`api.binance.com` 在美国返回 451）。
- 合约 OI：`data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/`，2020-09-01 起，约 65 万条 5m 快照。
- 已知缺口：交易所维护停机共 32 段（最长 2018-02-08 约 33 小时），不填充；详见 `reports/data_quality.json`。
- 数据只存在 GrokBot 云端电脑上，常驻调度每 5 分钟增量更新。

## 运行方式
```bash
cd /workspace/btc-confluence
.venv/bin/python scripts/fetch_history.py            # 全量下载（1m 全历史 + OI）
.venv/bin/python scripts/update_incremental.py       # 增量更新（可放 cron）
nohup .venv/bin/python scripts/run_scheduler.py &    # 常驻调度（盒子上已在运行）
.venv/bin/python scripts/ws_stream.py                # 可选：WebSocket 实时 1m
.venv/bin/python scripts/data_quality.py             # 数据质量报告
.venv/bin/python -m pytest                           # 单测（按模块组织）
.venv/bin/python scripts/run_study.py [--months 24]  # 主研究：IS/OOS 选择 + 对比 + 逐年 + 风险 + 蒙特卡洛
.venv/bin/python scripts/make_report.py              # 生成 summary.md/json、equity.png
.venv/bin/python scripts/run_backtest.py --timeframe 15m --start 2024-01-01 --end 2025-01-01 --set confluence.pivot_config=A
```
每次运行自动登记到 `experiments_registry/`（config、git commit、指标、产物）。

## 策略预设对比（同一引擎，`config.yaml → presets`）
| 预设 | 方向 | 位置 | 确认 | 出场 |
|---|---|---|---|---|
| `spec_confluence` | 规格版（MACD 背离/DIF + Vegas/EMA，样本内选择） | 大周期共振区 | KDJ/形态 | 规格版止损 + R 倍数/下一区止盈 |
| `blogger_dow_vegas_fib` | 方向周期道氏结构 HH/HL | Vegas 通道 + 大周期波段位 | 筹码(VP) + 估算清算 | 止损：0.786 回撤位或波段低点之外取更远；止盈：最近大周期波段 1.272/1.618 扩展（第一个 ≥1R） |
| `yanchibit_rules` | MACD 零轴上方 + 趋势线未破 | 大周期波段位 + 震荡区间上下沿 + 极性互换位 | 资金费率过滤；假突破禁多 | 分批止盈（TP1 走 75%，留 25% 保本跑到 4R）、浮盈 1R 后移保本、止盈后同区不追 |

`yanchibit_rules` 的规则来自博主 颜驰Bit 的音频转写（`/workspace/yanchibit/transcripts/`，fox 整理）：破阻变撑、区间下沿做多/突破后顺势、优先右侧收盘确认（左侧只在预设位）、上破前高后收回区间=强烈看空、MACD 零轴 + 趋势线判断趋势、资金费率高（≥0.01%/8h）不利多头、到目标先大部分止盈、有浮盈移保本、小止损、止盈后不追。
**他本人基本不用 Vegas / 斐波那契 / 筹码 / 清算**——这些是我们的加法，只在 `blogger_dow_vegas_fib` 里。还额外对比了“规格版 + 颜驰Bit 出场”，以隔离出场规则本身的贡献。
他的帖子配图（SNDK/SKHYNIX 等个股，非 BTC）只作画线方式的视觉参考，不参与训练/调参。

### 资金费率数据
- 来源：data.binance.vision `futures/um/monthly/fundingRate/BTCUSDT`，2020-01 起，每 8h 一条（`data/futures/funding.parquet`）。
- 点时：费率在结算时刻 `calc_time` 之后才可用。
- 增量：`fapi.binance.com` 在本机所在地区返回 451（受限），因此增量退回为“刷新月度归档”——当月费率要到次月初归档发布后才补齐；最近几周缺失时过滤器视为“无数据、不过滤”。
- 运行 `python scripts/fetch_funding.py`；调度器每日任务自动刷新。

## 防过拟合（多重检验 + 前推）
- **所有选择只在 IS 上做**；OOS 只报告。报告中每个数字都标注：`IS（乐观，已被选择污染）`、`选择后 OOS（诚实）`、`前推 OOS（诚实）`。
- **试验次数全记账**：策略变体数 + 关键位方法变体数 + 消融测试数 + 前推候选评估数 → `n_tests_total`，并给出 Bonferroni 每项显著性门槛。
- **Deflated Sharpe Ratio**：对 IS 选中配置，按总试验次数和各试验间夏普方差折减；DSR < 0.95 表示“很可能只是从很多次尝试里挑出来的运气”。
- **White's Reality Check**（平稳自助法，1000 次，平均块长 10 天）：检验 IS 里“最好的那个变体”是否显著优于持币；p 值大 = 最优者与噪声无法区分。
- **前推验证（walk-forward）**：2020-09 起，训练 12 个月 → 测试 3 个月，每 3 个月滚动；每折只在训练窗内从**预先声明的候选集合**中选择（不从主研究结果挑，避免泄漏），测试窗首尾相接得到前推权益曲线。
- **偏好简单**：IS 指标与最优相差 ≤ 0.03R（或 ≤10%）时选复杂度更低的配置（复杂度 = 启用的层/触发/周期/过滤器个数），选择日志写入 `selection_log`。

Task16 adds the independent `false_breakdown_reclaim` strategy. Default shorts
are enabled and the default direction rule is Dow; Chan remains opt-in and is
excluded from the default level-method grid. Run
`.venv/bin/python scripts/run_fbr_study.py` for the small-grid 15m/1h/4h study.
See [strategy rules](btc_confluence/strategies/README.md),
[study results](reports/fbr/summary.md) and [Task16 log](logs/task16_result.md).
Funding coverage limitations are disclosed with the results.
