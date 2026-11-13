# data_ingest — 数据抓取与增量更新（GrokBot 编写）

**用途**：从币安公开数据源下载 BTCUSDT 现货全历史 1m K 线（2017-08-17 上线至今）和 USD-M 合约持仓量（OI）快照，并保持增量更新。只读公开行情，不需要 API Key，不含任何下单代码。

**数据源与回退顺序**
1. 批量历史：`data.binance.vision` 月度归档（完整月份）→ 日度归档（当月至昨天）。
2. 最新补齐：REST `/api/v3/klines`，按顺序尝试 `api.binance.com`（美国返回 451）→ `data-api.binance.vision`。
3. 实时：WebSocket `btcusdt@kline_1m`，`stream.binance.com`（美国被拒）→ `data-stream.binance.vision`；只保存 `k.x=true`（已收线）的 K 线；每次（重）连接先用 REST 补缺口。
4. 合约 OI：`data.binance.vision/data/futures/um/daily/metrics/BTCUSDT/`（5 分钟快照，2020-09-01 起，约 1 天延迟发布）。

**公共接口**
| 函数 | 输入 → 输出 |
|---|---|
| `binance_rest.fetch_klines(symbol, interval, start_ms, end_ms, base_urls, limit, sleep_s, logger)` | → `(DataFrame[open_time_ms, OHLCV...], host_used)`，开盘时间 ∈ [start, end) |
| `archive.spot_klines_range(base, symbol, interval, start, end, workers, logger)` | → 原始 K 线 DataFrame（月度+日度归档） |
| `archive.futures_metrics_days(base, symbol, start_date, end_date, workers, logger)` / `archive.clean_metrics(df)` | → OI 快照，索引 `snapshot_time`(UTC) |
| `updater.update_klines(cfg, logger) -> int` | REST 增量更新 1m 库并重建 5m 尾部，返回新增根数（幂等） |
| `updater.update_metrics(cfg, logger) -> int` | 追加新发布的 OI 日归档 |
| `ws_stream.run(cfg, raw_path, backfill_fn, logger, max_messages=None, on_closed_bar=None)` | WebSocket 增量（`on_closed_bar` 预留给未来信号推送） |

**CLI**：`scripts/fetch_history.py`（全量）、`scripts/update_incremental.py`（增量）、`scripts/ws_stream.py`（WS）。

**config 键**：`data.symbol, base_interval(_ms), interval(_ms), history_start_utc, futures_metrics_start_utc, rest_base_urls, ws_urls, archive_base_url, rest_limit, request_sleep_s, archive_workers, raw_1m_path, raw_path, futures_metrics_path, gap_report_path`。

**依赖**：`core`（config/logging）、`data_store`（清洗与存储）。

**注意**：WS 每收一根 1m 就重写整个 1m parquet（约 290MB，耗时 1–2 秒）；常驻更新默认用 `ops` 的 5 分钟 REST 轮询，WS 作为可选项。
