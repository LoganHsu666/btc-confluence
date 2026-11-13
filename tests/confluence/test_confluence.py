from btc_confluence.core import LevelBand
from btc_confluence.confluence import *

def band(p,layer,lo=None,hi=None):
    return LevelBand(p,p if lo is None else lo,p if hi is None else hi,layer,layer)

def test_linkage_distinct_layers_confirm_only():
    kwargs=dict(core_layers=['vegas','fibonacci'],confirm_layers=['volume_profile','liquidation'],weights={'vegas':1,'fibonacci':1,'volume_profile':.5})
    assert build_zones([band(100,'volume_profile')],**kwargs)==[]
    zones=build_zones([band(100,'vegas'),band(100.29,'vegas'),band(100.58,'fibonacci'),band(100.8,'volume_profile'),band(110,'vegas')],**kwargs)
    assert len(zones)==2
    z=zones[0]
    assert (z.core_hits,z.confirm_hits,z.score)==(2,1,2.5)
    assert nearest_support(zones,105,2)==z
    assert next_resistance(zones,99,2)==z
    assert next_resistance(zones,105,2) is None
    assert len(build_zones([band(100,'vegas',90,110),band(109,'fibonacci',108,111)],**kwargs))==1

def test_tolerance_boundary_and_confirm_weight():
    kw=dict(core_layers=['vegas'],confirm_layers=['liquidation'],weights={'vegas':1,'liquidation':.5})
    zs=build_zones([band(100,'vegas'),band(100.3,'liquidation')],**kw)
    assert len(zs)==1 and zs[0].score==1.5
    zs=build_zones([band(100,'vegas'),band(100.301,'liquidation')],**kw)
    assert len(zs)==1 and zs[0].score==1
