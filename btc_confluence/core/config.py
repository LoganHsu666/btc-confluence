"""Config loader (GrokBot)."""
from __future__ import annotations
import copy
from pathlib import Path
import yaml

ROOT = Path(__file__).resolve().parents[2]


def load_config(path: str | Path | None = None) -> dict:
    p = Path(path) if path else ROOT / "config.yaml"
    with open(p, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def override(cfg: dict, updates: dict) -> dict:
    """Return a deep copy of cfg with dotted-key updates applied, e.g. {'confluence.pivot_config': 'A'}."""
    out = copy.deepcopy(cfg)
    for k, v in updates.items():
        node = out
        parts = k.split(".")
        for part in parts[:-1]:
            node = node.setdefault(part, {})
        node[parts[-1]] = v
    return out


def resolve(path: str | Path) -> Path:
    p = Path(path)
    return p if p.is_absolute() else ROOT / p
