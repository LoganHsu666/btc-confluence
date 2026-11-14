"""Main study pipeline (GrokBot orchestration over Codex's strategy/backtest/evaluation modules).

Protocol (never tune on OOS):
  stage 1  pivot_config {A,B,A+B} x liquidation {off,on}               -> pick best by IS selection metric
  stage 2  divergence validity {24,48,96} x KDJ window {0,6,12} x min_core_hits {2,3}  (on stage-1 winner)
  stage 3  one-at-a-time: direction_rule (3), long_tf (3), take_profit (3)  (greedy, each on the running best)
  sizing   risk_pct vs full: same signals; chosen by IS return / max drawdown
OOS metrics are computed for every variant for REPORTING ONLY; selection uses IS only. Robustness: the final
IS-selected config is run per calendar year on the full history (no tuning). Everything is saved to the registry.
"""
from __future__ import annotations
import json
import time
from copy import deepcopy
import numpy as np
import pandas as pd
from ..core.config import override, resolve, ROOT
from ..core.logging_utils import get_logger
from ..data_store.store import load_bars, load_oi_metrics, study_window
from ..strategies import ConfluenceStrategy
from ..backtest import run_backtest
from ..risk import risk_report
from ..evaluation import monte_carlo, lookahead_check
from .registry import ExperimentRegistry, _jsonable

log = get_logger("study")


def _strip(m: dict) -> dict:
    return {k: v for k, v in m.items() if k != "monthly_returns"}


class Study:
    def __init__(self, cfg: dict, months: int | None = None):
        self.cfg = cfg
        self.months = months or cfg["data"]["history_months"]
        self.start, self.is_end, self.end = study_window(cfg, self.months)
        self.intrabar_bars = load_bars(cfg, "1m", self.start, self.end)
        warm = pd.Timedelta(days=cfg["data"]["warmup_days"])
        self.bars = load_bars(cfg, cfg["data"]["interval"], self.start - warm, self.end)
        oi = load_oi_metrics(cfg)
        self.oi = oi[(oi.index >= self.start - warm - pd.Timedelta(days=1)) & (oi.index < self.end)]
        self.aux = {"oi": self.oi, "timeframe": cfg["data"]["interval"], "cfg": cfg}
        self.cache: dict = {}
        self.rows: list[dict] = []
        self.registry = ExperimentRegistry(resolve(cfg["experiments_registry"]["root"]), ROOT)
        self.n_combos = 0

    # ---- one variant -------------------------------------------------------------------------
    def evaluate(self, overrides: dict, stage: str, keep=False):
        cfg = override(self.cfg, overrides)
        st = ConfluenceStrategy(cfg)
        key = st.features_key(cfg)
        if key not in self.cache:
            t = time.time()
            self.cache[key] = st.precompute(self.bars, self.aux)
            log.info("precompute %s %.1fs", {k: v for k, v in overrides.items()}, time.time() - t)
        f = self.cache[key]
        sig = st.generate_signals(self.bars, self.aux, features=f)
        res_is = run_backtest(self.bars, sig, cfg["risk"], self.start, self.is_end, intrabar_bars=self.intrabar_bars, bar_timeframe=cfg["data"]["interval"])
        res_oos = run_backtest(self.bars, sig, cfg["risk"], self.is_end, self.end, intrabar_bars=self.intrabar_bars, bar_timeframe=cfg["data"]["interval"])
        self.n_combos += 1
        row = {"stage": stage, "overrides": overrides, "is": res_is.meta["metrics"], "oos": res_oos.meta["metrics"],
               "n_signals_window": int(((sig.index >= self.start) & (sig.index < self.end)).sum())}
        self.rows.append(row)
        log.info("[%s] %s IS trades=%s totR=%.1f ret=%.3f | OOS trades=%s totR=%.1f ret=%.3f", stage, overrides,
                 row["is"]["trades"], row["is"]["total_r"], row["is"]["total_return"], row["oos"]["trades"],
                 row["oos"]["total_r"], row["oos"]["total_return"])
        if keep:
            return row, cfg, st, f, sig, res_is, res_oos
        return row

    def _best(self, rows, metric):
        mt = self.cfg["experiments"]["min_is_trades"]
        ok = [r for r in rows if r["is"]["trades"] >= mt] or rows
        return max(ok, key=lambda r: (r["is"][metric] if r["is"][metric] is not None else -1e9))

    # ---- protocol ----------------------------------------------------------------------------
    def run(self) -> dict:
        ex = self.cfg["experiments"]
        metric = ex["selection_metric"]
        s1 = [self.evaluate({"confluence.pivot_config": p, "liquidation.enabled": l}, "1_pivot_liq")
              for p in ex["pivot_configs"] for l in ex["liquidation"]]
        best = dict(self._best(s1, metric)["overrides"])
        s2 = []
        for v in ex["divergence_validity_bars"]:
            for k in ex["kdj_window_bars"]:
                for h in ex["min_core_hits"]:
                    s2.append(self.evaluate({**best, "indicators.divergence.validity_bars": v,
                                             "signals.kdj_window_bars": k, "confluence.min_core_hits": h}, "2_signal_grid"))
        best = dict(self._best(s2, metric)["overrides"])
        oat = {}
        for name, key, values in [("direction_rule", "signals.direction_rule", ex["direction_rule"]),
                                  ("long_tf", "timeframes.long_tf", ex["long_tf"])]:
            rows = [self.evaluate({**best, key: v}, f"3_{name}") for v in values]
            oat[name] = rows
            best = dict(self._best(rows, metric)["overrides"])
        rows = []
        for tp in ex["take_profit"]:
            o = {**best, **{f"risk.{k}": v for k, v in tp.items()}}
            rows.append(self.evaluate(o, "3_take_profit"))
        oat["take_profit"] = rows
        best = dict(self._best(rows, metric)["overrides"])
        # sizing: same signals -> judge by IS return / maxDD (Calmar-like)
        srows = [self.evaluate({**best, "risk.sizing": s}, "4_sizing") for s in ex["sizing"]]

        def calmar(r):
            m = r["is"]
            return (m["total_return"] or 0) / max(m["max_drawdown"] or 1e-9, 1e-9)
        best = dict(max(srows, key=calmar)["overrides"])
        final_row, cfg, st, f, sig, r_is, r_oos = self.evaluate(best, "final", keep=True)
        self.final = dict(cfg=cfg, strategy=st, features=f, signals=sig, is_=r_is, oos=r_oos, overrides=best)
        return {"stage1": s1, "stage2": s2, "oat": oat, "sizing": srows, "final": final_row,
                "selected_overrides": best, "n_combos": self.n_combos}


def per_year_robustness(cfg: dict, overrides: dict, years: list[int] | None = None) -> list[dict]:
    """Fixed (IS-selected) params, each calendar year separately with warmup. Reporting only — no tuning."""
    c = override(cfg, overrides)
    first = pd.Timestamp(cfg["data"]["history_start_utc"]).year
    last = pd.Timestamp(cfg["data"]["end_utc"]).year
    years = years or list(range(first, last + 1))
    oi_all = load_oi_metrics(cfg)
    out = []
    for y in years:
        ys = pd.Timestamp(year=y, month=1, day=1, tz="UTC")
        ye = min(pd.Timestamp(year=y + 1, month=1, day=1, tz="UTC"), pd.Timestamp(cfg["data"]["end_utc"]))
        bars = load_bars(c, c["data"]["interval"], ys - pd.Timedelta(days=c["data"]["warmup_days"]), ye)
        if len(bars) < 5000:
            continue
        oi = oi_all[(oi_all.index >= ys - pd.Timedelta(days=c["data"]["warmup_days"] + 1)) & (oi_all.index < ye)]
        st = ConfluenceStrategy(c)
        t = time.time()
        sig = st.generate_signals(bars, {"oi": oi, "timeframe": c["data"]["interval"], "cfg": c})
        res = run_backtest(bars, sig, c["risk"], max(ys, bars.index[0]), ye, intrabar_bars=load_bars(c, "1m", ys, ye), bar_timeframe=c["data"]["interval"])
        m = res.meta["metrics"]
        start_px, end_px = float(bars.loc[bars.index >= ys, "close"].iloc[0]), float(bars["close"].iloc[-1])
        out.append({"year": y, "from": max(ys, bars.index[0]).isoformat(), "to": ye.isoformat(),
                    "oi_available": bool(len(oi)), "btc_buy_hold": end_px / start_px - 1, **_strip(m),
                    "monthly_returns": m["monthly_returns"]})
        log.info("year %s: trades=%s ret=%.3f dd=%.3f (%.0fs)", y, m["trades"], m["total_return"], m["max_drawdown"], time.time() - t)
    return out


# ================================ MTF study ================================
class MTFStudy(Study):
    """Same protocol for the multi-timeframe design; bars are loaded per entry TF (15m / 1h / 4h / 1d)."""

    def __init__(self, cfg: dict, months: int | None = None):
        from ..strategies import MTFConfluenceStrategy
        self.strategy_cls = MTFConfluenceStrategy
        self.cfg = cfg
        self.months = months or cfg["data"]["history_months"]
        self.start, self.is_end, self.end = study_window(cfg, self.months)
        self.intrabar_bars = load_bars(cfg, "1m", self.start, self.end)
        self.warm = pd.Timedelta(days=cfg["mtf"]["warmup_days"])
        oi = load_oi_metrics(cfg)
        self.oi = oi[(oi.index >= self.start - pd.Timedelta(days=cfg["data"]["warmup_days"] + 1)) & (oi.index < self.end)]
        self._bars: dict = {}
        self.cache: dict = {}
        self.rows: list[dict] = []
        self.registry = ExperimentRegistry(resolve(cfg["experiments_registry"]["root"]), ROOT)
        self.n_combos = 0

    def bars_for(self, tf):
        if tf not in self._bars:
            wd = self.cfg["mtf"].get("warmup_days_by_tf", {}).get(tf, self.cfg["mtf"]["warmup_days"])
            self._bars[tf] = load_bars(self.cfg, tf, self.start - pd.Timedelta(days=wd), self.end)
        return self._bars[tf]

    def with_hierarchy(self, overrides: dict) -> dict:
        """Entry TF implies big-tier/direction/arbitration TFs via config tf_hierarchy (explicit overrides win)."""
        tf = overrides.get("mtf.entry_tf")
        h = self.cfg.get("tf_hierarchy", {}).get(tf) if tf else None
        if not h:
            return overrides
        out = {"mtf.level_tfs": h["level_tfs"], "mtf.direction_tf": h["direction_tf"], "mtf.arbitration_tfs": h["arbitration_tfs"],
               "tiers.big.tfs": h["level_tfs"]}
        if tf in ("4h", "1d"):  # arbitration variants are defined for 15m/1h; higher entry TFs keep their mapping
            overrides = {k: v for k, v in overrides.items() if k not in ("mtf.level_tfs", "mtf.arbitration_tfs")}
        out.update(overrides)
        return out

    @property
    def bars(self):
        return self.bars_for(self.cfg["mtf"]["entry_tf"])

    def evaluate(self, overrides: dict, stage: str, keep=False):
        overrides = self.with_hierarchy(overrides)
        cfg = override(self.cfg, overrides)
        tf = cfg["mtf"]["entry_tf"]
        bars = self.bars_for(tf)
        aux = {"oi": self.oi, "timeframe": tf, "cfg": cfg}
        st = self.strategy_cls(cfg)
        key = (tf, st.features_key(cfg))
        if key not in self.cache:
            t = time.time()
            self.cache[key] = st.precompute(bars, aux)
            log.info("precompute %s %.1fs", overrides, time.time() - t)
        f = self.cache[key]
        sig = st.generate_signals(bars, aux, features=f)
        res_is = run_backtest(bars, sig, cfg["risk"], self.start, self.is_end, intrabar_bars=self.intrabar_bars, bar_timeframe=cfg["mtf"]["entry_tf"])
        res_oos = run_backtest(bars, sig, cfg["risk"], self.is_end, self.end, intrabar_bars=self.intrabar_bars, bar_timeframe=cfg["mtf"]["entry_tf"])
        self.n_combos += 1
        from ..evaluation.overfit import complexity, daily_returns
        row = {"stage": stage, "overrides": overrides, "is": res_is.meta["metrics"], "oos": res_oos.meta["metrics"],
               "n_signals_window": int(((sig.index >= self.start) & (sig.index < self.end)).sum()),
               "complexity": complexity(cfg)}
        if not hasattr(self, "daily"):
            self.daily = {}
        self.daily[len(self.rows)] = {"is": daily_returns(res_is.equity), "oos": daily_returns(res_oos.equity)}
        self.rows.append(row)
        log.info("[%s] %s IS trades=%s avgR=%.2f totR=%.1f ret=%.3f | OOS trades=%s avgR=%.2f ret=%.3f", stage, overrides,
                 row["is"]["trades"], row["is"]["avg_r"], row["is"]["total_r"], row["is"]["total_return"],
                 row["oos"]["trades"], row["oos"]["avg_r"], row["oos"]["total_return"])
        if keep:
            return row, cfg, st, f, sig, res_is, res_oos
        return row

    def _best_mtf(self, rows):
        """IS-only selection; when IS metrics are within the declared tolerance, prefer the SIMPLER config."""
        from ..evaluation.overfit import pick_with_simplicity
        ex = self.cfg["experiments_mtf"]
        best, info = pick_with_simplicity(rows, ex["selection_metric"], ex["min_is_trades"],
                                          ex.get("simplicity_tol_abs", 0.0), ex.get("simplicity_tol_rel", 0.0))
        if not hasattr(self, "selection_log"):
            self.selection_log = []
        self.selection_log.append({"stage": rows[0]["stage"] if rows else None, "chosen": best["overrides"], **info})
        return best

    def level_method_step(self) -> dict | None:
        """Step 0: key-level accuracy on IS picks the pivot method/params (OOS only reported)."""
        try:
            from ..evaluation import level_method_comparison, select_level_method
        except ImportError:
            return None
        g = self.cfg.get("level_validation_grid")
        if not g:
            return None
        tf = self.cfg["mtf"]["entry_tf"]
        bars = self.bars_for(tf)
        aux = {"oi": self.oi, "timeframe": tf, "cfg": self.cfg}
        variants = g["variants"]
        t = time.time()
        res_is = level_method_comparison(bars, aux, self.cfg, self.start, self.is_end, variants)
        res_oos = level_method_comparison(bars, aux, self.cfg, self.is_end, self.end, variants)
        best = select_level_method(res_is, metric=g.get("selection_metric", "hold_rate_minus_random"))
        name = best.get("name") if isinstance(best, dict) else best
        chosen = next(v for v in variants if v["name"] == name)
        self.level_overrides = {k: v for k, v in chosen.items() if k != "name"}
        log.info("level method step %.0fs -> %s", time.time() - t, name)
        return {"is": res_is, "oos": res_oos, "selected": name, "overrides": self.level_overrides, "n_variants": len(variants)}

    def run(self) -> dict:
        ex = self.cfg["experiments_mtf"]
        self.level_overrides = {}
        try:
            self.level_step = self.level_method_step()
        except Exception as e:  # noqa
            log.exception("level method step failed: %s", e)
            self.level_step = None
            self.level_step_error = str(e)
        if self.level_overrides:
            self.cfg = override(self.cfg, self.level_overrides)   # chosen on IS; applied to every later variant
        s1 = []
        for tf in ex["entry_tfs"]:
            sets = ex["level_tf_sets"] if tf in ("15m", "1h") else [self.cfg["tf_hierarchy"][tf]["level_tfs"]]
            for lt in sets:
                for p in ex["pivot_configs"]:
                    s1.append(self.evaluate({"mtf.entry_tf": tf, "mtf.level_tfs": lt, "confluence.pivot_config": p}, "1_tf_levels_pivot"))
        best = dict(self._best_mtf(s1)["overrides"])
        s2 = [self.evaluate({**best, "mtf.divergence_validity_bars": v, "mtf.kdj_window_bars": k, "confluence.min_core_hits": h},
                            "2_signal_grid")
              for v in ex["divergence_validity_bars"] for k in ex["kdj_window_bars"] for h in ex["min_core_hits"]]
        best = dict(self._best_mtf(s2)["overrides"])
        oat = {}
        for name, key, values in [("direction_rule", "mtf.direction_rule", ex["direction_rule"]),
                                  ("arbitration_tfs", "mtf.arbitration_tfs", ex["arbitration_tfs"]),
                                  ("timing_mode", "timing.mode", ex.get("timing_modes", ["kdj"]))]:
            rows = [self.evaluate({**best, key: v}, f"3_{name}") for v in values]
            oat[name] = rows
            best = dict(self._best_mtf(rows)["overrides"])
        rows = [self.evaluate({**best, **{f"risk.{k}": v for k, v in tp.items()}}, "3_take_profit") for tp in ex["take_profit"]]
        oat["take_profit"] = rows
        best = dict(self._best_mtf(rows)["overrides"])
        srows = [self.evaluate({**best, "risk.sizing": s}, "4_sizing") for s in ex["sizing"]]
        best = dict(max(srows, key=lambda r: (r["is"]["total_return"] or 0) / max(r["is"]["max_drawdown"] or 1e-9, 1e-9))["overrides"])
        # reporting-only comparisons (not used for selection)
        comp = [self.evaluate({**best, "mtf.entry_tf": "5m"}, "R_entry5m_compare"),
                self.evaluate({**best, "liquidation.enabled": not self.cfg["liquidation"]["enabled"]}, "R_liq_toggle"),
                self.evaluate({**best, "risk.take_profit": "next_zone", "liquidation.enabled": True}, "R_liq_nextzone_on"),
                self.evaluate({**best, "risk.take_profit": "next_zone", "liquidation.enabled": False}, "R_liq_nextzone_off")]
        # preset comparison (same engine): blogger preset on each trading TF; spec preset = the IS-selected config
        for name, pov in (self.cfg.get("presets") or {}).items():
            if not pov:
                continue
            for tf in self.cfg["experiments_mtf"]["entry_tfs"]:
                o = {**best, "mtf.entry_tf": tf}
                for k in ("mtf.level_tfs", "mtf.direction_tf", "mtf.arbitration_tfs", "tiers.big.tfs"):
                    o.pop(k, None)
                comp.append(self.evaluate({**o, **pov}, f"P_{name}_{tf}"))
        for tf in self.cfg["experiments_mtf"]["entry_tfs"]:
            o = {k: v for k, v in best.items() if k not in ("mtf.level_tfs", "mtf.direction_tf", "mtf.arbitration_tfs", "tiers.big.tfs")}
            comp.append(self.evaluate({**o, "mtf.entry_tf": tf}, f"P_spec_confluence_{tf}"))
            # 只换出场（颜驰Bit 分批止盈+保本），隔离出场规则本身的贡献
            comp.append(self.evaluate({**o, "mtf.entry_tf": tf, "risk.partial_tp.enabled": True, "risk.breakeven.enabled": True},
                                      f"P_spec_plus_blogger_exits_{tf}"))
        final_row, cfg, st, f, sig, r_is, r_oos = self.evaluate(best, "final", keep=True)
        self.final = dict(cfg=cfg, strategy=st, features=f, signals=sig, is_=r_is, oos=r_oos, overrides=best,
                          bars=self.bars_for(cfg["mtf"]["entry_tf"]))
        self.final["cfg_overrides_full"] = {**self.level_overrides, **best}
        return {"stage1": s1, "stage2": s2, "oat": oat, "sizing": srows, "compare": comp, "final": final_row,
                "selected_overrides": {**self.level_overrides, **best}, "n_combos": self.n_combos,
                "level_step": self.level_step}


def per_year_robustness_mtf(cfg: dict, overrides: dict) -> list[dict]:
    from ..strategies import MTFConfluenceStrategy
    c = override(cfg, overrides)
    tf = c["mtf"]["entry_tf"]
    first = pd.Timestamp(cfg["data"]["history_start_utc"]).year + 1   # need ~400d warmup after listing (2017-08)
    last = pd.Timestamp(cfg["data"]["end_utc"]).year
    oi_all = load_oi_metrics(cfg)
    warm = pd.Timedelta(days=c["mtf"].get("warmup_days_by_tf", {}).get(tf, c["mtf"]["warmup_days"]))
    first = max(first, (pd.Timestamp(cfg["data"]["history_start_utc"]) + warm).year)
    out = []
    for y in range(first, last + 1):
        ys = pd.Timestamp(year=y, month=1, day=1, tz="UTC")
        ye = min(pd.Timestamp(year=y + 1, month=1, day=1, tz="UTC"), pd.Timestamp(cfg["data"]["end_utc"]))
        bars = load_bars(c, tf, ys - warm, ye)
        oi = oi_all[(oi_all.index >= ys - pd.Timedelta(days=31)) & (oi_all.index < ye)]
        st = MTFConfluenceStrategy(c)
        t = time.time()
        sig = st.generate_signals(bars, {"oi": oi, "timeframe": tf, "cfg": c})
        start = max(ys, bars.index[0])
        res = run_backtest(bars, sig, c["risk"], start, ye, intrabar_bars=load_bars(c, "1m", ys, ye), bar_timeframe=tf)
        m = res.meta["metrics"]
        start_px, end_px = float(bars.loc[bars.index >= ys, "close"].iloc[0]), float(bars["close"].iloc[-1])
        out.append({"year": y, "from": start.isoformat(), "to": ye.isoformat(), "warmup_complete": bool(bars.index[0] <= ys - warm + pd.Timedelta(days=2)),
                    "oi_available": bool(len(oi)), "btc_buy_hold": end_px / start_px - 1, **_strip(m), "monthly_returns": m["monthly_returns"]})
        log.info("MTF year %s: trades=%s avgR=%.2f ret=%.3f dd=%.3f (%.0fs)", y, m["trades"], m["avg_r"], m["total_return"], m["max_drawdown"], time.time() - t)
    return out
