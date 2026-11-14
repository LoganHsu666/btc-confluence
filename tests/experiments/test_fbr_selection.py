from scripts.run_fbr_study import select


def record(name, ret, trades=40, dow=False, guard=0.):
    return dict(id=name, config=dict(entry_tf='1h', direction_filter=dow, min_stop_pct=guard),
                metrics=dict(total_return=ret, trades=trades))


def test_is_selection_prefers_simplest_within_tolerance():
    settings = dict(min_is_trades=30, simplicity_tolerance=.02)
    candidates = [record('simple', .10), record('complex', .115, dow=True, guard=.005),
                  record('too_few', 2., trades=1)]
    assert select(candidates, settings)['id'] == 'simple'
    assert select([record('simple', .08), candidates[1]], settings)['id'] == 'complex'
