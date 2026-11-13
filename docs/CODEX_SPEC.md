# Implementation spec for Codex (written by GrokBot; source of truth = user's finalized spec t0u + confirmed decisions)

Project: BTCUSDT spot, 5m main timeframe, multi-layer CONFLUENCE long strategy. RESEARCH / BACKTEST ONLY:
never write order-placement code, never use API keys, no network calls in strategy/backtest/tests.
Python 3.13, venv at `.venv` (pandas 3.x, numpy 2.x, pyyaml, pytest, matplotlib). Run tests: `.venv/bin/python -m pytest -q`.
All parameters come from `config.yaml` (passed in as dicts); NEVER hard-code strategy parameters.

## 0. Modular system rules (user requirement)
Package root `btc_confluence/`. One sub-package per module; each module has its own `README.md` IN CHINESE with:
用途 / 公共接口（函数签名、输入输出列）/ 使用的 config 键 / 依赖的其他模块. Modules talk ONLY through the documented
public interface (names exported in the module's `__init__.py`) or data files. No hidden cross-imports. Allowed deps:

| module | may import |
|---|---|
| core (config, logging, interfaces, bars) — exists, GrokBot | nothing internal |
| data_ingest, data_store, data_quality — GrokBot | core |
| indicators — Codex | nothing internal (numpy/pandas only) |
| levels — Codex | core (LevelBand type) |
| confluence — Codex | core |
| strategies — Codex | core, indicators, levels, confluence |
| backtest — Codex | core ONLY (strategy-agnostic) |
| risk — Codex | core (consumes trades/equity frames) |
| evaluation — Codex | core, backtest, risk (strategy passed in as object/factory) |
| experiments, ops, reports — GrokBot | anything |

Future web backend (FastAPI later, NOT now): every public entry point must be config-driven (dict in), with no
hard-coded paths, and return JSON-serializable results or objects with `.to_dict()` (metrics dicts: plain floats/ints/str,
timestamps as ISO strings; NaN -> None). DataFrames are fine internally but provide a to_dict/records path for outputs.

Tests live in `tests/<module>/test_*.py`. Tests must be offline and fast (synthetic data; total < ~60 s).

## 1. Shared contracts (`btc_confluence/core/interfaces.py`) — Codex writes this file
```python
@dataclass(frozen=True)
class LevelBand:            # unified output of every levels/* generator
    price: float            # representative price
    lo: float; hi: float    # band edges (lo <= price <= hi)
    layer: str              # 'swing_pivot' | 'floor_pivot' | 'vegas' | 'fibonacci' | 'volume_profile' | 'liquidation'
    label: str              # e.g. 'A:swing_low', 'B:S1', 'vegas:ema169', 'fib:0.618', 'vp:poc', 'liq:long_25x'
    weight: float = 1.0     # time weight / intensity (layer-specific, documented)
    side: str = 'both'      # 'support' | 'resistance' | 'both' (liquidation: 'long_liq' below price / 'short_liq' above)

@dataclass(frozen=True)
class Zone:                 # output of confluence.build_zones
    lo: float; hi: float; center: float
    layers: tuple[str, ...]      # distinct layers hit (sorted)
    labels: tuple[str, ...]
    core_hits: int               # number of distinct CORE layers (config confluence.core_layers)
    confirm_hits: int            # distinct confirm-only layers (volume_profile, liquidation)
    score: float                 # weighted score (config confluence.weights)

class Strategy(Protocol):
    name: str
    def generate_signals(self, bars: pd.DataFrame, aux: dict) -> pd.DataFrame: ...
```
Signal frame contract (returned by every strategy; consumed by backtest): index = decision bar OPEN time (UTC, unique,
subset of bars.index); the decision is taken at that bar's CLOSE using only bars with index <= t. Columns:
`side` (+1 long / -1 short), `ref_price` (close of decision bar), `stop` (float), `take_profit` (float),
`confidence` (float), `layers` (str, '|'-joined layers hit), `detail` (str, JSON with zone lo/hi, labels, sub-scores).
`bars`: DataFrame indexed by UTC open time with open/high/low/close/volume (closed bars only, any timeframe).
`aux`: dict, e.g. {'oi': DataFrame of OI snapshots (index snapshot_time UTC, column sum_open_interest), 'timeframe': '5m', 'cfg': full config dict}.

`btc_confluence/core/bars.py` already exists (GrokBot): `tf_to_rule`, `tf_to_ms`, `resample_closed(df, rule, base_ms)`,
`align_htf_to_base(htf, base_index, rule, base_ms)` (no-lookahead HTF->LTF mapping). Use it; do not duplicate.

## 2. indicators (pure functions, Series/DataFrame in -> out, same index)
- `ema(s, n)` (adjust=False), `macd(close, fast, slow, signal) -> DataFrame[dif, dea, hist]`
- `vegas(close, ema_fast=144, ema_slow=169, ema_filter=576) -> DataFrame[ema_fast, ema_slow, ema_filter, tunnel_hi, tunnel_lo]`
- `kdj(high, low, close, n=9, m1=3, m2=3) -> DataFrame[k, d, j]` Chinese style: RSV over n; K=(m1-1)/m1*K_prev+RSV/m1, D likewise from K, J=3K-2D, seed 50.
- `atr(high, low, close, n=14)` Wilder.
- `swing_points(high, low, n)` -> DataFrame of EVENTS, columns: `pivot_time, confirm_time, kind ('high'|'low'), price, pivot_pos, confirm_pos`.
  Swing high at i: high[i] > max(high[i-n:i]) and high[i] >= max(high[i+1:i+n+1]) (strict on left, >= on right to break ties
  deterministically — document); confirmed only at bar i+n (confirm_time = index[i+n]). Never available before confirm_time.
  (Put swing_points in indicators so both divergence and levels use one implementation; levels may NOT import indicators,
  so levels receive the events frame as an input argument.)
- `macd_divergence(close/high/low, macd_series, swing_n=3, max_lookback_bars=288) -> DataFrame[bull_div, bear_div]` boolean
  flags set at the CONFIRMATION bar of the second swing: bullish = later swing low price < previous swing low price (within
  max_lookback) AND macd_series at later swing pivot > macd at previous pivot. Bearish mirror on swing highs.
  Plus `bars_since(flag)` helper.

## 3. levels -> list[LevelBand] "as of" bar t (point-in-time)
Implement efficient per-bar generators (precompute arrays; avoid O(N^2)). Each must only use information known at the
close of bar t.
- A `swing_pivot_bands(events, t_pos, cfg)`: confirmed swings with confirm_pos <= t_pos; take last `keep_last_m` (10);
  cluster prices within `cluster_pct` (0.3%) (single-linkage on sorted prices); band = [min,max] of cluster (+ tiny pad 0
  allowed); weight = sum of time weights 0.5**(age_bars/half_life) where age = t_pos - confirm_pos; label 'A:swing_high'/'A:swing_low'/'A:mixed'.
- B `floor_pivots(bars)`: per bar, P=(H+L+C)/3, R1=2P-L, S1=2P-H, R2=P+(H-L), S2=P-(H-L), R3=H+2(P-L), S3=L-2(H-P) from the
  PREVIOUS COMPLETE UTC calendar day (day must have ended before the bar's open). Returns DataFrame; `floor_pivot_bands(row)` -> bands (zero-width lo=hi=price).
- Vegas bands: from indicator values at t: one band [tunnel_lo, tunnel_hi] labelled 'vegas:tunnel' plus point bands for ema_fast/ema_slow edges (count as ONE layer 'vegas').
- Fibonacci `fib_bands(events, t_pos, levels)`: most recent ADJACENT pair of confirmed swing high & swing low (by pivot time,
  both confirmed by t). If low before high (up-leg): retracement prices = high - r*(high-low); if high before low (down-leg):
  low + r*(high-low). Labels 'fib:0.618' etc.
- Volume profile `volume_profile_bands(bars, t_pos, lookback=200, bin_pct=0.001, top_pct=0.30)`: last `lookback` CLOSED bars
  ending at t (inclusive); distribute each bar's volume uniformly over its [low, high] across log/relative bins of width
  bin_pct; POC = max bin; dense bands = contiguous groups of bins whose cumulative top-volume share reaches top_pct (bins
  sorted by volume desc until 30% of total volume). layer 'volume_profile', labels 'vp:poc','vp:dense'. Rolling/incremental
  implementation preferred for speed.
- Liquidation estimate `LiquidationEstimator` (free approximation of a Coinglass heatmap; document clearly as approximation):
  input bars + OI snapshots (sum_open_interest in BTC; snapshot at T usable only from bars whose CLOSE >= T + availability_lag_bars*bar).
  On each OI increase dOI>0 at price P (bar close): long qty = dOI*long_share, short qty = dOI*(1-long_share), split across
  leverage tiers with weights; long liq price = P*(1 - 1/L + mmr), short liq price = P*(1 + 1/L - mmr). On dOI<0 reduce all
  open levels proportionally by |dOI|/total_open_qty (cap at 1). Exponential decay half_life_bars. A long-liq level is removed
  once bar low <= its price (positions liquidated); short-liq level removed once bar high >= its price. Map into log-price bins
  of width bin_pct; "significant cluster" = bins with intensity >= `cluster_quantile` quantile of non-zero bins (and > 0).
  Output per bar as LevelBands: side='long_liq' (below price) / 'short_liq' (above). Must support efficient sequential
  stepping over ~1M bars (numpy arrays, lazy decay). If OI data is missing for a period (before 2020-09) output no bands.
  When bars timeframe != OI 5m cadence, use the last available snapshot per bar.

## 4. confluence
`build_zones(bands: list[LevelBand], tol_pct=0.003, core_layers, confirm_layers, weights) -> list[Zone]`:
cluster bands whose prices (band intervals expanded by tol relative) are within tol_pct of each other (single-linkage);
zone = union of member bands. core_hits = distinct core layers. confirm-only layers (volume_profile, liquidation) can NEVER
create a zone on their own: a cluster with core_hits == 0 is discarded. Score = sum(weights[layer] for distinct layers),
liquidation counted via its own weight. Also `nearest_support(zones, price, min_core_hits)` / `next_resistance(zones, price, min_core_hits)`.

## 5. strategies: `ConfluenceStrategy(cfg)` implementing Strategy (long; short = exact mirror, OFF by default `signals.enable_short`)
Layers (do NOT change the architecture): direction (MACD divergence + long-TF arbitration) -> position (confluence zone) -> timing (KDJ).
Per bar t (all point-in-time):
1. Direction (5m): `bull_dir` per `signals.direction_rule`:
   - `div_or_ema576`: bullish divergence confirmed within last `indicators.divergence.validity_bars` bars OR close > EMA576 (if vegas.use_filter)
   - `div_or_dif_pos`: divergence within window OR MACD dif > 0
   - `div_only`: divergence within window
2. Long-TF arbitration (`timeframes.long_tf`: '1h' | '4h' | 'both'): resample bars with core.bars.resample_closed, compute
   long-TF Vegas (EMA144/169 of the long TF), map with align_htf_to_base (no lookahead). LTF state: 'bull' close>tunnel_hi,
   'bear' close<tunnel_lo, else 'neutral'. Long allowed only if LTF state != 'bear' (for 'both': neither 1h nor 4h bear).
   Long TF overrides 5m: if LTF bear, no long even with 5m divergence. (Also expose LTF state per bar in a debug frame.)
3. Position: bands = A and/or B per `confluence.pivot_config` ('A' | 'B' | 'A+B') + vegas + fibonacci (+ volume_profile always
   computed as confirm layer) (+ liquidation if `liquidation.enabled`). zones = build_zones(...). Support zone = zone with
   core_hits >= `confluence.min_core_hits` and center <= close*(1+tol). TOUCH at bar t: low_t <= zone.hi*(1+tol) and
   close_t >= zone.lo*(1-tol) (price dipped into the zone and did not close through it). If `require_volume_profile_confirm`,
   the zone must include layer volume_profile. Liquidation: if enabled and a significant long_liq cluster lies within
   proximity_pct below/inside the zone, add liquidation to the zone layers/score (confirm only; never required, never alone).
4. Timing: KDJ golden cross at bar s: K[s-1] <= D[s-1] and K[s] > D[s] and min(K[s-1],K[s]) < oversold_k (20). J<0 adds
   `kdj_strong` weight. Signal at bar s if there was a qualifying TOUCH at some bar u with s - kdj_window_bars <= u <= s, and
   direction & LTF conditions hold at s. Use the zone recorded at the touch bar u.
5. Exits put into signal: stop = min(zone.lo - stop_atr_mult*ATR_s, last confirmed swing low (by s) * (1 - stop_structure_buffer_pct))
   (the FARTHER, i.e. lower, of the two; if no swing low, use the ATR stop). take_profit: `r_multiple` -> ref + tp_r*(ref-stop);
   `next_zone` -> center of next resistance zone above ref with core_hits >= min_core_hits (or, if liquidation.use_as_tp_target
   and enabled, the nearest significant short_liq cluster above if closer) and at least 1R away; else fallback next_zone_fallback_r.
6. No duplicate signals: each touch episode (same zone, consecutive touch bars) can produce at most ONE signal; at most one
   signal per bar. Confidence = zone.score + divergence weight (if divergence active) + kdj_strong (if J<0).
7. Performance: 12 months+warmup of 5m (~115k bars) per variant in well under ~60 s; full history (~970k bars) feasible
   (minutes). Precompute indicators vectorized; compute zones only for bars that could touch (e.g. low within 1% of any core band)
   if needed. Allow caching of the expensive per-bar zone computation across variants that differ only in
   signal params (validity_bars, kdj_window_bars, direction_rule, long_tf, TP) — e.g. method `precompute(bars, aux)` returning
   a feature object reused by `generate_signals`.

## 6. backtest (strategy-agnostic engine; imports core only)
`run_backtest(bars, signals, risk_cfg, start=None, end=None) -> BacktestResult(trades: DataFrame, equity: Series, meta: dict)`.
- Consider signals with start <= index < end. Entry at NEXT bar open after the signal bar, adjusted by slippage (long pays
  open*(1+slip)). Skip the signal if a position is open (max_open_positions=1) or if next open is already <= stop or >= TP (long).
- Sizing: `risk_pct`: qty = equity*risk_pct / (entry - stop), capped so notional <= equity (spot, no leverage); `full`: qty = equity/entry*(1-fee) basically all-in.
- Fees fee_rate on notional at entry and exit; exit slippage adverse. Exits checked from the entry bar onward (entry bar
  included, using its high/low after the open): stop if low <= stop, TP if high >= TP; both in same bar -> stop first
  (`same_bar_sl_tp: stop_first`). Gap through stop at open -> fill at open. No max holding (max_holding_bars null), no cooldown.
- Position still open at `end` -> closed at last bar close in window, flagged `exit_reason='end_of_window'`.
- Equity marked to market per bar (close). Trades frame columns: signal_time, entry_time, entry, exit_time, exit, side, qty,
  stop, take_profit, pnl, pnl_pct (of equity at entry), r_multiple (net, using planned risk entry-stop), fees, exit_reason,
  bars_held, confidence, layers, detail.
- `compute_metrics(trades, equity, initial_capital) -> dict`: trades, win_rate, payoff_ratio (avg win/|avg loss|),
  profit_factor, total_return, max_drawdown, total_r, avg_r, expectancy, monthly returns table (equity-based, UTC months),
  pct_positive_months, monthly_return_std.
- Timeframe and date range selectable: engine works on any bars frame. Provide CLI-agnostic function only; GrokBot writes CLIs.

## 7. risk (analytics on trades/equity)
`risk_report(trades, equity) -> dict`: max_consecutive_losses, max_consecutive_wins, worst_day (UTC day pnl & date),
worst_trade, longest_drawdown_duration (bars & days, start/end), time_in_market_pct (exposure), avg_bars_held, ulcer index optional.

## 8. evaluation (anti-overfitting)
- `split_is_oos(start, end, is_fraction)`; `run_grid(strategy_factory, bars, aux, base_cfg, grid: list[dict of dotted overrides], window, risk_cfg)` -> DataFrame of metrics per combo (record n_combos).
- `select_best(results, metric='total_r', min_trades)`; OOS evaluated once for the selected config(s) only.
- `per_year(strategy, bars, aux, cfg)` -> per-calendar-year metrics with FIXED params (robustness, no tuning).
- `lookahead_check(strategy, bars, aux, cut_points)`: signals generated on bars[:k] must equal signals from full bars for
  all index < bars.index[k - 1] (exclusive of the last bar where needed). Return mismatches.
- `monte_carlo(trades, initial_capital, n=1000, seed)`: (a) trade-order shuffle of r_multiple/pnl_pct -> distribution of
  max drawdown & final return; (b) bootstrap resampling with replacement -> percentile bands (5/50/95), prob of loss.

## 9. Required unit tests (minimum)
K-line alignment (core.bars.resample_closed & align_htf_to_base: no lookahead, closed-only), swing extreme identification
(confirmation lag, ties), confluence zone clustering (0.3% merge, confirm-only layers cannot form zones), floor pivots use
previous UTC day, volume profile uses only bars <= t, liquidation estimator point-in-time & level removal, KDJ/MACD sanity,
backtest fills (next open, fees, slippage, stop-first, gap-through-stop, one position at a time), strategy lookahead_check
on synthetic data, no duplicate signals.
