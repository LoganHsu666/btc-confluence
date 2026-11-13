"""Regression checks for trial accounting and level-selected DSR lookup."""
from types import SimpleNamespace
import numpy as np
import pandas as pd
from scripts.run_study import overfit_section


def test_overfit_counts_ablation_and_finds_level_selected_row():
    returns = pd.Series(np.random.default_rng(4).normal(.001, .01, 80))
    ov = {'mtf.entry_tf': '15m'}
    study = SimpleNamespace(n_combos=1, rows=[{'overrides': ov, 'stage': 'final', 'complexity': 2}],
                            daily={0: {'is': returns, 'oos': returns}})
    out = overfit_section({'overfit': {'reality_check': {'enabled': False}}}, study,
                          {'selected_overrides': {**ov, 'pivots.method': 'dow'}, 'level_step': {'n_variants': 14}},
                          {'overrides': ov}, {'is': {'n_variants_tested': 37}}, SimpleNamespace(skip_robustness=True))
    assert out['n_tests_total'] == 52
    assert out['deflated_sharpe_is_selected'] is not None
    assert out['psr_oos_selected'] is not None
