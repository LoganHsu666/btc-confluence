# data_quality — 数据质量检查（GrokBot 编写）

**用途**：检测缺口/交易所停机、异常插针、收益异常、零成交量、量能异常、不完整 K 线；输出 JSON 报告和逐根标记。只标记、不删除数据；所有基准只用过去数据（滚动后移一根）。

**公共接口**
- `quality_flags(df, interval_ms, cfg_q=None) -> DataFrame[gap_before, spike_wick, return_outlier, zero_volume, volume_spike, partial_bar]`
- `quality_report(df, interval_ms, cfg_q=None) -> dict`（计数、按年计数、停机时段列表、最大插针）
- CLI：`scripts/data_quality.py` → `reports/data_quality.json`

**config 键**：`data_quality.window, wick_k, wick_min_pct, ret_k, vol_k, downtime_min_bars, report_path`。

**依赖**：`core`（仅 CLI 使用 config）。
