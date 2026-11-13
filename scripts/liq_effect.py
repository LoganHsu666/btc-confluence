#!/usr/bin/env python
"""CLI: isolate the effect of the estimated-liquidation layer for the IS-selected config (reporting only; no selection).

Why: with an R-multiple take-profit the liquidation layer only changes the confidence score (no score threshold exists
in the spec), so trades are identical with/without it. Its trade-level effect appears only with next_zone TP.
Appends results to reports/study_results.json['liquidation_effect'].
"""
import json
import sys
from pathlib import Path
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core import load_config, override, resolve
from btc_confluence.experiments.study import Study, _strip

if __name__ == "__main__":
    cfg = load_config()
    p = resolve(cfg["output"]["reports_dir"]) / "study_results.json"
    r = json.loads(p.read_text())
    sel = dict(r["selected_overrides"])
    study = Study(cfg, r["window"]["months"])
    out = []
    for tp in ({"risk.take_profit": "r_multiple", "risk.tp_r": 2.0}, {"risk.take_profit": "next_zone"}):
        for en in (False, True):
            ov = {**sel, **tp, "liquidation.enabled": en}
            row, c, st, f, sig, ri, ro = study.evaluate(ov, "liq_effect", keep=True)
            w = sig[(sig.index >= study.start) & (sig.index < study.end)]
            out.append({"take_profit": tp["risk.take_profit"], "liquidation": en, "is": _strip(row["is"]), "oos": _strip(row["oos"]),
                        "signals_with_liq_layer": int(w["layers"].str.contains("liquidation").sum()), "signals": int(len(w))})
            if en and tp["risk.take_profit"] == "r_multiple":
                tr = pd.concat([ri.trades, ro.trades])
                has = tr["layers"].str.contains("liquidation")
                bucket = {k: {"trades": int(len(g)), "win_rate": float((g.pnl > 0).mean()) if len(g) else None,
                              "avg_r": float(g.r_multiple.mean()) if len(g) else None}
                          for k, g in (("with_liq", tr[has]), ("without_liq", tr[~has]))}
    r["liquidation_effect"] = {"rows": out, "bucket_with_vs_without_liq_layer": bucket,
                               "note": "R 倍数止盈时清算层只改变置信度分数（规格未设置分数门槛），交易完全相同；只有“下一个共振区”止盈时它才作为止盈候选改变交易。"}
    p.write_text(json.dumps(r, ensure_ascii=False, indent=1, default=str))
    print(json.dumps(r["liquidation_effect"], ensure_ascii=False, indent=1)[:3000])
