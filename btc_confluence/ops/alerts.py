"""Error alerts (GrokBot): append JSON lines to ops.alerts_path. Push channels are a future placeholder."""
from __future__ import annotations
import json
from datetime import datetime, timezone
from ..core.config import resolve


def alert(cfg: dict, level: str, source: str, message: str, **extra) -> dict:
    rec = {"time_utc": datetime.now(timezone.utc).isoformat(), "level": level, "source": source, "message": message, **extra}
    p = resolve(cfg["ops"]["alerts_path"])
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
    return rec


def push_signal(cfg: dict, signal: dict) -> bool:
    """Placeholder for future signal notifications (e.g. Telegram). Disabled; NEVER places orders."""
    if not cfg["ops"]["signal_push"].get("enabled"):
        return False
    raise NotImplementedError("signal push not configured yet")
