"""防过拟合 / 多重检验工具（GrokBot）。

- complexity(cfg)            ：配置复杂度（启用的层/触发/周期/过滤器个数），用于“表现接近时选更简单的”。
- pick_with_simplicity(...)  ：样本内选择；在最优指标的容忍带内取复杂度最低者。
- deflated_sharpe(...)       ：Bailey & López de Prado 的 Deflated Sharpe Ratio（按试验次数和试验间夏普方差折减）。
- reality_check(...)         ：White's Reality Check（平稳自助法，检验“最好的那个变体”是否显著优于 0 收益基准）。
- walk_forward(...)          ：滚动前推（每折只用训练窗选择，测试窗报告，测试窗首尾相接）。
全部输入/输出可 JSON 序列化；只读，不修改策略。
"""
from __future__ import annotations
import math
import numpy as np
import pandas as pd

# ---------------------------------------------------------------- complexity / selection

def complexity(cfg: dict) -> int:
    c = 0
    c += len(cfg.get("confluence", {}).get("core_layers", []) or [])
    c += int(cfg.get("confluence", {}).get("min_core_hits", 0) or 0)
    c += len(cfg.get("mtf", {}).get("level_tfs", []) or [])
    c += int(bool(cfg.get("liquidation", {}).get("enabled")))
    c += {"A": 1, "B": 1, "A+B": 2}.get(cfg.get("confluence", {}).get("pivot_config"), 1)
    mode = cfg.get("timing", {}).get("mode", "kdj")
    c += {"kdj": 1, "spring": 1, "retest": 1, "kdj_or_patterns": 3, "kdj_and_pattern": 2, "small_structure": 1,
          "kdj_or_small": 2, "blogger": 4}.get(mode, 2)
    dr = str(cfg.get("mtf", {}).get("direction_rule", ""))
    c += 1 + dr.count("_or_") + dr.count("_and_")
    c += len(cfg.get("mtf", {}).get("arbitration_tfs", []) or [])
    b = cfg.get("blogger", {})
    if b.get("enabled"):
        c += sum(int(bool(b.get(k, {}).get("enabled"))) for k in ("range_trading", "failed_breakout_veto", "funding_filter"))
    r = cfg.get("risk", {})
    c += int(bool(r.get("partial_tp", {}).get("enabled"))) + int(bool(r.get("breakeven", {}).get("enabled")))
    c += int(r.get("stop_mode", "zone") != "zone") + int(r.get("take_profit") in ("next_zone", "fib_extension"))
    return int(c)


def pick_with_simplicity(rows, metric, min_trades, tol_abs=0.0, tol_rel=0.0, cfg_of=None):
    """rows: [{'is': metrics, 'overrides':..., 'complexity': int}]. Returns (best_row, info)."""
    ok = [r for r in rows if (r["is"].get("trades") or 0) >= min_trades] or list(rows)
    val = lambda r: r["is"].get(metric) if r["is"].get(metric) is not None else -1e9
    top = max(ok, key=val)
    tv = val(top)
    band = max(tol_abs, abs(tv) * tol_rel)
    near = [r for r in ok if val(r) >= tv - band]
    chosen = min(near, key=lambda r: (r.get("complexity", 0), -val(r)))
    return chosen, {"metric": metric, "best_is": tv, "tolerance": band, "n_near": len(near),
                    "chosen_is": val(chosen), "chosen_complexity": chosen.get("complexity"),
                    "best_complexity": top.get("complexity"), "simpler_chosen": chosen is not top}

# ---------------------------------------------------------------- daily returns

def daily_returns(equity: pd.Series) -> pd.Series:
    if equity is None or len(equity) < 2:
        return pd.Series(dtype=float)
    d = equity.resample("1D").last().ffill()
    return d.pct_change().dropna()


def sharpe(x, periods=365):
    x = np.asarray(x, float)
    if len(x) < 3 or np.std(x, ddof=1) == 0:
        return 0.0
    return float(np.mean(x) / np.std(x, ddof=1))  # per-period (not annualised) — DSR uses per-period SR

# ---------------------------------------------------------------- deflated Sharpe

def _norm_cdf(z):
    return 0.5 * (1 + math.erf(z / math.sqrt(2)))


def _norm_ppf(p):
    # Acklam approximation
    a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00]
    b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01]
    c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00]
    d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00]
    p = min(max(p, 1e-12), 1 - 1e-12)
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p)); return (((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    if p > 1 - 0.02425:
        q = math.sqrt(-2 * math.log(1 - p)); return -(((((c[0]*q+c[1])*q+c[2])*q+c[3])*q+c[4])*q+c[5]) / ((((d[0]*q+d[1])*q+d[2])*q+d[3])*q+1)
    q = p - 0.5; r = q*q
    return (((((a[0]*r+a[1])*r+a[2])*r+a[3])*r+a[4])*r+a[5])*q / (((((b[0]*r+b[1])*r+b[2])*r+b[3])*r+b[4])*r+1)


def deflated_sharpe(returns, n_trials: int, trial_sharpes) -> dict:
    """Probability that the true SR > expected max SR of n_trials skill-less strategies (per-period SR)."""
    x = np.asarray(returns, float)
    T = len(x)
    if T < 10:
        return {"dsr": None, "sr": None, "sr0": None, "T": T, "n_trials": n_trials}
    sr = sharpe(x)
    s = pd.Series(x)
    g3, g4 = float(s.skew()), float(s.kurt()) + 3.0
    v = float(np.var(np.asarray(trial_sharpes, float), ddof=1)) if len(trial_sharpes) > 1 else 0.0
    e = 0.5772156649
    N = max(int(n_trials), 2)
    sr0 = math.sqrt(max(v, 0.0)) * ((1 - e) * _norm_ppf(1 - 1 / N) + e * _norm_ppf(1 - 1 / (N * math.e)))
    den = math.sqrt(max(1e-12, 1 - g3 * sr + (g4 - 1) / 4 * sr * sr))
    z = (sr - sr0) * math.sqrt(T - 1) / den
    return {"dsr": _norm_cdf(z), "sr": sr, "sr_annual": sr * math.sqrt(365), "sr0": sr0, "T": T, "n_trials": N,
            "skew": g3, "kurtosis": g4, "trial_sr_var": v}

# ---------------------------------------------------------------- White's reality check

def _stationary_idx(T, mean_block, rng):
    idx = np.empty(T, dtype=int)
    p = 1.0 / mean_block
    idx[0] = rng.integers(T)
    for t in range(1, T):
        idx[t] = rng.integers(T) if rng.random() < p else (idx[t - 1] + 1) % T
    return idx


def reality_check(ret_matrix: pd.DataFrame, n_boot: int = 1000, mean_block: int = 10, seed: int = 7) -> dict:
    """ret_matrix: columns = variants, rows = aligned daily returns (IS). H0: best variant has mean <= 0 (benchmark = cash)."""
    X = ret_matrix.fillna(0.0).to_numpy(float)
    T, K = X.shape
    if T < 20 or K == 0:
        return {"p_value": None, "n_variants": K, "T": T}
    mu = X.mean(axis=0)
    stat = math.sqrt(T) * mu.max()
    rng = np.random.default_rng(seed)
    cnt = 0
    for _ in range(n_boot):
        idx = _stationary_idx(T, mean_block, rng)
        mb = X[idx].mean(axis=0)
        if math.sqrt(T) * (mb - mu).max() >= stat:
            cnt += 1
    return {"p_value": cnt / n_boot, "n_variants": K, "T": T, "best_variant": str(ret_matrix.columns[int(mu.argmax())]),
            "best_mean_daily": float(mu.max()), "n_boot": n_boot, "mean_block": mean_block}

# ---------------------------------------------------------------- walk-forward

def walk_forward(candidates: list[dict], signal_fn, backtest_fn, start, end, train_months=12, test_months=3,
                 metric="avg_r", min_trades=10, tol_abs=0.0, tol_rel=0.0, initial_capital=10000.0) -> dict:
    """candidates: [{'name','overrides','complexity'}]; signal_fn(c) -> (bars, signals, risk_cfg) over [start-warmup, end];
    backtest_fn(bars, sig, risk, a, b) -> result with .equity/.meta['metrics'].
    Signals are computed ONCE per candidate (strategies are point-in-time), then each fold selects on its train window only."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    pre = {}
    for c in candidates:
        try:
            pre[c["name"]] = signal_fn(c)
        except Exception as e:  # noqa
            pre[c["name"]] = e
    folds, chained, eq_scale = [], [], 1.0
    t0 = start
    while True:
        tr_a, tr_b = t0, t0 + pd.DateOffset(months=train_months)
        te_b = min(tr_b + pd.DateOffset(months=test_months), end)
        if tr_b >= end or te_b <= tr_b:
            break
        rows = []
        for c in candidates:
            p = pre[c["name"]]
            if isinstance(p, Exception):
                continue
            bars, sig, risk = p
            m = backtest_fn(bars, sig, risk, tr_a, tr_b).meta["metrics"]
            rows.append({"name": c["name"], "is": m, "complexity": c.get("complexity", 0)})
        if not rows:
            break
        best, info = pick_with_simplicity(rows, metric, min_trades, tol_abs, tol_rel)
        bars, sig, risk = pre[best["name"]]
        rt = backtest_fn(bars, sig, risk, tr_b, te_b)
        mt = rt.meta["metrics"]
        folds.append({"train": [tr_a.isoformat()[:10], tr_b.isoformat()[:10]], "test": [tr_b.isoformat()[:10], te_b.isoformat()[:10]],
                      "chosen": best["name"], "train_metric": info["chosen_is"], "simpler_chosen": info["simpler_chosen"],
                      "test": {k: mt.get(k) for k in ("trades", "win_rate", "avg_r", "total_r", "total_return", "max_drawdown")},
                      "test_window": [tr_b.isoformat()[:10], te_b.isoformat()[:10]]})
        if len(rt.equity):
            e = rt.equity / initial_capital * eq_scale
            chained.append(e)
            eq_scale = float(e.iloc[-1])
        t0 = t0 + pd.DateOffset(months=test_months)
    tot_tr = sum(f["test"]["trades"] or 0 for f in folds)
    tot_r = sum(f["test"]["total_r"] or 0 for f in folds)
    curve = pd.concat(chained) if chained else pd.Series(dtype=float)
    dd = (curve / curve.cummax() - 1).min() if len(curve) else None
    return {"folds": folds, "n_folds": len(folds), "n_candidates": len(candidates), "train_months": train_months,
            "test_months": test_months, "metric": metric,
            "oos_total_trades": tot_tr, "oos_total_r": tot_r, "oos_avg_r": (tot_r / tot_tr) if tot_tr else None,
            "oos_total_return": (eq_scale - 1.0) if folds else None, "oos_max_drawdown": float(-dd) if dd is not None else None,
            "pct_folds_positive": (sum(1 for f in folds if (f["test"]["total_r"] or 0) > 0) / len(folds)) if folds else None,
            "curve": [{"t": t.strftime("%Y-%m-%d"), "v": round(float(v) * initial_capital, 2)}
                      for t, v in curve.resample("1D").last().dropna().items()] if len(curve) else []}


def bonferroni(n_tests: int, alpha: float = 0.05) -> dict:
    z = _norm_ppf(1 - alpha / max(n_tests, 1) / 2)
    return {"n_tests": n_tests, "alpha": alpha, "per_test_alpha": alpha / max(n_tests, 1), "z_required": z}
