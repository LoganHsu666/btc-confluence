"""Shared immutable research contracts; decision timestamps denote bar opens."""
from dataclasses import asdict, dataclass
from typing import Protocol, runtime_checkable
import pandas as pd

SIGNAL_COLUMNS = ('side', 'ref_price', 'stop', 'take_profit', 'confidence', 'layers', 'detail')
BAR_COLUMNS = ('open', 'high', 'low', 'close', 'volume')

@dataclass(frozen=True)
class LevelBand:
    price: float
    lo: float
    hi: float
    layer: str
    label: str
    weight: float = 1.0
    side: str = 'both'
    tf: str = ''

    def __post_init__(self):
        import math
        if not all(math.isfinite(x) for x in (self.price, self.lo, self.hi, self.weight)):
            raise ValueError('band values must be finite')
        if not self.lo <= self.price <= self.hi or self.weight < 0:
            raise ValueError('invalid band bounds or weight')

    def to_dict(self):
        return asdict(self)

@dataclass(frozen=True)
class Zone:
    lo: float
    hi: float
    center: float
    layers: tuple[str, ...]
    labels: tuple[str, ...]
    core_hits: int
    confirm_hits: int
    score: float

    def to_dict(self):
        out = asdict(self)
        out['layers'], out['labels'] = list(self.layers), list(self.labels)
        return out

@runtime_checkable
class Strategy(Protocol):
    name: str
    def generate_signals(self, bars: pd.DataFrame, aux: dict) -> pd.DataFrame: ...

@runtime_checkable
class SignalReviewer(Protocol):
    """Optional deterministic candidate review; no model or network implementation."""
    name: str
    def review(self, candidate: dict, context: dict) -> dict: ...
