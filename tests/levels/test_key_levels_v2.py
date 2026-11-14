import numpy as np
import pandas as pd
import pytest
from btc_confluence.levels.key_levels_v2 import KeyLevelsV2, key_level_snapshots
from btc_confluence.core.config import load_config
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy


def test_held_tests_flip_merge_and_snapshot():
    t=KeyLevelsV2(2)
    assert t.step(104,102,103,2,[100]) == ()
    # First enter, then leave on later close; sustained contact counts once.
    t.step(101,99,100,2)
    t.step(101,99,100,2)
    assert t.step(103,101,102,2) == ()
    assert t.zones[0].touches == 1
    t.step(101,99,100,2)
    snap=t.step(103,101,102,2)
    assert snap[0].touches == 2 and snap[0].role == 1
    flipped=t.step(100,97,98,2)
    assert flipped[0].touches == 2 and flipped[0].role == -1
    assert snap[0].role == 1  # copies cannot rewrite prior history
    t.step(100,98,99,2,[101])
    assert len(t.zones)==1 and t.zones[0].hi==101
    assert t.zones[0].touches==2
    t.step(110,108,109,2,[105])
    assert len(t.zones)==2


def test_three_tests_and_failed_hold():
    t=KeyLevelsV2(3); t.step(104,102,103,2,[100])
    t.step(101,99,100,2);t.step(100,97,98,2)
    assert t.zones[0].touches==0  # broken support is not a held test
    for _ in range(3):
        t.step(101,99,100,2); t.step(99,97,98,2)
    assert t.valid()[0].touches==3
    with pytest.raises(ValueError): KeyLevelsV2(4)


def synthetic():
    idx=pd.date_range('2020-01-01',periods=2400,freq='4h',tz='UTC')
    c=100+15*np.sin(np.arange(len(idx))/10)+3*np.sin(np.arange(len(idx))/2)
    return pd.DataFrame(dict(open=c,high=c+1,low=c-1,close=c,volume=1.),index=idx)


def test_no_lookahead_snapshots_and_signals():
    b=synthetic();prefix=b.iloc[:1800]
    full=key_level_snapshots(b,'4h',2)
    short=key_level_snapshots(prefix,'4h',2)
    assert short==full[:len(short)]
    assert any(z for _,z in short)
    changed=b.copy();changed.iloc[1800:,changed.columns.get_loc('close')]*=2
    assert key_level_snapshots(changed,'4h',2)[:len(short)]==short
    c=dict(load_config()['false_breakdown_reclaim'],entry_tf='4h',level_tfs=['1d','4h'],direction_tf='1d',level_generator='v2')
    a=FalseBreakdownReclaimStrategy(c).generate_signals(b)
    p=FalseBreakdownReclaimStrategy(c).generate_signals(prefix)
    pd.testing.assert_frame_equal(a.loc[a.index<=prefix.index[-1]],p)


def test_legacy_default_unchanged():
    b=synthetic(); c=dict(load_config()['false_breakdown_reclaim'],entry_tf='4h',level_tfs=['1d','4h'])
    a=FalseBreakdownReclaimStrategy(c).generate_signals(b)
    p=FalseBreakdownReclaimStrategy(dict(c,level_generator='legacy')).generate_signals(b)
    pd.testing.assert_frame_equal(a,p)
