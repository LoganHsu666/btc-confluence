"""R2-E1 guards. A pass is not a drawing success and unknown is not a hit."""
from pathlib import Path

import pandas as pd
import pytest

from experiments.drawing_geometry.round2.evaluate import apply_seed_policy, claim_in_set, evaluate_btc
from experiments.drawing_geometry.round2.load import (
    FIXTURES,
    FrozenCaseError,
    SourceError,
    load_btc_closed,
    load_doge_spot,
    microseconds_match_milliseconds,
    read_kline,
    refuse_frozen,
    verify_manifest,
)


def test_manifest_hash_is_locked_before_metrics():
    manifest, digest = verify_manifest()
    assert digest == (Path(__file__).resolve().parents[2] / "experiments/drawing_geometry/round2/MANIFEST_SHA256.txt").read_text().split()[0]
    assert manifest["cand_s2_two_segment_detector"] == "disabled"
    assert manifest["in_set_policy"] == "unknown"
    assert manifest["twelve_hour_market_score"] == "not_computed"
    assert manifest["btc_479905"]["closed_bar_rule"].startswith("include a bar only when close_time")
    assert manifest["pixel_mapping"] == "not_measured"


def test_frozen_ids_are_refused():
    manifest, _ = verify_manifest()
    for name in ("346692", "887678", "307859"):
        with pytest.raises(FrozenCaseError):
            refuse_frozen(name, manifest)


def test_spot_and_perpetual_mix_is_refused():
    manifest, _ = verify_manifest()
    um = FIXTURES / "csv" / "DOGEUSDT-1h-2025-03.csv"
    spot = FIXTURES / "csv" / "SPOT-DOGEUSDT-1h-2025-03.csv"
    with pytest.raises(SourceError):
        read_kline(um, manifest, expect_unit="milliseconds", venue="binance_spot")
    with pytest.raises(SourceError):
        read_kline(spot, manifest, expect_unit="microseconds", venue="binance_um_futures")


def test_microseconds_and_milliseconds_are_the_same_cutoff():
    manifest, _ = verify_manifest()
    text = (FIXTURES / "csv" / "SPOT-DOGEUSDT-1h-2025-03.csv").read_text().splitlines()
    row = next(line for line in text if line.startswith("1742572800000000,"))
    open_us, close_us = int(row.split(",")[0]), int(row.split(",")[6])
    assert microseconds_match_milliseconds(open_us, close_us, manifest)
    assert open_us != manifest["doge"]["last_completed_open_ms"]
    bars = load_doge_spot(manifest)
    assert int(bars["open_time"].iloc[-1]) == 1742572800000
    assert int(bars["close_time"].iloc[-1]) == 1742576399999
    assert abs(float(bars["close"].iloc[-1]) - 0.16743) < 1e-12


def test_two_point_seeds_survive_a_future_blank_endpoint():
    manifest, _ = verify_manifest()
    assert manifest["future_blank_endpoint_rejects_two_point"] is False
    lines = [{"fit": "two_point", "direction": "down", "note": "right end would lie in blank space"}]
    assert apply_seed_policy(lines, manifest) == lines


def test_set_inflation_cannot_claim_a_hit():
    assert claim_in_set("unknown") == "unknown"
    with pytest.raises(RuntimeError, match="in_set"):
        claim_in_set("all_true")


def test_future_perturbation_does_not_change_doge_output():
    from experiments.drawing_geometry.round2.evaluate import evaluate_doge
    manifest, _ = verify_manifest()
    original = load_doge_spot(manifest)
    first = evaluate_doge(original, manifest)["display"]["candidates"]
    spiked_source = original.copy()
    # Bars after the cutoff are absent. Adding them and then applying the same cutoff must not change the set.
    extra_time = pd.Timestamp("2025-03-21 17:00:00", tz="UTC")
    extra = original.iloc[[-1]].copy()
    extra.index = pd.DatetimeIndex([extra_time])
    extra["open_time"] = 1742576400000
    extra["close_time"] = 1742579999999
    extra["high"] = 5.0
    extra["low"] = 0.01
    extra["close"] = 4.0
    contaminated = pd.concat([original, extra])
    kept = contaminated[contaminated["open_time"] <= manifest["doge"]["last_completed_open_ms"]]
    second = evaluate_doge(kept, manifest)["display"]["candidates"]
    assert second == first


def test_incomplete_bar_official_close_does_not_leak():
    manifest, _ = verify_manifest()
    closed, incomplete = load_btc_closed(manifest)
    shot = manifest["btc_479905"]["screenshot_epoch_ms"]
    assert int(incomplete["close_time"].iloc[0]) > shot
    assert manifest["btc_479905"]["incomplete_bar_open_ms"] not in set(closed["open_time"])
    first = evaluate_btc(closed, manifest, provisional=False)["display"]["candidates"]
    leaked = pd.concat([closed, incomplete])
    leaked.loc[incomplete.index[0], "close"] = 1.0
    leaked.loc[incomplete.index[0], "high"] = 200000.0
    leaked.loc[incomplete.index[0], "low"] = 1.0
    again = leaked[leaked["close_time"] < shot]
    second = evaluate_btc(again, manifest, provisional=False)["display"]["candidates"]
    assert second == first
    assert int(again["open_time"].max()) != manifest["btc_479905"]["incomplete_bar_open_ms"]


def test_r2e1_report_marks_unknown_and_skips_twelve_hour(tmp_path):
    from experiments.drawing_geometry.round2.evaluate import run_locked
    from experiments.drawing_geometry.round2.report_r2 import build_report
    manifest, digest = verify_manifest()
    result = run_locked()
    assert result["manifest_sha256"] == digest
    assert result["doge"]["in_set"] == "unknown"
    assert result["btc_479905_closed"]["in_set"] == "unknown"
    assert result["btc_479905_closed"]["top1_accuracy"] == "not_computed"
    assert result["twelve_hour_market_score"] == "not_computed"
    assert result["btc_479905_closed"]["incomplete_bar_excluded"] is True
    assert result["btc_479905_closed"]["last_open_ms"] != manifest["btc_479905"]["incomplete_bar_open_ms"]
    assert result["btc_479905_provisional"]["provisional"] is True
    assert result["doge"]["cand_s2"] == "disabled"
    text = build_report(result, manifest)
    assert "unknown 不是命中" in text or "unknown 不是这个判断" in text or "不能写成他的线已经 in_set" in text
    assert "12 小时不做行情级评分" in text
    assert "不表示画法成功" in text
    (tmp_path / "REPORT_R2.md").write_text(text)
