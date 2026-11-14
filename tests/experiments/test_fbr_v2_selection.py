from scripts.run_fbr_v2_study import choose


def record(n, ret, trades=40):
    return dict(config=dict(min_tests=n),metrics=dict(total_return=ret,trades=trades))


def test_only_two_three_tests_selected_using_training_metrics():
    two=record(2,.10);three=record(3,.115)
    assert choose([two,three]) is two
    assert choose([two,record(3,.13)])['config']['min_tests']==3
    assert choose([two,record(3,1.,2)]) is two
    assert choose([record(2,-.2,1),record(3,-.1,2)])['config']['min_tests']==3
