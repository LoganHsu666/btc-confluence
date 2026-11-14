# False breakdown reclaim — Task16

Price window: 2017-08-17 04:00:00+00:00 to 2026-11-13 00:00:00+00:00 (exclusive). IS ends 2023-10-15 04:00:00+00:00.
Funding coverage: 2020-01-01 00:00:00+00:00 to 2026-10-31 16:00:00+00:00.

| Direction | Segment | Chosen | Trades | Winrate | Avg R | Return | Max DD |
|---|---|---|---:|---:|---:|---:|---:|
| long_only | IS | 4h_dow1_stop0 | 415 | 47.2% | -0.178 | -52.1% | 52.7% |
| long_only | OOS | 4h_dow1_stop0 | 229 | 40.2% | -0.258 | -43.2% | 45.0% |
| long_only | WF | fold-specific | 443 | 43.6% | -0.223 | -62.1% | 62.5% |
| short_only | IS | 4h_dow1_stop0.008 | 453 | 49.2% | -0.222 | -63.7% | 64.0% |
| short_only | OOS | 4h_dow1_stop0.008 | 234 | 40.2% | -0.227 | -41.1% | 41.5% |
| short_only | WF | fold-specific | 549 | 42.8% | -0.234 | -72.4% | 72.9% |
| both | IS | 4h_dow1_stop0 | 866 | 47.8% | -0.211 | -83.4% | 83.6% |
| both | OOS | 4h_dow1_stop0 | 472 | 40.0% | -0.247 | -67.3% | 68.3% |
| both | WF | fold-specific | 892 | 45.4% | -0.212 | -84.0% | 84.2% |

Selected configurations:
- long_only: entry=4h, levels=['1d', '4h'], direction=1d Dow, filter=True, min stop=0.0%.
- short_only: entry=4h, levels=['1d', '4h'], direction=1d Dow, filter=True, min stop=0.8%.
- both: entry=4h, levels=['1d', '4h'], direction=1d Dow, filter=True, min stop=0.0%.

Fixed: ATR14 zigzag 3×ATR, 64 latest endpoints, zone ±0.1%, reclaim within 12 bars, stop buffer 0.05%, TP1 75%, runner at following key level with entry-price stop. No optional indicator filters.

All IS-selected configurations lose money in IS, OOS and walk-forward. This grid supplies no evidence of a profitable edge after costs.

Walk-forward selections:
- long_only: 2021-04-28 → 2023-03-04: 4h_dow1_stop0; 2023-03-04 → 2025-01-07: 4h_dow1_stop0; 2025-01-07 → 2026-11-13: 4h_dow1_stop0.008
- short_only: 2021-04-28 → 2023-03-04: 1h_dow1_stop0.008; 2023-03-04 → 2025-01-07: 4h_dow1_stop0.008; 2025-01-07 → 2026-11-13: 4h_dow1_stop0.008
- both: 2021-04-28 → 2023-03-04: 4h_dow1_stop0.008; 2023-03-04 → 2025-01-07: 4h_dow1_stop0; 2025-01-07 → 2026-11-13: 4h_dow1_stop0

Price history is spot BTCUSDT used as a perpetual proxy (basis/mark/liquidation absent); 1% equity risk, notional capped at 1x, one position, 1000 USDT per independent run. Fees 0.1% and slippage 0.05% on every fill. Funding uses actual settlement rates and bar-open price as mark proxy, before exits/new entries, on remaining notional. Funding outside coverage is ZERO/UNAVAILABLE, so full-history results are not fully funding-adjusted perpetual returns. No interpolation or future-rate backfill. Incomplete entry/HTF candles are omitted. Stops win ambiguous OHLC collisions; TP1 bar can conservatively hit runner BE; runner TP2 cannot execute until a later bar. BE is price-only and still loses fees/slippage. Require two existing key levels; otherwise skip. No time exit except fold/window end. Split and fold boundaries are floored to the common 4h grid so no training bar closes in its test period. IS/OOS resets cash/positions; features use causal preceding history. Walk-forward reselects on expanding training history only and compounds three disjoint test folds; it overlaps main IS/OOS and is not independent additional evidence. Selection maximizes IS return with >=30 trades when available, preferring fewer filters within 2 percentage points of best. 18 variants per direction; multiple testing and single-asset regime risk remain. No profitable result is guaranteed and no optional indicators were optimized. Settlements in omitted candles are deferred to the next available open at that open price. Funding refresh via scripts/fetch_funding.py added no records.

Full selected configs, all IS grid metrics, fold metrics and selected trades: `results.json`.
Runtime: 228.7s. Reproduce: `.venv/bin/python scripts/run_fbr_study.py`.

Validation: all 156 tests passed (`.venv/bin/pytest -q`); 4h CLI smoke test passed; JSON trade PnL reconciles to IS/OOS returns; entry timing, direction and IS-only selection checked. No heavy stages were skipped.
