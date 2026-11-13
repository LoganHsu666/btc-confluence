# core：共享契约与时间对齐

## 用途
本次新增不可变的价位带、共振区和策略协议，供后续研究模块通过公共接口交换数据。现有 bars/config/logging 实现由 GrokBot 维护，本次未修改。

## 公共接口
从 `btc_confluence.core` 导入：

- `LevelBand(price: float, lo: float, hi: float, layer: str, label: str, weight: float = 1.0, side: str = 'both')`。要求有限数值、`lo <= price <= hi` 和非负权重；`to_dict()` 可直接 JSON 序列化。
- `Zone(lo: float, hi: float, center: float, layers: tuple[str, ...], labels: tuple[str, ...], core_hits: int, confirm_hits: int, score: float)`；`to_dict()` 将元组转换成列表。
- `Strategy` 协议：`name: str` 和 `generate_signals(self, bars: pd.DataFrame, aux: dict) -> pd.DataFrame`。
- `SIGNAL_COLUMNS = ('side', 'ref_price', 'stop', 'take_profit', 'confidence', 'layers', 'detail')`；信号索引为 UTC 决策 K 线开盘时间，决策发生在该线收盘，只能使用截至该线的信息。side 为 +1/-1，layers 为 `|` 分隔字符串，detail 为 JSON 字符串。
- `BAR_COLUMNS = ('open', 'high', 'low', 'close', 'volume')`；bars 索引唯一、有序、UTC，且全部已收盘。aux 可包含 `oi`（UTC 快照索引、`sum_open_interest` 列）、`timeframe`、完整 `cfg`。
- 原有工具：`tf_to_rule(tf)`, `tf_to_ms(tf)`, `resample_closed(df, rule, base_ms=300_000, allow_partial_if_ended=True)`, `align_htf_to_base(htf, base_index, rule, base_ms=300_000)`，以及 `load_config(path=None)`, `override(cfg, updates)`, `resolve(path)`、`get_logger(name)`。

高周期开盘 T 的结果在 `T + 高周期长度 - 基础周期长度` 对应基础 K 线的收盘时可用。重采样默认允许已经结束但存在缺失基础线的周期；未结束周期不可用。严格完整模式传 `allow_partial_if_ended=False`。

DataFrame 输出可使用 `frame.reset_index().to_dict('records')`；调用方须将时间戳转 ISO 字符串，缺失值转 None。LevelBand/Zone 的 `to_dict()` 输出直接可 JSON 序列化。

## 使用的 config 键
契约没有策略参数。时间对齐调用方显式传入 `data.interval_ms` / `data.base_interval_ms` 和目标周期。

## 依赖的其他模块
无内部模块依赖；使用标准库与 pandas。

可选审核协议：`SignalReviewer(Protocol)` 提供 `name: str` 及
`review(candidate: dict, context: dict) -> dict`，返回 `approve: bool`、`reason: str`。
context 含 recent_bars 窗口、indicators 字典及可选 chart_image_path；协议本身无 AI 或网络调用。

## 多周期契约

`LevelBand` 新增可选字段 `tf: str = ''`，位于既有字段之后，旧的位置参数调用兼容。
MTF 信号仍返回 `SIGNAL_COLUMNS`；时间戳仍表示入场柱开盘时间，决策发生在其收盘。
所有 HTF 使用 `resample_closed`，只返回已经结束的周期；对齐统一通过
`align_htf_to_base`，某 HTF 值从「入场柱收盘 == HTF 收盘」的柱起可见。
因此不能直接用 HTF 开盘索引 forward-fill 到入场柱，否则会提前使用未来信息。
摆动确认位置同样先在 HTF 上确定，再按 HTF 收盘时间映射。缺少历史时不补造 HTF 数据。
