import pandas as pd
from btc_confluence.experiments import ExperimentRegistry


def test_save_and_list(tmp_path):
    r = ExperimentRegistry(tmp_path / "reg", tmp_path)
    rid = r.save_run("t", {"a": 1}, {"summary": {"trades": 3, "total_return": float("nan")}}, {"x.y": 2},
                     artifacts={"trades.csv": pd.DataFrame({"a": [1]})})
    runs = r.list_runs()
    assert runs[0]["run_id"] == rid and runs[0]["headline"]["trades"] == 3
    assert r.load_run(rid)["metrics"]["summary"]["total_return"] is None
