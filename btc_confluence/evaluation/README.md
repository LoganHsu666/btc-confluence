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

依赖：backtest 公共接口、numpy/pandas；网格策略通过对象/工厂注入。消融研究复用 strategies.Features 与形态检测 helper。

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

### 价位验证研究
`level_validation_study(bars, features, cfg, start, end)` 返回可 JSON 序列化 dict：records、baseline_records，以及 overall/support/resistance 的 real/baseline 汇总。使用 features.frame.atr 和 features.zones 的已收盘入场周期区域；按触及前收盘相对区域中心划分支撑/阻力，冻结触及几何和 ATR；连续触及同标签区间只记一次。

从触及后的下一根开始：有利 high/low 相对触及 close ≥ reaction_atr×ATR 为 hold；close 低于 lo−break_atr×ATR（支撑）或高于 hi+break_atr×ATR（阻力）为 break；max_bars 内都没有则 none。同根冲突优先 break。触及和后续结果均限于 end 之前；尾部未完整观察标记 censored。hold_rate = hold / 全部触及，含 none。CI 使用 Wilson 二项 95% 区间；episode 可能相关，区间未修正序列相关性。

按真实质量分位数分箱（重复边界允许空箱，最外边界扩展至 0/100，随机组共用边界），各分量按 0–1 等宽五箱；每箱报告数量、hold_rate、CI、真实减随机差值，并计数 TF 来源及层。多来源同时计数。随机基线保留宽度、方向及来源，在同根 close±3 ATR 内均匀抽取不与任何真实区域重叠的中心；无可行区间则记录 baseline_skipped。固定 seed，每个触及抽取 random_levels_per_touch 个；历史分量按虚拟区域重新评分。虚拟区域无需实际触及，是同时间的安慰剂比较，非触及条件化基线。质量仅使用该时点已经成熟的历史，未来结果仅用于离线标签，不用于质量。

### 消融与组合研究

`ablation_study(bars, aux, cfg, start, end, strategy_cls) -> dict`，通常传入
`MTFConfluenceStrategy`。输入保留 start 前预热，研究窗口为 `[start,end)`；
end 之后的柱不参与特征或结果。不会修改配置，不读写报告文件。
一次预计算全部来源的指标与带，按层筛选后重建区域；未来结果矩阵仅计算一次。
返回 rows 可按 name/group/n/p_win/ci95/diff_vs_random/z 排序；
mean_fwd_returns_pct 以周期字符串为键，单位为百分比，缺失值为 null，支持严格 JSON。

研究单源区域只由该来源构建；VP/清算带本身也可定义研究区域。
研究触碰为 K 线 `[low,high]` 与区域相交，无方向过滤、无收盘守住要求。
单 KDJ 在任意位置触发；spring/retest 在任意来源区域触发，沿用 ATR 形态定义。
方向触发分别为 MACD 底背离仍有效、方向周期收盘高于 Vegas 通道；none 为全部柱。
两两组合包含同区域双来源、单来源形态/KDJ、时机与方向。
完整模型及逐项剔除使用生产信号规则（包含仲裁、触及 episode、质量门槛），
只禁用指定来源或触发/方向分量；删除 VP 时也删除必需 VP 确认。
未启用的生产分量被剔除时结果可不变。删除唯一时机条件后改为当柱触及即触发；
AND 模式删除 KDJ 后只要求形态，删除最后一种形态后只要求 KDJ；OR 模式仅移除对应分支。研究单分量统一多头，完整模型沿用
生产启用方向，按信号方向评价；随机基线统一多头（默认生产仅做多）。

下一开盘入场，1R = r_mult × 触发柱收盘已知的入场周期 ATR；同柱双触视作失败。
完整 max_bars 内未先到 +1R 记失败；尾部不足且未解决的事件计 censored 并排除概率分母。
收益取入场后第 h 根收盘，相应未来不足时不计该周期均值。
随机基线从同窗口有效触发柱按 seed 无放回均匀抽样，最多 random_baseline_samples 根。
报告 Wilson 95% CI、相对基线概率差、合并比例两样本 z；无方差时 z 为 null。
重叠事件、共同基线使 z 仅具探索意义，不能当作独立样本的严格显著性证据。

按完整模型→单项→逐项剔除→两两组合的确定性顺序截断到 max_combos，
返回 n_variants_tested、multiple_testing_note、bonferroni_alpha 与双侧
bonferroni_z_threshold（家族 alpha=0.05）。ablation.enabled=false 或上限为 0 时不计算。
OOS 只报告，不能用该结果反复选择参数后仍声称为独立验证。

性能复现：`PYTHONPATH=. .venv/bin/python tests/strategies/profile_ablation.py`。
本环境 110,000 根合成 15m 柱、seed=42、逐根 OI、默认配置：77 个变体总耗时
108.59 秒（包含一次完整预计算），进程峰值 RSS 861.29 MiB。研究区域采用惰性视图，
只保留当前区域，避免清算源在每个组合中复制全历史 Zone。此为合成数据测量，非真实行情保证。

## 枢轴方法准确性对比

`level_method_comparison(bars, aux, cfg, start, end, variants=None) -> dict`
接受带 name 的点分隔覆盖列表，也接受 `{name, overrides: {...}}`；省略时读取
level_validation_grid.variants。按 name 返回结果，每个支持变体只预计算一次，
保留 start 前预热，裁掉 end 及之后的数据。为了只研究关键价位，清算被禁用，
不运行交易信号/回测；不修改 cfg。固定 level_validation.seed 可严格复现。

每个 status=ok 记录有 overall/support/resistance，包含 hold_rate、
random_baseline_hold_rate、hold_rate_minus_random、ci95、random_ci95、
difference_ci95、n_touches、n_random、quality_quantiles；总体字段另提升至顶层，
study 保留原始验证结果。分位数表含真实/随机守住率及数量；difference_ci95
用两组 Wilson 区间端点相减，作为保守描述，未修正触及的序列相关性。
当前支持 zigzag/fractal，网格中的 chan_bi/dow 明确返回 status=unsupported，
不会偷偷替换算法。重复 name 抛错。

`select_level_method(results_is, metric='hold_rate_minus_random')` 返回有触及且
指标有效的最大值记录，平手按输入顺序；无有效记录返回 None。仅将 IS 结果传入
选择函数，OOS 由调用方固定已选参数后单独报告，不自动调参。
翻转质量分量 flip 直接采用 ranges.flip_quality_bonus（0.15 即 +15 分），总分截在 0–100。

价位方法对比现支持 `chan_bi`、`chan_bi+ranges`、`dow` 配置变体；与 zigzag/fractal 一样，
均先经 pivot_events 产生点时事件，再进行质量分及价位验证；未知方法仍显式记录 unsupported。
可视对比导出见 `btc_confluence.levels.segment_overlay`，包含每个端点的确认时间。
