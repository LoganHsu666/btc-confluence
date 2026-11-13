# reports — 报告产物（GrokBot 编写）

**用途**：把 `reports/study_results.json`（由 `scripts/run_study.py` 生成）转成 `summary.md`、`summary.json`、`equity.png`；`study_results.json` 同时是交互报告页（前端）的数据源，未来 Web 前端可直接读取。

**公共接口**：`build_reports(results_path) -> dict(summary)`；CLI：`scripts/make_report.py`。

**产物**：`reports/study_results.json`（完整结果：变体对比、权益/回撤曲线、逐年、风险、蒙特卡洛、交易窗口K线）、`signals.csv`、`trades.csv`、`summary.md/json`、`equity.png`、`data_quality.json`。

**依赖**：无内部依赖（只读文件）。
