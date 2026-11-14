# Task18 result

- Viewer: `reports/fbr/trade_viewer.html`
- Size: **2,911,943 bytes** (2.78 MiB; below 30 MB).
- Trades: **1,331**; long IS/OOS 415/229, short IS/OOS 453/234.
- Embedded candles: 18,334 unique 4h bars plus daily context, resampled with repository store/resample utilities from the authoritative minute parquet. Windows include 60 bars before entry and 30 after exit, rounded outward to days and merged before loading.
- Build: `.venv/bin/python scripts/make_trade_viewer.py` (optional `--results`, `--raw`, `--output`, `--before`, `--after`).
- Library: pinned Lightweight Charts 5.0.9 standalone JS in `vendor/`, downloaded once from https://unpkg.com/lightweight-charts@5.0.9/dist/lightweight-charts.standalone.production.js . Apache license and TradingView notice are vendored and embedded. No runtime download or server required; double-click the generated HTML.
- Chinese UI: direction/sample/outcome/reason filters, date/R sorting, filtered counts/win rate/average R, previous/next and keyboard arrows, 4h/daily charts, zone band and bounds, initial stop, TP1, signal/entry/partial/final-exit markers, Chinese explanation panel.
- Data limitations are visible in the page: exact initial break timestamp and unbuffered extreme are not recorded in results. Signal timestamps label candle open, confirmation occurs at close. Short trades use the symmetric breakout/high explanation. Initial stop is distinct from a later remaining-position breakeven exit. Daily markers bucket to the relevant day; minute ordering cannot be inferred from OHLC.
- Test: `.venv/bin/python -m pytest tests/scripts/test_trade_viewer.py` — **1 passed**. Fixture covers CLI execution from another working directory, resampling, merged-window deduplication, both sample/direction categories, detail string/object input, partial exits, safe JSON embedding and no external script dependency.
- Browser validation: headless Chrome with Playwright, offline context and `file://` URL. Verified 1,331 initial table rows, canvas rendering, visible zone, filters, R sorting, navigation, daily context and empty state. **No JS errors or HTTP requests.**
