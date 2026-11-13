#!/usr/bin/env python
"""CLI: full study (IS/OOS selection, comparisons, robustness, risk, Monte Carlo, lookahead check) -> reports/ + registry."""
import argparse
import json
import sys
import time
from pathlib import Path
import numpy as np
import pandas as pd
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from btc_confluence.core import load_config, resolve
from btc_confluence.core.logging_utils import get_logger
from btc_confluence.experiments.study import Study, MTFStudy, per_year_robustness, per_year_robustness_mtf, _strip
from btc_confluence.experiments.registry import _jsonable
from btc_confluence.risk import risk_report
from btc_confluence.evaluation import monte_carlo, lookahead_check
from btc_confluence.strategies import ConfluenceStrategy

log = get_logger("run_study")


def equity_daily(eq: pd.Series):
    d = eq.resample("1D").last().dropna()
    return [{"t": t.strftime("%Y-%m-%d"), "v": round(float(v), 2)} for t, v in d.items()]


def drawdown(eq: pd.Series):
    d = eq.resample("1D").last().dropna()
    dd = d / d.cummax() - 1
    return [{"t": t.strftime("%Y-%m-%d"), "v": round(float(v) * 100, 2)} for t, v in dd.items()]


def trade_windows(bars, trades, features, n=12, before=48, after=36):
    """Candlestick windows around sample trades (for the report page)."""
    out = []
    idx = bars.index
    sel = trades.iloc[np.linspace(0, len(trades) - 1, min(n, len(trades))).astype(int)] if len(trades) else trades
    for _, tr in sel.iterrows():
        i0 = idx.get_loc(tr["signal_time"])
        i1 = idx.get_loc(tr["exit_time"])
        a, b = max(0, i0 - before), min(len(idx), max(i1, i0) + after)
        if b - a > 240:  # keep long trades readable: resample to 15m
            w = bars.iloc[a:b].resample("15min").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        else:
            w = bars.iloc[a:b]
        det = json.loads(tr["detail"]) if isinstance(tr["detail"], str) else {}
        liq = [{"lo": round(x.lo, 1), "hi": round(x.hi, 1), "side": x.side} for x in features.liquidation[i0]][:12] if features.liquidation else []
        out.append({"signal_time": tr["signal_time"].isoformat(), "entry_time": tr["entry_time"].isoformat(),
                    "exit_time": tr["exit_time"].isoformat(), "entry": tr["entry"], "exit": tr["exit"],
                    "stop": tr["stop"], "tp": tr["take_profit"], "r": tr["r_multiple"], "reason": tr["exit_reason"],
                    "layers": tr["layers"], "confidence": tr["confidence"], "zone_lo": det.get("zone_lo"),
                    "zone_hi": det.get("zone_hi"), "labels": det.get("labels"), "sub_scores": det.get("sub_scores"),
                    "liq": liq,
                    "bars": [[t.isoformat()[:16], round(r.open, 1), round(r.high, 1), round(r.low, 1), round(r.close, 1)]
                             for t, r in w.iterrows()]})
    return out


def windowed_event_study(bars, events, cfg, a, b):
    from btc_confluence.evaluation import pattern_event_study
    m = np.asarray((bars.index >= a) & (bars.index < b))
    off = int(np.argmax(m))
    bw = bars[m]
    ev = events[(events["time"] >= a) & (events["time"] < b)].copy()
    ev.attrs = {"atr": list(np.asarray(events.attrs["atr"])[m]),
                "zone_touch_positions": [i - off for i in events.attrs["zone_touch_positions"] if m[i]]}
    return pattern_event_study(bw, ev, cfg)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=None)
    ap.add_argument("--skip-robustness", action="store_true")
    ap.add_argument("--design", default="mtf", choices=["mtf", "v1"], help="mtf = multi-timeframe (main); v1 = old 5m single-TF")
    ap.add_argument("--out-subdir", default=None, help="also copy outputs into reports/<subdir>/")
    a = ap.parse_args()
    cfg = load_config()
    t0 = time.time()
    study = MTFStudy(cfg, a.months) if a.design == "mtf" else Study(cfg, a.months)
    log.info("study window %s | IS end %s | end %s | bars %d", study.start, study.is_end, study.end, len(study.bars))
    res = study.run()
    fin = study.final
    bars_f = fin.get("bars", study.bars)
    strat_cls = type(fin["strategy"])
    tf_f = fin["cfg"]["mtf"]["entry_tf"] if a.design == "mtf" else cfg["data"]["interval"]
    is_tr = fin["is_"].trades
    if res["final"]["is"]["trades"] < cfg["split"]["min_is_trades_for_12m"] and (a.months or cfg["data"]["history_months"]) == 12:
        log.warning("IS trades %s < %s: rerun with --months 24", res["final"]["is"]["trades"], cfg["split"]["min_is_trades_for_12m"])
    out_dir = resolve(cfg["output"]["reports_dir"])
    out_dir.mkdir(exist_ok=True)
    sig = fin["signals"]
    sig = sig[(sig.index >= study.start) & (sig.index < study.end)].copy()
    sig["sample"] = np.where(sig.index < study.is_end, "IS", "OOS")
    sig.to_csv(out_dir / "signals.csv")
    trades = pd.concat([fin["is_"].trades.assign(sample="IS"), fin["oos"].trades.assign(sample="OOS")], ignore_index=True)
    trades.to_csv(out_dir / "trades.csv", index=False)

    # diagnostic: same signals, zero fees/slippage (is there any gross edge before costs?)
    from btc_confluence.backtest import run_backtest
    r0 = dict(fin["cfg"]["risk"], fee_rate=0.0, slippage_rate=0.0)
    cost_free = {"is": _strip(run_backtest(bars_f, fin["signals"], r0, study.start, study.is_end).meta["metrics"]),
                 "oos": _strip(run_backtest(bars_f, fin["signals"], r0, study.is_end, study.end).meta["metrics"])}
    st_tr = pd.concat([fin["is_"].trades, fin["oos"].trades])
    stop_pct = ((st_tr["entry"] - st_tr["stop"]).abs() / st_tr["entry"] * 100) if len(st_tr) else pd.Series(dtype=float)
    cost_diag = {"cost_free": cost_free, "stop_distance_pct_p10_p50_p90": [float(x) for x in np.percentile(stop_pct, [10, 50, 90])] if len(stop_pct) else None,
                 "round_trip_cost_pct": (cfg["risk"]["fee_rate"] + cfg["risk"]["slippage_rate"]) * 2 * 100}

    # risk + Monte Carlo
    risk = {"is": risk_report(fin["is_"].trades, fin["is_"].equity), "oos": risk_report(fin["oos"].trades, fin["oos"].equity)}
    mc = {}
    for k, r in (("is", fin["is_"]), ("oos", fin["oos"])):
        if len(r.trades) >= 5:
            m = monte_carlo(r.trades, cfg["risk"]["initial_capital"], n=1000, seed=42)
            mc[k] = {mode: {kk: vv for kk, vv in d.items() if kk not in ("final_returns", "max_drawdowns")} |
                     {"hist_final": np.histogram(d["final_returns"], bins=20)[0].tolist(),
                      "hist_edges": [round(x, 4) for x in np.histogram(d["final_returns"], bins=20)[1].tolist()]}
                     for mode, d in m.items()}

    # lookahead check on real data (prefix vs full) for the final config, on the last 25k bars of the study
    sl = bars_f.iloc[-25000:]
    oi = study.oi[study.oi.index >= sl.index[0] - pd.Timedelta(days=1)]
    cuts = [len(sl) - 9000, len(sl) - 4000, len(sl) - 1]
    cuts = [len(sl) - len(sl) // 3, len(sl) - len(sl) // 6, len(sl) - 1]
    la = lookahead_check(strat_cls(fin["cfg"]), sl, {"oi": oi, "timeframe": tf_f, "cfg": fin["cfg"]}, cuts)
    log.info("lookahead mismatches: %d", len(la))

    # duplicate check
    dup = {"duplicate_signal_times": int(sig.index.duplicated().sum()),
           "max_signals_per_bar": int(sig.groupby(level=0).size().max()) if len(sig) else 0}

    # equity curves for key variants (daily)
    curves = {}
    if a.design == "mtf":
        sel = fin["overrides"]
        variants = [("selected", sel)] + [(f"pivot {p}", {**sel, "confluence.pivot_config": p}) for p in ("A", "B", "A+B")] + \
                   [(f"entry {tf}", {**sel, "mtf.entry_tf": tf}) for tf in ("15m", "1h")] + \
                   [("levels 1d+4h" if len(lt) == 2 else "levels 1d+4h+1h", {**sel, "mtf.level_tfs": lt}) for lt in cfg["experiments_mtf"]["level_tf_sets"]] + \
                   [(f"preset {n} 15m", {**{k: v for k, v in sel.items() if k not in ("mtf.level_tfs", "mtf.direction_tf", "mtf.arbitration_tfs", "tiers.big.tfs")},
                                         "mtf.entry_tf": "15m", **pov}) for n, pov in (cfg.get("presets") or {}).items() if pov] + \
                   [("spec + blogger exits 15m", {**sel, "risk.partial_tp.enabled": True, "risk.breakeven.enabled": True})]
    else:
        variants = [("selected", fin["overrides"])] + [(f"{r['overrides']['confluence.pivot_config']}{'+liq' if r['overrides']['liquidation.enabled'] else ''}", r["overrides"]) for r in res["stage1"]]
    for label, ov in variants:
        if label in curves:
            continue
        row, c, st, f, s, ri, ro = study.evaluate(ov, "curve", keep=True)
        study.rows.pop(); study.n_combos -= 1
        full = pd.concat([ri.equity, ro.equity * (ri.equity.iloc[-1] / cfg["risk"]["initial_capital"])])
        curves[label] = {"is": equity_daily(ri.equity), "oos": equity_daily(ro.equity), "chained": equity_daily(full),
                         "dd": drawdown(full)}

    pattern_study, level_study = None, None
    if a.design == "mtf":
        try:
            ev = fin["strategy"].pattern_events(bars_f, {"oi": study.oi, "timeframe": tf_f, "cfg": fin["cfg"]}, fin["features"])
            pattern_study = {"is": windowed_event_study(bars_f, ev, fin["cfg"], study.start, study.is_end),
                             "oos": windowed_event_study(bars_f, ev, fin["cfg"], study.is_end, study.end),
                             "n_events_by_type": ev[(ev["time"] >= study.start) & (ev["time"] < study.end)]["type"].value_counts().to_dict()}
        except Exception as e:  # noqa
            log.exception("pattern event study failed: %s", e)
        try:
            from btc_confluence.evaluation import level_validation_study
            level_study = {"is": level_validation_study(bars_f, fin["features"], fin["cfg"], study.start, study.is_end),
                           "oos": level_validation_study(bars_f, fin["features"], fin["cfg"], study.is_end, study.end)}
        except Exception as e:  # noqa
            log.exception("level validation study failed: %s", e)
    ablation = None
    if a.design == "mtf":
        try:
            from btc_confluence.evaluation import ablation_study
            ab_aux = {"oi": study.oi, "timeframe": tf_f, "cfg": fin["cfg"]}
            ablation = {"is": ablation_study(bars_f, ab_aux, fin["cfg"], study.start, study.is_end, strat_cls),
                        "oos": ablation_study(bars_f, ab_aux, fin["cfg"], study.is_end, study.end, strat_cls)}
        except Exception as e:  # noqa
            log.exception("ablation study failed: %s", e)
    robustness = [] if a.skip_robustness else (per_year_robustness_mtf(cfg, res["selected_overrides"]) if a.design == "mtf" else per_year_robustness(cfg, fin["overrides"]))
    v1p = resolve(cfg["output"]["reports_dir"]) / ("v1_5m_24m" if study.months == 24 else "v1_5m_12m") / "study_results.json"
    v1_ref = None
    if a.design == "mtf" and v1p.exists():
        v1 = json.loads(v1p.read_text())
        v1_ref = {"window": v1["window"], "selected_overrides": v1["selected_overrides"], "n_combos": v1["n_combos"],
                  "final": {k: _strip(v) for k, v in v1["final"].items()}, "cost_diagnostic": v1.get("cost_diagnostic"),
                  "robustness_by_year": [{k: v for k, v in y.items() if k != "monthly_returns"} for y in v1.get("robustness_by_year", [])],
                  "variants": v1["all_variants"], "curve_selected": v1["curves"]["selected"]["chained"],
                  "liquidation_effect": v1.get("liquidation_effect")}
    gap = json.loads(resolve(cfg["data"]["gap_report_path"]).read_text())
    for k in ("klines_1m", "klines_5m"):
        gap.get(k, {}).pop("gaps", None)
    result = {
        "generated_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "window": {"start": study.start.isoformat(), "is_end": study.is_end.isoformat(), "end": study.end.isoformat(),
                   "months": study.months, "bars_loaded": len(study.bars)},
        "pattern_event_study": pattern_study, "ablation": ablation, "level_method": res.get("level_step"), "level_validation": level_study,
        "design": a.design, "entry_tf": tf_f, "v1_reference": v1_ref,
        "data": gap, "selected_overrides": res["selected_overrides"], "n_combos": res["n_combos"],
        "all_variants": [{"stage": r["stage"], "overrides": r["overrides"], "is": _strip(r["is"]), "oos": _strip(r["oos"]),
                          "n_signals": r["n_signals_window"]} for r in study.rows],
        "final": {"is": res["final"]["is"], "oos": res["final"]["oos"]},
        "risk": risk, "monte_carlo": mc, "cost_diagnostic": cost_diag, "lookahead_mismatches": la, "duplicates": dup,
        "curves": curves, "robustness_by_year": robustness,
        "trade_windows": trade_windows(bars_f, trades, fin["features"]),
        "trades": trades.drop(columns=["detail"]).to_dict("records"),
        "runtime_s": round(time.time() - t0, 1),
    }
    result = _jsonable(result)
    (out_dir / "study_results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    run_id = study.registry.save_run(f"study_{a.design}_{study.months}m", fin["cfg"],
                                     {"summary": _strip(res["final"]["is"]) | {"oos_" + k: v for k, v in _strip(res["final"]["oos"]).items()},
                                      "selected_overrides": res["selected_overrides"], "n_combos": res["n_combos"]},
                                     overrides=fin["overrides"], tags=["main_study"],
                                     artifacts={"signals.csv": sig, "trades.csv": trades, "study_results.json": str(out_dir / "study_results.json")})
    for r in study.rows:
        study.registry.save_run("variant", {}, {"summary": _strip(r["is"]) | {"oos_" + k: v for k, v in _strip(r["oos"]).items()}},
                                overrides=r["overrides"], tags=["grid", r["stage"], "parent:" + run_id])
    if a.out_subdir:
        import shutil
        d = out_dir / a.out_subdir
        d.mkdir(exist_ok=True)
        for fn in ("study_results.json", "signals.csv", "trades.csv"):
            shutil.copy(out_dir / fn, d / fn)
    log.info("done in %.0fs; run_id=%s", time.time() - t0, run_id)


if __name__ == "__main__":
    main()
