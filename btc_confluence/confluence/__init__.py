"""Width-bounded core clustering with confirmation-only attachments."""
import math
from btc_confluence.core import Zone

__all__ = ['build_zones', 'nearest_support', 'next_resistance']

def build_zones(bands, tol_pct=0.003, *, max_zone_width_pct=0.006,
                core_layers, confirm_layers, weights, tf_weights=None):
    if not math.isfinite(tol_pct) or tol_pct < 0:
        raise ValueError('tolerance must be finite and nonnegative')
    if not math.isfinite(max_zone_width_pct) or max_zone_width_pct < 0:
        raise ValueError('maximum zone width must be finite and nonnegative')
    core_layers = set(core_layers)
    confirm_layers = set(confirm_layers) - core_layers
    bands = list(bands)
    confirmations = [b for b in bands if b.layer in confirm_layers]
    groups = []
    lo = hi = None
    for b in sorted((b for b in bands if b.layer in core_layers),
                    key=lambda b: (b.lo, b.hi, b.layer, b.label)):
        # An already oversized source band cannot define a bounded zone without
        # inventing narrower bounds. Ignore it rather than clipping its geometry.
        if b.hi / b.lo - 1 > max_zone_width_pct:
            continue
        new_hi = max(hi, b.hi) if hi is not None else b.hi
        if (hi is None or b.lo > math.nextafter(hi * (1 + tol_pct), math.inf)
                or new_hi / lo - 1 > max_zone_width_pct):
            groups.append([])
            lo, hi = b.lo, b.hi
        else:
            hi = new_hi
        groups[-1].append(b)
    out = []
    for g in groups:
        lo, hi = min(b.lo for b in g), max(b.hi for b in g)
        attached = [b for b in confirmations
                    if b.lo <= math.nextafter(hi * (1 + tol_pct), math.inf)
                    and b.hi >= math.nextafter(lo * (1 - tol_pct), -math.inf)]
        members = g + attached
        layers = tuple(sorted({b.layer for b in members}))
        out.append(Zone(lo, hi, (lo + hi) / 2, layers,
                        tuple(sorted({b.label for b in members})),
                        len(set(layers) & core_layers),
                        len(set(layers) & confirm_layers),
                        float(sum(weights.get(layer, 1. if layer == 'range' else 0.) *
                                  (max((1. if layer == 'liquidation' else tf_weights.get(b.tf, 1.))
                                       for b in members if b.layer == layer)
                                   if tf_weights is not None else 1.)
                                  for layer in layers))))
    return out

def nearest_support(zones, price, min_core_hits):
    return max((z for z in zones if z.core_hits>=min_core_hits and z.center<=price),key=lambda z:z.center,default=None)

def next_resistance(zones, price, min_core_hits):
    return min((z for z in zones if z.core_hits>=min_core_hits and z.center>price),key=lambda z:z.center,default=None)

from .quality import zone_quality, ZoneHistoryTracker
__all__ += ['zone_quality', 'ZoneHistoryTracker']
