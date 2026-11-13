import numpy as np, pandas as pd
from btc_confluence.evaluation.overfit import deflated_sharpe, reality_check, pick_with_simplicity, complexity, bonferroni, walk_forward


def test_dsr_penalises_many_trials():
    rng = np.random.default_rng(0); x = rng.normal(0.001, 0.01, 500)
    trial = rng.normal(0, 0.05, 200)
    a = deflated_sharpe(x, 2, trial)["dsr"]; b = deflated_sharpe(x, 200, trial)["dsr"]
    assert 0 <= b < a <= 1


def test_reality_check_noise_not_significant_and_signal_is():
    rng = np.random.default_rng(1)
    noise = pd.DataFrame(rng.normal(0, 0.01, (400, 30)))
    assert reality_check(noise, n_boot=300)["p_value"] > 0.05
    sig = noise.copy(); sig[0] += 0.004
    assert reality_check(sig, n_boot=300)["p_value"] < 0.05


def test_simplicity_tiebreak():
    rows = [{"is": {"avg_r": 0.30, "trades": 50}, "complexity": 9, "n": "big"},
            {"is": {"avg_r": 0.29, "trades": 50}, "complexity": 4, "n": "small"},
            {"is": {"avg_r": 0.10, "trades": 50}, "complexity": 1, "n": "tiny"}]
    best, info = pick_with_simplicity(rows, "avg_r", 20, tol_abs=0.02)
    assert best["n"] == "small" and info["simpler_chosen"]
    best, _ = pick_with_simplicity(rows, "avg_r", 20)
    assert best["n"] == "big"


def test_complexity_monotone():
    base = {"confluence": {"core_layers": ["swing_pivot"], "min_core_hits": 1}, "timing": {"mode": "kdj"}}
    more = {"confluence": {"core_layers": ["swing_pivot", "vegas"], "min_core_hits": 2}, "timing": {"mode": "kdj_or_patterns"}}
    assert complexity(more) > complexity(base)
    assert bonferroni(100)["z_required"] > bonferroni(1)["z_required"]


class _R:
    def __init__(self, eq, m): self.equity, self.meta = eq, {"metrics": m}


def test_walk_forward_selects_on_train_only():
    idx = pd.date_range("2022-01-01", "2024-01-01", freq="1D", tz="UTC")
    # candidate "a" good only in first half, "b" good only later: train-only selection must lag
    def bt(bars, sig, risk, a, b):
        good = (sig == "a" and b <= pd.Timestamp("2023-01-01", tz="UTC")) or (sig == "b" and a >= pd.Timestamp("2023-01-01", tz="UTC"))
        e = pd.Series(10000.0, index=idx[(idx >= a) & (idx < b)])
        return _R(e, {"trades": 30, "avg_r": 0.5 if good else -0.5, "total_r": 15 if good else -15, "win_rate": 0.5,
                      "total_return": 0.0, "max_drawdown": 0.0})
    cands = [{"name": "a", "overrides": {}, "complexity": 1}, {"name": "b", "overrides": {}, "complexity": 1}]
    out = walk_forward(cands, lambda c: (None, c["name"], None), bt, idx[0], idx[-1], 6, 3, min_trades=1)
    assert out["n_folds"] >= 5 and out["folds"][0]["chosen"] == "a"
