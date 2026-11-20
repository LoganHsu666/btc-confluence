"""Run the locked R2-E1 evaluation and write artifacts."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from experiments.drawing_geometry.run import to_builtin

from .evaluate import run_locked
from .load import load_btc_closed, load_doge_spot, verify_manifest
from .plot_r2 import btc_figure, doge_figure
from .report_r2 import build_report


def main(argv=None) -> None:
    parser = argparse.ArgumentParser(description="R2-E1 locked candidate-set evaluation")
    parser.add_argument("--out", default="/workspace/artifacts/drawing_geometry_r2")
    args = parser.parse_args(argv)
    out = Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    manifest, digest = verify_manifest()
    result = run_locked()
    if result["manifest_sha256"] != digest:
        raise RuntimeError("run hash drifted from the pre-run manifest")
    doge_bars = load_doge_spot(manifest)
    closed, _ = load_btc_closed(manifest)
    doge_path = out / "doge_candidates.png"
    btc_path = out / "btc479905_closed.png"
    doge_figure(doge_path, doge_bars, result["doge"], manifest)
    btc_figure(btc_path, closed, result["btc_479905_closed"])
    report_path = out / "REPORT_R2.md"
    report_path.write_text(build_report(result, manifest))
    payload = {
        "manifest_sha256": digest,
        "in_set": "unknown",
        "doge": result["doge"],
        "btc_479905_closed": result["btc_479905_closed"],
        "btc_479905_provisional": result["btc_479905_provisional"],
        "btc_247712_consistency": result["btc_247712_consistency"],
        "twelve_hour_market_score": "not_computed",
        "pixel_mapping": "not_measured",
    }
    (out / "candidates.json").write_text(json.dumps(to_builtin(payload), ensure_ascii=False, indent=2) + "\n")
    (out / "manifest_sha256.txt").write_text(digest + "\n")
    print(json.dumps({
        "report": str(report_path),
        "doge_figure": str(doge_path),
        "btc_figure": str(btc_path),
        "candidates": str(out / "candidates.json"),
        "manifest_sha256": digest,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
