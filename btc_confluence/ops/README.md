# ops — 调度、运行日志、告警（GrokBot 编写）

**用途**：常驻调度数据更新；运行日志；错误告警；未来信号推送占位。**永远不做自动交易。**

- `scheduler.run_forever(cfg)`：每 `ops.update_every_minutes`（5 分钟）REST 增量更新 1m/5m；每天 02:30 UTC 后更新一次 OI 归档。任何异常写日志 + 告警，循环不中断。
- `scheduler.run_once(cfg, logger=None, do_daily=False) -> dict`
- `alerts.alert(cfg, level, source, message, **extra)`：追加到 `logs/alerts.jsonl`
- `alerts.push_signal(cfg, signal)`：占位，默认关闭
- CLI：`nohup .venv/bin/python scripts/run_scheduler.py &`（盒子上没有 cron；有 cron 的机器可用 `scripts/crontab.example`）
- 日志：`logs/<任务名>_<UTC日期>.log`

**config 键**：`ops.update_every_minutes, alerts_path, signal_push.enabled`。**依赖**：`core`、`data_ingest`。
