"""The reference addendum must not change the locked candidate set."""
import hashlib
from pathlib import Path

from experiments.drawing_geometry.round2.load import verify_manifest
from experiments.drawing_geometry.round2.reference_compare import (
    CANDIDATES_PATH,
    CANDIDATES_SHA256,
    verify_bundle,
    write_outputs,
)


def test_bundle_files_match_manifest_and_prior_hashes(tmp_path):
    rows = verify_bundle()
    assert len(rows) == 12
    manifest, digest = verify_manifest()
    assert digest == "0244c417b437c8f268da022da2a7042040d09e424229c485a88493e05103d29d"
    assert manifest["cand_s2_two_segment_detector"] == "disabled"
    before = hashlib.sha256(CANDIDATES_PATH.read_bytes()).hexdigest()
    assert before == CANDIDATES_SHA256
    written = write_outputs(tmp_path)
    after = hashlib.sha256(CANDIDATES_PATH.read_bytes()).hexdigest()
    assert after == before
    text = Path(written["report"]).read_text()
    assert "in_set" in text and "unknown" in text
    assert "不是 selected" in text
    assert "111" in text or "轴标签" in text
    assert Path("/workspace/artifacts/drawing_geometry_r2/doge_candidates.png").is_file()
    assert Path("/workspace/artifacts/drawing_geometry_r2/btc479905_closed.png").is_file()
