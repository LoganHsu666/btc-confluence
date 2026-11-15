"""Shared conservative OHLC fill rules and explicit research cost assumptions."""
def stop_target(bar, stop, target, side=1):
    """Stop first on an ambiguous candle; gap-through stops fill at its open."""
    stop_hit = bar.low <= stop if side == 1 else bar.high >= stop
    target_hit = bar.high >= target if side == 1 else bar.low <= target
    if stop_hit:
        return (min(bar.open,stop) if side == 1 else max(bar.open,stop)), 'stop'
    if target_hit:
        return target, 'take_profit'
    return None, None


def fill_price(price, side, slippage, entering=False):
    return float(price)*(1+(1 if entering else -1)*side*slippage)
