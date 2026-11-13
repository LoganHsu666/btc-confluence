"""Single-linkage interval clustering with distinct-layer scoring."""
import math
from btc_confluence.core import Zone

__all__ = ['build_zones', 'nearest_support', 'next_resistance']

def build_zones(bands, tol_pct=0.003, *, core_layers, confirm_layers, weights):
    if tol_pct < 0:
        raise ValueError('tolerance must be nonnegative')
    groups=[]
    hi=None
    for b in sorted(bands,key=lambda b:(b.lo,b.hi,b.layer,b.label)):
        if hi is None or b.lo > math.nextafter(hi*(1+tol_pct), math.inf):
            groups.append([])
            hi=b.hi
        else:
            hi=max(hi,b.hi)
        groups[-1].append(b)
    out=[]
    for g in groups:
        layers=tuple(sorted({b.layer for b in g}))
        core=set(layers)&set(core_layers)
        if not core:
            continue
        lo,hi=min(b.lo for b in g),max(b.hi for b in g)
        out.append(Zone(lo,hi,(lo+hi)/2,layers,tuple(sorted({b.label for b in g})),len(core),
                        len((set(layers)&set(confirm_layers))-set(core_layers)),
                        float(sum(weights.get(layer,0.) for layer in layers))))
    return out

def nearest_support(zones, price, min_core_hits):
    return max((z for z in zones if z.core_hits>=min_core_hits and z.center<=price),key=lambda z:z.center,default=None)

def next_resistance(zones, price, min_core_hits):
    return min((z for z in zones if z.core_hits>=min_core_hits and z.center>price),key=lambda z:z.center,default=None)
