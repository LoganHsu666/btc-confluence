"""Experiment registry (GrokBot).

Layout (root default: <project>/experiments_registry):
  index.jsonl                       one JSON line per run (id, name, created_utc, git_commit, dirty, tags, headline metrics)
  runs/<run_id>/config.json         full config used (after overrides)
  runs/<run_id>/overrides.json      the dotted overrides vs config.yaml
  runs/<run_id>/metrics.json        JSON metrics
  runs/<run_id>/artifacts/...       trades.csv, signals.csv, equity.csv, charts, reviewer cache, etc.
All inputs/outputs are JSON-serializable so a future web backend can list/compare runs directly.
"""
from __future__ import annotations
import hashlib
import json
import math
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
import pandas as pd


def _jsonable(o):
    if isinstance(o, dict):
        return {str(k): _jsonable(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_jsonable(v) for v in o]
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, (pd.Timestamp, datetime)):
        return o.isoformat()
    if hasattr(o, "item"):
        try:
            return _jsonable(o.item())
        except Exception:  # noqa
            pass
    if hasattr(o, "to_dict"):
        return _jsonable(o.to_dict())
    return o


def git_info(root: Path) -> dict:
    def run(*a):
        try:
            return subprocess.run(["git", *a], cwd=root, capture_output=True, text=True, timeout=10).stdout.strip()
        except Exception:  # noqa
            return ""
    return {"commit": run("rev-parse", "HEAD") or None, "dirty": bool(run("status", "--porcelain"))}


class ExperimentRegistry:
    def __init__(self, root: str | Path, project_root: str | Path):
        self.root = Path(root)
        self.project_root = Path(project_root)
        (self.root / "runs").mkdir(parents=True, exist_ok=True)

    def save_run(self, name: str, cfg: dict, metrics: dict, overrides: dict | None = None,
                 artifacts: dict[str, object] | None = None, tags: list[str] | None = None,
                 headline_keys=("trades", "win_rate", "payoff_ratio", "total_return", "max_drawdown", "total_r")) -> str:
        """artifacts: {filename: DataFrame | dict | str(path to copy)}. Returns run_id."""
        now = datetime.now(timezone.utc)
        h = hashlib.sha1(json.dumps(_jsonable(cfg), sort_keys=True).encode()).hexdigest()[:8]
        run_id = f"{now:%Y%m%dT%H%M%S%f}_{name}_{h}".replace("/", "-").replace("+", "p")
        d = self.root / "runs" / run_id
        (d / "artifacts").mkdir(parents=True)
        g = git_info(self.project_root)
        (d / "config.json").write_text(json.dumps(_jsonable(cfg), indent=2, ensure_ascii=False))
        (d / "overrides.json").write_text(json.dumps(_jsonable(overrides or {}), indent=2, ensure_ascii=False))
        (d / "metrics.json").write_text(json.dumps(_jsonable(metrics), indent=2, ensure_ascii=False))
        for fname, obj in (artifacts or {}).items():
            p = d / "artifacts" / fname
            if isinstance(obj, pd.DataFrame) or isinstance(obj, pd.Series):
                obj.to_csv(p)
            elif isinstance(obj, (dict, list)):
                p.write_text(json.dumps(_jsonable(obj), indent=2, ensure_ascii=False))
            elif isinstance(obj, (str, Path)) and Path(obj).exists():
                shutil.copy(obj, p)
        flat = metrics.get("summary", metrics) if isinstance(metrics, dict) else {}
        entry = {"run_id": run_id, "name": name, "created_utc": now.isoformat(), "git_commit": g["commit"],
                 "git_dirty": g["dirty"], "config_hash": h, "tags": tags or [], "overrides": _jsonable(overrides or {}),
                 "headline": {k: _jsonable(flat.get(k)) for k in headline_keys if k in flat}}
        with open(self.root / "index.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return run_id

    def list_runs(self) -> list[dict]:
        p = self.root / "index.jsonl"
        return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []

    def load_run(self, run_id: str) -> dict:
        d = self.root / "runs" / run_id
        return {k: json.loads((d / f"{k}.json").read_text()) for k in ("config", "overrides", "metrics")}

    # cache for future AI reviewer/filter responses (keyed by a hash of the request), for reproducibility
    def reviewer_cache_get(self, key: str):
        p = self.root / "reviewer_cache" / f"{key}.json"
        return json.loads(p.read_text()) if p.exists() else None

    def reviewer_cache_put(self, key: str, response: dict):
        p = self.root / "reviewer_cache"
        p.mkdir(exist_ok=True)
        (p / f"{key}.json").write_text(json.dumps(_jsonable(response), ensure_ascii=False))
