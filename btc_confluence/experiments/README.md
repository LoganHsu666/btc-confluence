# experiments — 实验登记（GrokBot 编写）

**用途**：每次回测/对比运行自动保存：完整 config、相对 config.yaml 的覆盖项、git commit 与是否有未提交改动、指标 JSON、产物（交易 CSV、信号 CSV、权益曲线、图表等），便于复现与横向比较。也预留了未来 AI 复核层（reviewer）的响应缓存。

**公共接口**（输入输出均可 JSON 序列化，方便以后 Web 后端直接调用）
- `ExperimentRegistry(root, project_root)`
- `.save_run(name, cfg, metrics, overrides=None, artifacts=None, tags=None) -> run_id`
- `.list_runs() -> list[dict]`、`.load_run(run_id) -> {config, overrides, metrics}`
- `.reviewer_cache_get(key)` / `.reviewer_cache_put(key, response)`

**目录**：`experiments_registry/index.jsonl`、`experiments_registry/runs/<run_id>/{config,overrides,metrics}.json, artifacts/`

**config 键**：`experiments_registry.root`。**依赖**：无（仅 pandas）。
