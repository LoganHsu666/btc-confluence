import json
import pandas as pd
import pytest
from btc_confluence.core import LevelBand, Zone, resample_closed, align_htf_to_base

def test_contracts():
    json.dumps(LevelBand(1,1,1,'vegas','x').to_dict(),allow_nan=False)
    json.dumps(Zone(1,2,1.5,('vegas',),('x',),1,0,1).to_dict(),allow_nan=False)
    with pytest.raises(ValueError):
        LevelBand(3,1,2,'x','x')

def test_closed_and_alignment_prefixes():
    idx=pd.date_range('2024-01-01',periods=30,freq='5min',tz='UTC')
    bars=pd.DataFrame({c:range(30) for c in ['open','high','low','close','volume']},index=idx)
    full=resample_closed(bars,'1h')
    aligned=align_htf_to_base(full,idx,'1h')
    assert aligned.iloc[:11].close.isna().all()
    assert aligned.iloc[11].close==11
    assert len(full)==2
    for k in range(1,31):
        small=resample_closed(bars.iloc[:k],'1h')
        pd.testing.assert_frame_equal(align_htf_to_base(small,idx[:k],'1h'),aligned.iloc[:k],check_dtype=False)
    missing=bars.drop(idx[3])
    assert len(resample_closed(missing.iloc[:11],'1h',allow_partial_if_ended=False))==0
    assert len(resample_closed(missing.iloc[:11],'1h'))==1
