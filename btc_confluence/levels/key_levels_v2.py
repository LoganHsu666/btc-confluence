"""Causal 1d/4h consensus zones. No retrospective touch counting."""
from dataclasses import dataclass, replace
import pandas as pd
from ..core.bars import resample_closed, period_end, tf_to_ms
from ..indicators import atr, zigzag_points


@dataclass
class KeyZone:
    identity: int
    lo: float
    hi: float
    role: int
    touches: int = 0
    testing: int = 0
    distance: float = 0.

    @property
    def price(self):
        return (self.lo + self.hi) / 2


class KeyLevelsV2:
    """Streaming state: merge endpoints, close-through flips, then held tests.

    New zones have zero tests. A test starts on overlap and completes on a later
    close >= one frozen ATR away on the approached side. A close-through cancels
    an unfinished test. Merge into nearest zone within half current 4h ATR;
    boundaries are endpoint extrema, counts retained, no transitive chaining.
    """
    def __init__(self, min_tests=2):
        if min_tests not in (2, 3):
            raise ValueError('min_tests must be 2 or 3')
        self.min_tests = min_tests
        self.zones = []

    def step(self, high, low, close, atr4, endpoints=()):
        if not pd.notna(atr4) or atr4 <= 0:
            return self.valid()
        # Existing zones are tested only after their publication.
        for z in self.zones:
            role = 1 if close > z.hi else -1 if close < z.lo else z.role
            flipped = role != z.role
            if flipped:
                z.role, z.testing = role, 0
            if z.testing:
                if z.testing * (close - (z.hi if z.testing == 1 else z.lo)) >= z.distance:
                    z.touches += 1
                    z.testing = 0
                continue
            if not flipped and low <= z.hi and high >= z.lo:
                z.testing, z.distance = z.role, atr4
        for price in endpoints:
            near = [z for z in self.zones if max(z.lo-price, price-z.hi, 0) <= .5*atr4]
            if near:
                z = min(near, key=lambda z: (abs(z.price-price), z.identity))
                z.lo, z.hi = min(z.lo, price), max(z.hi, price)
                z.testing = 0  # changed boundary requires a fresh observed test
                z.role = 1 if close > z.hi else -1 if close < z.lo else z.role
            else:
                self.zones.append(KeyZone(len(self.zones), price, price, 1 if close >= price else -1))
        return self.valid()

    def valid(self):
        return tuple(replace(z) for z in self.zones if z.touches >= self.min_tests)


def key_level_snapshots(bars, entry_tf, min_tests=2):
    """Return (4h close timestamp, immutable valid-zone snapshot) records."""
    b4 = resample_closed(bars, '4h', tf_to_ms(entry_tf), allow_partial_if_ended=False)
    a4 = atr(b4.high, b4.low, b4.close, 14)
    events = []
    for tf in ('1d', '4h'):
        b = resample_closed(bars, tf, tf_to_ms(entry_tf), allow_partial_if_ended=False)
        a = atr(b.high, b.low, b.close, 14)
        points = zigzag_points(b.high, b.low, b.close, a, 'atr', 3.)
        events.extend((period_end(pd.DatetimeIndex([e.confirm_time]), tf)[0], e.price) for e in points.itertuples())
    events.sort()
    tracker, j, snapshots = KeyLevelsV2(min_tests), 0, []
    for i, r in enumerate(b4.itertuples()):
        end = period_end(pd.DatetimeIndex([r.Index]), '4h')[0]
        prices = []
        while j < len(events) and events[j][0] <= end:
            prices.append(events[j][1]); j += 1
        snapshots.append((end, tracker.step(r.high, r.low, r.close, a4.iloc[i], prices)))
    return snapshots
