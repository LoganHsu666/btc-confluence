"""Analytics over public trades/equity contracts."""
import numpy as np
import pandas as pd

__all__ = ['risk_report']


def risk_report(trades, equity):
    wins = losses = max_wins = max_losses = 0
    for p in trades.get('pnl', []):
        wins = wins+1 if p > 0 else 0
        losses = losses+1 if p < 0 else 0
        max_wins, max_losses = max(max_wins, wins), max(max_losses, losses)
    worst_day = None
    if len(trades):
        daily = trades.assign(day=pd.to_datetime(trades.exit_time, utc=True).dt.floor('D')).groupby('day').pnl.sum()
        t = daily.idxmin()
        worst_day = {'date': t.isoformat(), 'pnl': float(daily[t])}
    duration = {'bars': 0, 'days': 0., 'start': None, 'end': None}
    exposure = np.zeros(len(equity), dtype=bool)
    for row in trades.itertuples():
        exposure |= (equity.index >= row.entry_time) & (equity.index <= row.exit_time)
    if len(equity):
        values = equity.to_numpy(float)
        peak, peak_i = values[0], 0
        underwater = False
        for i, value in enumerate(values):
            if value < peak:
                underwater = True
            # Include the recovery bar for completed drawdowns; for an open
            # drawdown report the observed endpoint rather than inventing a date.
            if underwater and i-peak_i > duration['bars']:
                duration = {'bars': i-peak_i, 'days': (equity.index[i]-equity.index[peak_i]).total_seconds()/86400,
                            'start': equity.index[peak_i].isoformat(), 'end': equity.index[i].isoformat()}
            if value >= peak:
                peak, peak_i, underwater = value, i, False
        dd = 100*(1-values/np.maximum.accumulate(values))
    else:
        dd = np.array([0.])
    return dict(max_consecutive_losses=max_losses, max_consecutive_wins=max_wins, worst_day=worst_day,
                worst_trade=float(trades.pnl.min()) if len(trades) else None,
                longest_drawdown_duration=duration, time_in_market_pct=float(exposure.mean()*100) if len(exposure) else 0.,
                avg_bars_held=float(trades.bars_held.mean()) if len(trades) else 0., ulcer_index=float(np.sqrt(np.mean(dd**2))))
