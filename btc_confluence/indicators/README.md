# indicators：因果指标

## 用途
仅依赖 numpy/pandas，输入同索引 Series，常规指标输出保留索引；摆动点输出确认事件表。函数不读取配置文件、不访问网络。

## 公共接口
全部从 `btc_confluence.indicators` 导入：

| 签名 | 输出 |
|---|---|
| `ema(s, n)` | Series，adjust=False，以首个有效观测初始化 |
| `macd(close, fast, slow, signal)` | DataFrame：dif、dea、hist；hist = 2*(dif-dea)，中国常用柱值约定 |
| `vegas(close, ema_fast=144, ema_slow=169, ema_filter=576)` | DataFrame：ema_fast、ema_slow、ema_filter、tunnel_hi、tunnel_lo |
| `kdj(high, low, close, n=9, m1=3, m2=3)` | DataFrame：k、d、j；K/D 显式从 50 递推 |
| `atr(high, low, close, n=14)` | Series，前 n-1 项缺失，第 n 项用前 n 个 TR 算术均值，随后 Wilder 递推 |
| `swing_points(high, low, n)` | 事件 DataFrame：pivot_time、confirm_time、kind、price、pivot_pos、confirm_pos |
| `macd_divergence(close, high, low, macd_series, swing_n=3, max_lookback_bars=288)` | DataFrame：bull_div、bear_div，布尔列 |
| `bars_since(flag)` | Series，距最近 True 的位置差；从未发生则 NaN |

KDJ 起始阶段使用已有历史（min_periods=1），高低相等时 RSV=50。输入价格序列应同索引、有限且按时间递增。摆动高点左侧严格大于、右侧大于等于，低点镜像；相等极值选最左端，完整左右 n 根缺一不可。在 pivot_pos+n 才发布事件。背离比较同类相邻摆动，价格和 MACD 都取枢轴位置，标记只出现在第二个摆动确认线；lookback 按两个 pivot_pos 差计算（包含边界）。同一根可同时确认高、低事件。

所有常规指标为线性时间向量计算；swing_points 为 rolling 极值加事件提取，不逐根扫描窗口。事件表可交给 levels 使用，避免重复计算。DataFrame 可 `.reset_index().to_dict('records')`，对外 JSON 时将时间转 ISO、NaN 转 None。

## 使用的 config 键
调用方显式展开 `indicators.macd.{fast,slow,signal}`、`indicators.vegas.{ema_fast,ema_slow,ema_filter}`、`indicators.kdj.{n,m1,m2}`、`indicators.atr.n`、`indicators.divergence.{swing_n,max_lookback_bars,source}`、`indicators.swing_pivot.n`。source 由调用方选择 dif/hist；默认参数仅对应规格默认值，不读取全局状态。

## 依赖的其他模块
无。

## 大波段枢轴（逐时点）

`zigzag_points(high, low, close, atr, threshold_type, atr_mult, pct)` 与
`swing_points` 返回相同六列事件表。默认主方法为 ZigZag：跟踪运行极值，
在后续柱的反向 high/low 首次达到阈值时发布；ATR 阈值固定取极值柱的 ATR，
pct 阈值取极值价格绝对值乘 pct。事件高低交替，confirm_pos 为确认柱，
末尾未确认极值不输出，任意前缀输出均不回写。起始方向由首次有效反转决定；
同时满足两方向时先确认 high。同柱创新极值时不假定柱内先后顺序，不在该柱确认该极值。
ATR 尚未有效的极值不能确认。close 提供事件索引，反转判定使用影线。

`pivot_events(bars_tf, tf, cfg)` 按 `pivots.method` 分派（缺省 zigzag）：
读取 `pivots.zigzag.{threshold_type,atr_mult,pct,atr_n}`，自行计算来源周期 ATR；
fractal 对照读取 `pivots.fractal_n[tf]`，缺失时回退 `mtf.swing_n[tf]`。
不支持的 method 明确抛出 ValueError。背离继续使用 indicators.divergence.swing_n，
入场结构止损继续使用 indicators.swing_pivot.n。

## 缠论笔与道氏结构

`chan_bi_points(high, low, cfg_chan)`、`dow_points(high, low, close, atr, cfg_dow)`
均返回上述六列；`pivot_events` 支持 `chan_bi` / `dow`，配置分别取 `pivots.chan` / `pivots.dow`。
所有输入均为已收线数据，确认事件不回写，任意前缀与完整输出按 confirm_pos 截断一致。
时间仍采用原 K 线标签（开盘时间）；confirm_time 所指柱**收盘后**才可用。

笔的规则：包含时按当前趋势上行取 max(high)/max(low)，下行取 min/min；初始趋势未知时约定向上。
保留高低价格各自对应的原柱位置，相等取较早者。处理后顶分型要求中柱高、低均严格高于左右柱，底分型镜像。
中柱位置差至少为 `min_bars_between`（默认 4；按位置差计，不是中间空出的柱数）。
首个端点在合格反向分型前保持候选，同类更极端者替换；首笔两端在反向分型右柱收盘一起确认。
之后仅接受满足间隔的异类分型，已确认端点不再移动；末尾尚不能组成首笔的候选不输出。
`use_xianduan=true` 为简化特征序列：连续三个同类笔端点中间出现严格极值，在第三个端点确认时发布中间端点，线段端点高低交替。
未实现递归特征包含、缺口及第二特征序列确认，不能等同完整缠论线段。

道氏基础摆动为 ATR ZigZag，阈值 `base_atr_mult`（默认 1.5），ATR 周期优先 dow.atr_n，
其次 zigzag.atr_n（默认 14）。相对已接受的同类结构端点分类 HH/HL/LH/LL，相等中性。
初始化保留基础端点，HH+HL 建立上涨、LH+LL 建立下跌；上涨保留 HH/HL 和首个 LL，拒绝 LH，
下跌镜像，首个 HH 转涨。确认位置沿用基础摆动，不等待未来趋势成立才追溯发布。
结构筛选可能产生相邻同类端点，下游 Fibonacci 仍只使用相邻异类端点。

`dow_trend(events_or_bars, index=None, cfg_dow=None) -> Series` 返回 +1/-1/0，
仅在确认柱更新并向后保持。输入 OHLC 时自行计算基础摆动；输入事件时可提供完整来源柱 index，
不提供则返回不同确认时间上的值。未知结构为 0，不向过去填充趋势。
