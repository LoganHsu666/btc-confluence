"""Run logging (GrokBot): every script logs to logs/<name>_<UTCdate>.log and stdout."""
from __future__ import annotations
import logging
import sys
from datetime import datetime, timezone
from .config import ROOT


def get_logger(name: str) -> logging.Logger:
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)sZ %(levelname)s %(name)s: %(message)s")
    fmt.converter = __import__("time").gmtime
    fh = logging.FileHandler(logs / f"{name}_{datetime.now(timezone.utc):%Y%m%d}.log", encoding="utf-8")
    fh.setFormatter(fmt)
    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    logger.addHandler(fh)
    logger.addHandler(sh)
    return logger
