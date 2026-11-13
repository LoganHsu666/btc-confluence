from btc_confluence.core import LevelBand
from btc_confluence.confluence import *

def band(p,layer,lo=None,hi=None):
    return LevelBand(p,p if lo is None else lo,p if hi is None else hi,layer,layer)

def test_bounded_core_distinct_layers_confirm_only():
    kwargs=dict(core_layers=['vegas','fibonacci'],confirm_layers=['volume_profile','liquidation'],weights={'vegas':1,'fibonacci':1,'volume_profile':.5})
    assert build_zones([band(100,'volume_profile')],**kwargs)==[]
    zones=build_zones([band(100,'vegas'),band(100.29,'vegas'),band(100.58,'fibonacci'),band(100.8,'volume_profile'),band(110,'vegas')],**kwargs)
    assert len(zones)==2
    z=zones[0]
    assert (z.core_hits,z.confirm_hits,z.score)==(2,1,2.5)
    assert nearest_support(zones,105,2)==z
    assert next_resistance(zones,99,2)==z
    assert next_resistance(zones,105,2) is None
    assert build_zones([band(100,'vegas',90,110)],**kwargs)==[]

def test_tolerance_boundary_and_confirm_weight():
    kw=dict(core_layers=['vegas'],confirm_layers=['liquidation'],weights={'vegas':1,'liquidation':.5})
    zs=build_zones([band(100,'vegas'),band(100.3,'liquidation')],**kw)
    assert len(zs)==1 and zs[0].score==1.5
    zs=build_zones([band(100,'vegas'),band(100.301,'liquidation')],**kw)
    assert len(zs)==1 and zs[0].score==1


def test_confirmations_cannot_bridge_or_expand_core_zones():
    kw = dict(core_layers=['vegas', 'fibonacci'],
              confirm_layers=['volume_profile', 'liquidation'],
              weights={'vegas': 1, 'fibonacci': 2, 'volume_profile': .5, 'liquidation': .25})
    core = [band(100, 'vegas'), band(101, 'fibonacci')]
    zones = build_zones(core + [band(100.5, 'volume_profile', 99, 102),
                               band(100, 'liquidation'), band(120, 'unknown')], **kw)
    assert [(z.lo, z.hi) for z in zones] == [(100, 100), (101, 101)]
    assert zones[0].layers == ('liquidation', 'vegas', 'volume_profile')
    assert zones[0].confirm_hits == 2 and zones[0].score == 1.75
    assert zones[1].layers == ('fibonacci', 'volume_profile')
    assert zones[1].confirm_hits == 1 and zones[1].score == 2.5
    assert 'volume_profile' in zones[0].labels
    assert build_zones([band(100, 'liquidation'), band(100, 'unknown')], **kw) == []


def test_width_cap_breaks_core_chains():
    kw = dict(core_layers=['vegas'], confirm_layers=[], weights={})
    points = [band(100 * 1.002 ** i, 'vegas') for i in range(20)]
    for cap in (0, .003, .006, .01):
        zones = build_zones(points, max_zone_width_pct=cap, **kw)
        assert all(z.hi / z.lo - 1 <= cap for z in zones)
        assert len(zones) > 1
    assert len(build_zones(points[:3], max_zone_width_pct=.003, **kw)) == 2


def test_confirmation_overlap_on_both_sides():
    kw = dict(core_layers=['vegas'], confirm_layers=['volume_profile'], weights={})
    for price, expected in [(99.7, 1), (99.699, 0), (100.3, 1), (100.301, 0)]:
        z, = build_zones([band(100, 'vegas'), band(price, 'volume_profile')], **kw)
        assert z.confirm_hits == expected
        assert (z.lo, z.hi) == (100, 100)
