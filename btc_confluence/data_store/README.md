# data_store — 清洗、对齐、存储与多周期加载（GrokBot 编写）

**用途**：回测与实时共用的唯一清洗路径；本地 parquet 存储；从 1m/5m 基础数据重采样任意周期。

**清洗口径**（`clean.clean_klines`）
- 时间统一 UTC，索引 = K 线**开盘时间**，对齐到周期网格。
- 2017-12-04~12-18 币安历史数据存在开盘时间偏移几秒（如 06:00:20.799）的情况：向下吸附到网格；同一槽位若有正常数据，以正常数据为准（共 21,602 根 1m）。
- 同一开盘时间重复：保留最后一条（最新更新）。
- 只保留**已收线** K 线（open_time + 周期 ≤ now，或 WS `x=true`）。
- OHLC 不自洽的行丢弃；缺口**不填充**（不伪造价格），写入缺口报告。

**重采样**（`core.bars.resample_closed`，此处再导出）：按 UTC 左闭、开盘时间标注；只输出已结束的周期（完整，或数据中已有该周期之后的 K 线——用于交易所停机造成的不完整周期，`n_base` 列记录实际包含根数）；正在形成的最后一个周期不输出。高周期映射到低周期用 `align_htf_to_base`：高周期 K 线只在其**最后一根**低周期 K 线收线时才可见，无未来函数。

**公共接口**
| 函数 | 说明 |
|---|---|
| `clean.raw_to_frame(rows)` | 币安数组 → DataFrame（兼容毫秒/微秒时间戳） |
| `clean.clean_klines(df, interval_ms, now_ms=None, logger=None)` | 清洗 |
| `clean.merge_klines(old, new)` / `clean.gap_report(df, interval_ms) -> dict` | 合并 / 缺口报告 |
| `store.read(path)` / `store.write(df, path)` | parquet 读写（原子替换） |
| `store.load_bars(cfg, timeframe='5m', start=None, end=None)` | 任意周期（1m/5m/15m/1h/4h/1d）的已收线 K 线 |
| `store.load_oi_metrics(cfg)` | OI 快照 |
| `store.study_window(cfg, months=None) -> (start, is_end, end)` | 主研究窗口与样本内/外切分点 |

**存储文件**：`data/raw/BTCUSDT_1m.parquet`（权威）、`data/raw/BTCUSDT_5m.parquet`（由 1m 生成）、`data/raw/BTCUSDT_um_metrics_5m.parquet`。

**config 键**：`data.raw_1m_path, raw_path, futures_metrics_path, interval_ms, base_interval_ms, end_utc, history_months`, `split.in_sample_fraction`。

**依赖**：`core`。
