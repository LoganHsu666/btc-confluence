Task21: Synthesized LONG-ONLY multi-timeframe strategy, single-month pilot backtest (BTCUSDT perp). Research only: no live trading, no orders, no API keys.

Read ARCHITECTURE.md, README.md, docs/specs/, logs/task19_result.md, logs/task20_result.md first and REUSE existing modules (1m data -> resampling, key levels v2, costs, intrabar stop/TP ordering on 1m, trade viewer from task18c/task20). Do not refetch data. Write new code under btc_confluence/ + scripts/run_task21.py, tests under tests/, spec copy at docs/specs/mtf_long_v1.md.

## Scope
- Pair: HTF = 4h (direction + main levels + Vegas), LTF = 1h (entry). Long only.
- Trading window: 2021-09-01 00:00 UTC to 2021-10-01 00:00 UTC (randomly chosen month, seed 20261114). Use ALL data before the window as history for levels, trendlines and indicator warmup (no lookahead: every decision at bar t uses only closed bars <= t). Positions opened in the window may run past month end until exit (cap 30 days after window end; mark-to-market close if still open, flag it).
- Costs: 0.1% fee + 0.05% slippage per side. Capital 1000 USDT, risk 1% of equity per trade (report R as primary metric).

## Rules (implement each as a separate toggleable component; parameters fixed below, no tuning)
HTF (4h):
1. Trend gate. Automatic downtrend line: connect the two most recent confirmed swing highs (pivot, left/right 3 bars) of the latest decline leg only (highs descending). Bullish framework = close breaks above the active downtrend line, then a higher high vs the last swing high before the break, and the subsequent pullback low stays above the prior swing low. Long allowed only while bullish framework holds; it ends when price makes a lower low (closes below the last confirmed swing low). Also block if the last 3 key supports below were broken in sequence without reclaim ("one-way decline").
2. Main supports: key levels v2 (never expire, no cap), represented as zones (level +/- 0.3%), score = number of prior tests; bonus flag if zone overlaps fib 0.618-0.666 of the latest HTF swing (low->high). Broken support flips to resistance.
3. Vegas: EMA 144/169 and 576/676 on 4h. "Vegas confirmed" if price touched the 576/676 band and closed back above it at least 2 times in the last 120 4h bars (record which band). Report it; used in entry B.
LTF (1h):
4. Proximity: only evaluate entries when the 1h close is within 1.5% of an active HTF support zone (or of 4h Vegas band for entry B).
5. Entry A (breakdown-reclaim): 1h low breaks below the zone bottom, then within 6 bars a 1h close back above the zone. Enter at next bar open. Feature (not a filter): breakdown volume vs mean volume of prior held visits to the same zone (ratio < 0.7 = "low-volume break" flag).
   Entry B (Vegas pullback): HTF had broken above a resistance level (close above) within last 30 4h bars, price pulls back into 4h EMA144/169 band or 576/676 band without a 4h close below the band, and a 1h close back above the band -> enter next bar open.
6. Volume filter: if the entry relies on a breakout (entry B's resistance break), the breakout 4h bar volume must be > 20-bar median; else skip. Flag "climax volume at support" (4h volume > 2x 20-bar median on a bar touching the zone) as bonus feature.
7. Skip: within 3 4h bars after a drop > 8% over 6 4h bars (wait for consolidation); skip if there is no natural rally + secondary test after the latest HTF low (secondary test = retest within 2% of low that holds); skip chasing if entry price is within 0.5% below a 4h Vegas band acting as resistance.
Exits:
8. Stop: below the breakdown low (entry A) or below the pullback low (entry B) minus 0.1%.
9. TP: three tranches 1/3 each at fib 0.382, 0.5, 0.618 retracement measured from the last HTF swing high down to the swing low (if a target is below entry, use next HTF resistance zones instead). After TP1 move stop to entry (breakeven).
10. RR filter: (TP1 - entry)/(entry - stop) >= 2 else skip. NOTE: if this filter leaves 0 trades in the month, ALSO report the run without it (clearly labelled) so we can see behaviour.

## Outputs
- reports/mtf_long_v1/summary.md (Chinese): trades list (entry/exit time UTC, entry type A/B, stop, TPs, R, net), totals (N, win rate, avg R gross/net, return %, max DD), per-component ablation (all rules vs dropping each of 1,6,7,10 one at a time), random-entry baseline (same count, same month, same stop/TP logic, 200 seeds, report mean and 5-95%), and an honest note that one month is a pilot, not evidence.
- reports/mtf_long_v1/results.json.
- Trade viewer reports/mtf_long_v1/trade_viewer/index.html: default chart 1h around each trade, switchable to 15m/4h/1d; draw HTF downtrend lines, support zones, Vegas bands, fib levels, entry/stop/TPs. Also one "whole month" chart on 4h and 1h with all drawn lines and trades so the user can judge the automatic trendlines.
- Keep viewer size small (<30MB).
- logs/task21_result.md: what was built, results, any deviations from this spec and why.
- All existing tests + new tests pass. git commit "Codex task21: mtf long v1 pilot".
If anything in the spec is impossible or ambiguous, choose the simplest faithful interpretation and document it in task21_result.md.
