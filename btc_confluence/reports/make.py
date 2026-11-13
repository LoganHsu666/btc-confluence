"""Report builder (GrokBot). Input: study_results.json (written by scripts/run_study.py). Outputs in the same dir."""
from __future__ import annotations
import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd


def _pct(x):
    return "—" if x is None else f"{x*100:.1f}%"


def _f(x, n=2):
    return "—" if x is None else f"{x:.{n}f}"


def _row(name, m):
    return f"| {name} | {m['trades']} | {_pct(m['win_rate'])} | {_f(m['payoff_ratio'])} | {_f(m['total_r'],1)} | {_pct(m['total_return'])} | {_pct(m['max_drawdown'])} | {_pct(m.get('pct_positive_months'))} |"


def build_reports(results_path: str | Path) -> dict:
    p = Path(results_path)
    r = json.loads(p.read_text())
    out = p.parent
    # PNG
    fig, axes = plt.subplots(2, 1, figsize=(11, 7), sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    for label, c in r["curves"].items():
        s = pd.Series({pd.Timestamp(x["t"]): x["v"] for x in c["chained"]})
        axes[0].plot(s.index, s.values, label=label, lw=2.2 if label == "selected" else 1)
    axes[0].axvline(pd.Timestamp(r["window"]["is_end"][:10]), color="k", ls="--", lw=1)
    axes[0].set_ylabel("Equity (USDT)")
    axes[0].legend(fontsize=8)
    axes[0].set_title("BTCUSDT 5m confluence - equity (IS | OOS split dashed)")
    dd = pd.Series({pd.Timestamp(x["t"]): x["v"] for x in r["curves"]["selected"]["dd"]})
    axes[1].fill_between(dd.index, dd.values, 0, color="tab:red", alpha=.4)
    axes[1].set_ylabel("DD % (selected)")
    fig.tight_layout()
    fig.savefig(out / "equity.png", dpi=110)
    plt.close(fig)
    # summary.json
    summary = {k: r[k] for k in ("generated_utc", "window", "selected_overrides", "n_combos", "final", "risk",
                                 "lookahead_mismatches", "duplicates")}
    summary["final"] = {k: {kk: vv for kk, vv in v.items() if kk != "monthly_returns"} for k, v in r["final"].items()}
    summary["robustness_by_year"] = [{k: v for k, v in y.items() if k != "monthly_returns"} for y in r["robustness_by_year"]]
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    # summary.md
    hdr = "| 配置 | 交易数 | 胜率 | 盈亏比 | 净R合计 | 总收益 | 最大回撤 | 盈利月占比 |\n|---|---|---|---|---|---|---|---|"
    L = [f"# 回测汇总（{r['generated_utc'][:16]} UTC）", "",
         f"窗口：{r['window']['start'][:10]} → {r['window']['end'][:10]}（样本内至 {r['window']['is_end'][:10]}），共测试 {r['n_combos']} 组参数，只用样本内选择。", "",
         f"样本内选出：`{json.dumps(r['selected_overrides'], ensure_ascii=False)}`", "", "## 最终配置", hdr,
         _row("样本内 IS", r["final"]["is"]), _row("样本外 OOS", r["final"]["oos"]), "", "## 全部变体（IS / OOS）",
         "| 阶段 | 覆盖参数 | IS 交易 | IS 净R | IS 收益 | OOS 交易 | OOS 净R | OOS 收益 |", "|---|---|---|---|---|---|---|---|"]
    for v in r["all_variants"]:
        L.append(f"| {v['stage']} | `{json.dumps(v['overrides'], ensure_ascii=False)}` | {v['is']['trades']} | {_f(v['is']['total_r'],1)} | {_pct(v['is']['total_return'])} | {v['oos']['trades']} | {_f(v['oos']['total_r'],1)} | {_pct(v['oos']['total_return'])} |")
    if r["robustness_by_year"]:
        L += ["", "## 逐年稳健性（固定参数，不调参）", "| 年份 | 交易 | 胜率 | 总收益 | 最大回撤 | 同期 BTC 涨跌 | OI 可用 |", "|---|---|---|---|---|---|---|"]
        for y in r["robustness_by_year"]:
            L.append(f"| {y['year']} | {y['trades']} | {_pct(y['win_rate'])} | {_pct(y['total_return'])} | {_pct(y['max_drawdown'])} | {_pct(y['btc_buy_hold'])} | {'是' if y['oi_available'] else '否'} |")
    L += ["", f"未来函数检查不一致数：{len(r['lookahead_mismatches'])}；重复信号：{r['duplicates']}"]
    (out / "summary.md").write_text("\n".join(L), encoding="utf-8")
    return summary
