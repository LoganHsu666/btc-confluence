# Task15 结果

- 主交易周期改为 15m；raw_path 指向 data/raw/BTCUSDT_1m.parquet。15m/1h/4h/1d 均按需从 1m 重采样，1m 也用于同根止损/止盈先后判定（同分钟双命中或缺分钟保守止损优先；分批止盈余仓仍保守处理）。
- 历史下载、REST/WS 增量、scheduler 和质量检查只读写 1m K 线；保留 BTCUSDT_um_metrics_5m.parquet，期货指标维持独立 5m 间隔。
- 全量测试：`.venv/bin/python -m pytest -q`，142 项全部通过，退出码 0；仅有 pandas 周期别名弃用警告。另通过 git diff --check。
- 测试全部通过后，已删除 data/raw/BTCUSDT_5m.parquet；1m 和期货指标文件保留。
- 未启动、停止或重启 scheduler。旧进程需由操作者停止后再运行下面的启动命令，避免重复进程；旧进程持有旧配置，重启前仍可能重新生成旧文件。

scheduler 重启时的准确启动命令（先由操作者停止原进程）：

```bash
cd /workspace/btc-confluence && nohup .venv/bin/python scripts/run_scheduler.py >> logs/scheduler.log 2>&1 < /dev/null &
```
