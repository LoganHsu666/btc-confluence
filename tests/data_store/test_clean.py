import pandas as pd
from btc_confluence.data_store.clean import clean_klines, merge_klines, gap_report, raw_to_frame

M = 60_000
T0 = 1_700_000_040_000 - (1_700_000_040_000 % M)


def row(t, o=1.0, c=1.0, v=1.0):
    return [t, o, max(o, c) + 0.1, min(o, c) - 0.1, c, v, t + M - 1, v, 1, 0, 0, 0]


def test_dedup_keeps_last_and_sorted_utc():
    df = raw_to_frame([row(T0 + M), row(T0), row(T0, c=2.0)])
    out = clean_klines(df, M, now_ms=T0 + 10 * M)
    assert [t.value // 10**6 for t in out.index] == [T0, T0 + M]
    assert out["close"].iloc[0] == 2.0
    assert str(out.index.tz) == "UTC"


def test_only_closed_bars():
    df = raw_to_frame([row(T0), row(T0 + M)])
    out = clean_klines(df, M, now_ms=T0 + M + 30_000)   # second bar still forming
    assert len(out) == 1


def test_off_grid_snapped_and_ongrid_wins():
    df = raw_to_frame([row(T0 + 20_799, c=5.0), row(T0 + M + 20_799, c=6.0), row(T0 + M, c=7.0)])
    out = clean_klines(df, M, now_ms=T0 + 10 * M)
    assert list(out["close"]) == [5.0, 7.0]


def test_microsecond_timestamps():
    df = raw_to_frame([row(T0 * 1000)])
    assert int(df["open_time_ms"].iloc[0]) == T0


def test_gap_report_and_merge():
    a = clean_klines(raw_to_frame([row(T0), row(T0 + 3 * M)]), M, now_ms=T0 + 10 * M)
    rep = gap_report(a, M)
    assert rep["n_gaps"] == 1 and rep["missing_bars_total"] == 2
    b = clean_klines(raw_to_frame([row(T0 + M), row(T0 + 2 * M), row(T0 + 3 * M, c=9.0)]), M, now_ms=T0 + 10 * M)
    m = merge_klines(a, b)
    assert len(m) == 4 and m["close"].iloc[-1] == 9.0
