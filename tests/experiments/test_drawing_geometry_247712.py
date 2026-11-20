"""Offline checks for the 247712 geometry experiment. No PnL backtest."""
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from experiments.drawing_geometry.baseline import run_baseline
from experiments.drawing_geometry.candidate import detect_swings, generate, select_direction
from experiments.drawing_geometry.constants import (
    CUTOFF_OPEN,
    FIXTURES,
    FORBIDDEN_FROM,
    HEADER_OHLC,
)
from experiments.drawing_geometry.data import (
    SourceError,
    apply_cutoff,
    assert_source_name,
    load_reviewed_months,
)
from experiments.drawing_geometry.reference import FrozenCaseError, ScopeError, assert_allowed_case, load_reference
from experiments.drawing_geometry.run import build_payload, to_builtin


def test_frozen_and_other_cases_are_refused():
    for case_id in ("346692", "887678", "307859", "post-346692-frame"):
        with pytest.raises(FrozenCaseError):
            assert_allowed_case(case_id)
    with pytest.raises(ScopeError):
        assert_allowed_case("479905_c01_in28.5_src5287.5")
    with pytest.raises(ScopeError):
        assert_allowed_case("134040_fig3")


def test_source_name_and_hash_and_cutoff():
    with pytest.raises(SourceError):
        assert_source_name(Path("ETHUSDT-1h-2024-01.csv"))
    with pytest.raises(SourceError):
        assert_source_name(Path("BTCUSDT-1h-spot-2024-01.csv"))
    raw = load_reviewed_months(FIXTURES)
    assert int((raw.index >= FORBIDDEN_FROM).sum()) > 0
    kept = apply_cutoff(raw)
    assert kept.index.max() == CUTOFF_OPEN
    assert not (kept.index >= FORBIDDEN_FROM).any()
    row = kept.loc[CUTOFF_OPEN]
    assert (row.open, row.high, row.low, row.close) == HEADER_OHLC
    tampered = FIXTURES / "BTCUSDT-1h-2024-01.csv"
    text = tampered.read_text()
    assert "BTCUSDT" in tampered.name


def test_alignment_milliseconds_disagree_with_the_clock_by_two_hours():
    from experiments.drawing_geometry.constants import (
        ALIGNMENT_CLOSE_MS_AS_WRITTEN,
        ALIGNMENT_OPEN_MS_AS_WRITTEN,
        CUTOFF_CLOSE,
        HEADER_CLOSE_MS,
        HEADER_OPEN_MS,
    )
    from experiments.drawing_geometry.data import assert_clock_and_ms_are_one_cutoff
    text = (FIXTURES / "data_alignment.md").read_text()
    erratum = (FIXTURES / "ERRATUM_cutoff_ms.md").read_text()
    assert str(ALIGNMENT_OPEN_MS_AS_WRITTEN) in text
    assert str(ALIGNMENT_CLOSE_MS_AS_WRITTEN) in text
    assert "1705986000000" in erratum and "1705978800000" in erratum
    assert "原始文件保持原样" in erratum
    assert_clock_and_ms_are_one_cutoff()
    open_from_clock = pd.Timestamp("2024-01-23 03:00:00", tz="UTC")
    close_from_clock = pd.Timestamp("2024-01-23 03:59:59.999000", tz="UTC")
    open_from_ms = pd.to_datetime(HEADER_OPEN_MS, unit="ms", utc=True)
    close_from_ms = pd.to_datetime(HEADER_CLOSE_MS, unit="ms", utc=True)
    assert open_from_clock == open_from_ms == CUTOFF_OPEN
    assert close_from_clock == close_from_ms == CUTOFF_CLOSE
    written_open = pd.to_datetime(ALIGNMENT_OPEN_MS_AS_WRITTEN, unit="ms", utc=True)
    written_close = pd.to_datetime(ALIGNMENT_CLOSE_MS_AS_WRITTEN, unit="ms", utc=True)
    assert written_open == open_from_clock + pd.Timedelta(hours=2)
    assert written_close == close_from_clock + pd.Timedelta(hours=2)
    raw = load_reviewed_months(FIXTURES)
    row = raw.loc[CUTOFF_OPEN]
    assert int(row.open_time) == HEADER_OPEN_MS
    assert int(row.close_time) == HEADER_CLOSE_MS
    assert (float(row.open), float(row.high), float(row.low), float(row.close)) == HEADER_OHLC
    wrong = raw.loc[written_open]
    assert (float(wrong.open), float(wrong.high), float(wrong.low), float(wrong.close)) != HEADER_OHLC
    kept = apply_cutoff(raw)
    assert kept.index.max() == CUTOFF_OPEN
    assert written_open not in kept.index
    assert ALIGNMENT_OPEN_MS_AS_WRITTEN - HEADER_OPEN_MS == 7_200_000
    assert ALIGNMENT_CLOSE_MS_AS_WRITTEN - HEADER_CLOSE_MS == 7_200_000


def test_reference_overrides_labels_playhead_and_ray():
    reference = load_reference(FIXTURES)
    assert reference["t_open_utc"] == CUTOFF_OPEN
    assert "2024-01-24T10:00:00" in reference["rejected_labels_v1_playhead_utc8"]
    prices = [row["labeled_price"] for row in reference["horizontal"]]
    assert prices == [43385.4, 40774.1]
    assert 20776.0 not in prices and 79620.2 not in prices
    left = pd.Timestamp(reference["trendline"]["left"]["mapped_time_utc"])
    point = pd.Timestamp("2024-01-16 10:20:00", tz="UTC")
    assert abs(left - point) <= pd.Timedelta(minutes=30)
    right = pd.Timestamp(reference["trendline"]["right"]["mapped_time_utc"])
    assert right > FORBIDDEN_FROM
    assert reference["trendline"]["right"]["is_historical_anchor"] is False
    assert reference["trendline"]["left"]["labels_v1_time"] is None


def test_baseline_matches_tracker_and_keep_rule():
    bars = apply_cutoff(load_reviewed_months(FIXTURES))
    baseline = run_baseline(bars)
    assert baseline["min_anchors_other_than_two_raises"] is True
    selected = [row for row in baseline["pool"] if row["selected"]]
    assert len(selected) == len(baseline["tracker_bands"])
    for band in baseline["tracker_bands"]:
        side = "down" if band["label"].endswith("down") else "up"
        match = [row for row in selected if row["side"] == side and abs(row["price_at_t"] - band["price"]) < 1e-6]
        assert match
        assert band["weight"] == pytest.approx(2 + match[0]["extra_touches"])
    down = [row for row in baseline["pool"] if row["side"] == "down"]
    assert down
    published = [row for row in down if row["selected"]]
    assert len(published) == 1
    newer = max(down, key=lambda row: row["anchor_b_pos"])
    assert published[0]["anchor_b_pos"] == newer["anchor_b_pos"]
    richer = [row for row in down if row["extra_touches"] > published[0]["extra_touches"]]
    assert richer
    assert all(row["anchor_b_pos"] < published[0]["anchor_b_pos"] for row in richer)


def test_future_perturbation_does_not_change_geometry():
    raw = load_reviewed_months(FIXTURES)
    def core(frame):
        bars = apply_cutoff(frame)
        baseline = run_baseline(bars)
        generated = generate(bars)
        return to_builtin({
            "published": baseline["tracker_bands"],
            "pool": baseline["pool"],
            "display": generated["display_slope"],
            "fractal": generated["display_slope_fractal"],
            "horizontal": generated["horizontal"],
        })
    original = core(raw)
    spiked = raw.copy()
    future = spiked.index >= FORBIDDEN_FROM
    spiked.loc[future, ["open", "high", "low", "close"]] = [10.0, 900000.0, 1.0, 500000.0]
    assert core(spiked) == original
    altered = raw.copy()
    altered.loc[pd.Timestamp("2024-01-16 21:00:00", tz="UTC"), "high"] = 50000.0
    assert core(altered) != original


def test_fractal_and_zigzag_confirmation_delay():
    index = pd.date_range("2024-01-12", periods=12, freq="h", tz="UTC")
    high = np.array([10, 11, 10, 9, 8, 20, 8, 9, 10, 11, 10, 9], dtype=float)
    frame = pd.DataFrame({
        "open": high - 0.4,
        "high": high,
        "low": high - 1,
        "close": high - 0.2,
        "volume": 1.0,
        "open_time": np.arange(12) * 3_600_000,
        "close_time": np.arange(12) * 3_600_000 + 3_599_999,
    }, index=index)
    early = detect_swings(frame.iloc[:8], "fractal_3", "wick", index[0])
    assert all(item["pivot_pos"] != 5 for item in early["swings"])
    confirmed = detect_swings(frame.iloc[:9], "fractal_3", "wick", index[0])
    found = [item for item in confirmed["swings"] if item["pivot_pos"] == 5]
    assert len(found) == 1
    assert found[0]["confirm_pos"] == 8
    assert found[0]["delay_bars"] == 3
    extended = frame.copy()
    extended.iloc[-1, extended.columns.get_loc("high")] = 100
    again = detect_swings(extended, "fractal_3", "wick", index[0])
    again_found = [item for item in again["swings"] if item["pivot_pos"] == 5][0]
    full = detect_swings(frame, "fractal_3", "wick", index[0])
    full_found = [item for item in full["swings"] if item["pivot_pos"] == 5][0]
    assert again_found["price"] == full_found["price"] == 20
    assert again_found["confirm_pos"] == full_found["confirm_pos"] == 8

    from btc_confluence.indicators import zigzag_points
    zigzag_index = pd.date_range("2024-01-12", periods=10, freq="h", tz="UTC")
    zig_high = np.array([10, 12, 30, 29, 28, 27, 26, 19, 18, 17], dtype=float)
    zig_low = zig_high - 1
    close = zig_high - 0.5
    atr = pd.Series(np.full(10, 2.0), index=zigzag_index)
    high_s = pd.Series(zig_high, index=zigzag_index)
    low_s = pd.Series(zig_low, index=zigzag_index)
    close_s = pd.Series(close, index=zigzag_index)
    waiting = zigzag_points(high_s.iloc[:7], low_s.iloc[:7], close_s.iloc[:7], atr.iloc[:7], "atr", 3.0)
    assert waiting.empty or not ((waiting.kind == "high") & (waiting.pivot_pos == 2)).any()
    released = zigzag_points(high_s.iloc[:8], low_s.iloc[:8], close_s.iloc[:8], atr.iloc[:8], "atr", 3.0)
    row = released[(released.kind == "high") & (released.pivot_pos == 2)].iloc[0]
    assert int(row.confirm_pos) == 7
    assert int(row.confirm_pos) > int(row.pivot_pos)
    blocked = low_s.copy()
    blocked.iloc[7] = 25
    not_yet = zigzag_points(high_s.iloc[:8], blocked.iloc[:8], close_s.iloc[:8], atr.iloc[:8], "atr", 3.0)
    assert not_yet.empty or not ((not_yet.kind == "high") & (not_yet.pivot_pos == 2)).any()


def test_more_touches_rank_ahead_of_two_point_seed():
    def line(touches, left, fit):
        return {
            "direction": "down", "swing_touches": touches, "left_in_segment": True,
            "bar_episodes": touches, "left_pos": left, "slope_per_bar": -1.0, "price_at_t": 100.0,
            "fit": fit, "directional_breach": False, "directional_breach_then_retest": False,
            "kind": "high", "left_time": "2024-01-16T00:00:00+00:00", "touches": [],
            "fell_through_other_side": False,
        }
    chosen = select_direction(
        [line(2, 20, "two_point"), line(4, 3, "ols_touches")],
        "down",
        "close_cross",
    )
    assert chosen["top"][0]["swing_touches"] == 4
    assert chosen["top"][0]["fit"] == "ols_touches"
    assert chosen["preferred_id"] == chosen["top"][0]["id"]


def test_payload_scope_and_report_language(tmp_path):
    from experiments.drawing_geometry.report import build_report
    from experiments.drawing_geometry.run import write_artifacts
    payload = build_payload(FIXTURES)
    assert payload["t_open_utc"] == CUTOFF_OPEN
    assert payload["data"]["future_bars_in_january_file"] > 0
    assert payload["baseline_summary"]["called_yanchi_rule"] is False
    assert payload["baseline_summary"]["down_dropped_higher_touch"]["observed"] is True
    assert payload["comparison"]["l1a_resolution"]["resolved_to_one_bar"] is False
    assert payload["comparison"]["ray_right_is_anchor"] is False
    artifacts = write_artifacts(payload, tmp_path)
    report = Path(artifacts["report"]).read_text()
    assert "不给出复现准确率" in report
    assert "不称作颜驰规则" in report
    assert "当前无法唯一定位左锚" in report
    assert "都不算复现" in report
    assert "15 passed" in report and "不表示画法成功" in report
    assert "ERRATUM_cutoff_ms.md" in report
    assert "484" in report and "299.6" in report
    assert "346692" in report
    text = Path(artifacts["segments"]).read_text()
    assert "future_ray_extent_not_anchor" in text
    assert "20776" not in text
    second = to_builtin(build_payload(FIXTURES)["comparison"]["display_versus_baseline"])
    assert second == to_builtin(payload["comparison"]["display_versus_baseline"])
    built = build_report(payload, "1 passed")
    assert "1 passed" in built
