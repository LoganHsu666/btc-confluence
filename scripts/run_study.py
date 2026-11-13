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
from btc_confluence.experiments.study import Study, per_year_robustness, _strip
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=None)
    ap.add_argument("--skip-robustness", action="store_true")
    a = ap.parse_args()
    cfg = load_config()
    t0 = time.time()
    study = Study(cfg, a.months)
    log.info("study window %s | IS end %s | end %s | bars %d", study.start, study.is_end, study.end, len(study.bars))
    res = study.run()
    fin = study.final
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
    cost_free = {"is": _strip(run_backtest(study.bars, fin["signals"], r0, study.start, study.is_end).meta["metrics"]),
                 "oos": _strip(run_backtest(study.bars, fin["signals"], r0, study.is_end, study.end).meta["metrics"])}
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
    sl = study.bars.iloc[-25000:]
    oi = study.oi[study.oi.index >= sl.index[0] - pd.Timedelta(days=1)]
    cuts = [len(sl) - 9000, len(sl) - 4000, len(sl) - 1]
    la = lookahead_check(ConfluenceStrategy(fin["cfg"]), sl, {"oi": oi, "timeframe": cfg["data"]["interval"], "cfg": fin["cfg"]}, cuts)
    log.info("lookahead mismatches: %d", len(la))

    # duplicate check
    dup = {"duplicate_signal_times": int(sig.index.duplicated().sum()),
           "max_signals_per_bar": int(sig.groupby(level=0).size().max()) if len(sig) else 0}

    # equity curves for key variants (daily)
    curves = {}
    for label, ov in [("selected", fin["overrides"])] + [(f"{r['overrides']['confluence.pivot_config']}{'+liq' if r['overrides']['liquidation.enabled'] else ''}", r["overrides"]) for r in res["stage1"]]:
        if label in curves:
            continue
        row, c, st, f, s, ri, ro = study.evaluate(ov, "curve", keep=True)
        study.rows.pop(); study.n_combos -= 1
        full = pd.concat([ri.equity, ro.equity * (ri.equity.iloc[-1] / cfg["risk"]["initial_capital"])])
        curves[label] = {"is": equity_daily(ri.equity), "oos": equity_daily(ro.equity), "chained": equity_daily(full),
                         "dd": drawdown(full)}

    robustness = [] if a.skip_robustness else per_year_robustness(cfg, fin["overrides"])
    gap = json.loads(resolve(cfg["data"]["gap_report_path"]).read_text())
    for k in ("klines_1m", "klines_5m"):
        gap.get(k, {}).pop("gaps", None)
    result = {
        "generated_utc": pd.Timestamp.now(tz="UTC").isoformat(),
        "window": {"start": study.start.isoformat(), "is_end": study.is_end.isoformat(), "end": study.end.isoformat(),
                   "months": study.months, "bars_loaded": len(study.bars)},
        "data": gap, "selected_overrides": res["selected_overrides"], "n_combos": res["n_combos"],
        "all_variants": [{"stage": r["stage"], "overrides": r["overrides"], "is": _strip(r["is"]), "oos": _strip(r["oos"]),
                          "n_signals": r["n_signals_window"]} for r in study.rows],
        "final": {"is": res["final"]["is"], "oos": res["final"]["oos"]},
        "risk": risk, "monte_carlo": mc, "cost_diagnostic": cost_diag, "lookahead_mismatches": la, "duplicates": dup,
        "curves": curves, "robustness_by_year": robustness,
        "trade_windows": trade_windows(study.bars, trades, fin["features"]),
        "trades": trades.drop(columns=["detail"]).to_dict("records"),
        "runtime_s": round(time.time() - t0, 1),
    }
    result = _jsonable(result)
    (out_dir / "study_results.json").write_text(json.dumps(result, ensure_ascii=False, indent=1, default=str))
    run_id = study.registry.save_run("study_" + str(study.months) + "m", fin["cfg"],
                                     {"summary": _strip(res["final"]["is"]) | {"oos_" + k: v for k, v in _strip(res["final"]["oos"]).items()},
                                      "selected_overrides": res["selected_overrides"], "n_combos": res["n_combos"]},
                                     overrides=fin["overrides"], tags=["main_study"],
                                     artifacts={"signals.csv": sig, "trades.csv": trades, "study_results.json": str(out_dir / "study_results.json")})
    for r in study.rows:
        study.registry.save_run("variant", {}, {"summary": _strip(r["is"]) | {"oos_" + k: v for k, v in _strip(r["oos"]).items()}},
                                overrides=r["overrides"], tags=["grid", r["stage"], "parent:" + run_id])
    log.info("done in %.0fs; run_id=%s", time.time() - t0, run_id)


if __name__ == "__main__":
    main()
