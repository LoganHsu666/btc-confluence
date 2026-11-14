#!/usr/bin/env python
"""CLI: single backtest with any timeframe / date range / overrides; result saved to the experiments registry.

  .venv/bin/python scripts/run_backtest.py --timeframe 15m --start 2024-01-01 --end 2025-01-01 \
      --set confluence.pivot_config=A --set risk.tp_r=1.5
"""
import argparse
import json
import sys
from pathlib import Path
import pandas as pd
import yaml
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core import load_config, override, resolve
from btc_confluence.core.config import ROOT
from btc_confluence.data_store.store import load_bars, load_oi_metrics
from btc_confluence.strategies import ConfluenceStrategy, FalseBreakdownReclaimStrategy
from btc_confluence.backtest import run_backtest
from btc_confluence.risk import risk_report
from btc_confluence.experiments import ExperimentRegistry

STRATEGIES = {"confluence": ConfluenceStrategy, "false_breakdown_reclaim": FalseBreakdownReclaimStrategy}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--strategy", default="confluence", choices=list(STRATEGIES))
    ap.add_argument("--timeframe", default=None, help="15m (default from config), 1h, 4h, 1d")
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--set", action="append", default=[], help="dotted.key=value (YAML-parsed)")
    a = ap.parse_args()
    cfg = load_config()
    ov = {k: yaml.safe_load(v) for k, v in (s.split("=", 1) for s in a.set)}
    tf = a.timeframe or cfg["data"]["interval"]
    cfg = override(cfg, ov)
    start, end = pd.Timestamp(a.start, tz="UTC"), pd.Timestamp(a.end, tz="UTC")
    warm = pd.Timedelta(days=cfg["data"]["warmup_days"]) * (1 if tf in ("1m", "5m") else 4)
    bars = load_bars(cfg, tf, start - warm, end)
    if a.strategy == 'false_breakdown_reclaim':
        cfg['false_breakdown_reclaim'].update(entry_tf=tf,
            level_tfs=['1d', '4h', '1h'] if tf == '15m' else ['1d', '4h'],
            direction_tf='1d' if tf == '4h' else '4h')
    oi = load_oi_metrics(cfg)
    oi = oi[(oi.index >= start - warm - pd.Timedelta(days=1)) & (oi.index < end)]
    st = STRATEGIES[a.strategy](cfg)
    sig = st.generate_signals(bars, {"oi": oi, "timeframe": tf, "cfg": cfg})
    funding_path = resolve(cfg['data']['funding_path'])
    funding = pd.read_parquet(funding_path).funding_rate if funding_path.exists() else None
    if funding is None:
        print('WARNING: funding data absent; results omit funding', file=sys.stderr)
    res = run_backtest(bars, sig, cfg["risk"], start, end, intrabar_bars=load_bars(cfg, "1m", start, end),
                       bar_timeframe=tf, funding_rates=funding)
    m = res.meta["metrics"]
    rr = risk_report(res.trades, res.equity)
    reg = ExperimentRegistry(resolve(cfg["experiments_registry"]["root"]), ROOT)
    rid = reg.save_run(f"bt_{a.strategy}_{tf}", cfg, {"summary": m, "risk": rr}, overrides={"timeframe": tf, **ov},
                       artifacts={"trades.csv": res.trades, "signals.csv": sig, "equity.csv": res.equity})
    print(json.dumps({"run_id": rid, **{k: v for k, v in m.items() if k != "monthly_returns"}, "risk": rr}, indent=1, default=str))
