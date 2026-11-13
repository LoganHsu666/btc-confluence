"""Strategy-independent, next-open research simulator."""
from dataclasses import dataclass
import numpy as np
import pandas as pd

__all__ = ['BacktestResult', 'run_backtest', 'compute_metrics']


def _clean(x):
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    if isinstance(x, pd.Timestamp):
        return x.isoformat()
    if isinstance(x, np.generic):
        x = x.item()
    if isinstance(x, float) and not np.isfinite(x):
        return None
    return x


@dataclass
class BacktestResult:
    trades: pd.DataFrame
    equity: pd.Series
    meta: dict

    def to_dict(self):
        return _clean({'trades': self.trades.to_dict('records'),
                      'equity': [{'time': t, 'equity': v} for t, v in self.equity.items()], 'meta': self.meta})


TRADE_COLUMNS = ['signal_time', 'entry_time', 'entry', 'exit_time', 'exit', 'side', 'qty',
                 'stop', 'take_profit', 'pnl', 'pnl_pct', 'r_multiple', 'fees', 'exit_reason',
                 'bars_held', 'confidence', 'layers', 'detail']


def run_backtest(bars, signals, risk_cfg, start=None, end=None):
    cfg = risk_cfg
    if cfg.get('max_open_positions', 1) != 1:
        raise ValueError('only one position is supported')
    if not bars.index.is_unique or not bars.index.is_monotonic_increasing or not signals.index.is_unique:
        raise ValueError('bars must be ordered and timestamps unique')
    initial = float(cfg['initial_capital'])
    fee, slip = cfg['fee_rate'], cfg['slippage_rate']
    window = bars.loc[(bars.index >= pd.Timestamp(start) if start is not None else np.ones(len(bars), bool)) &
                      (bars.index < pd.Timestamp(end) if end is not None else np.ones(len(bars), bool))]
    cash, position, records, values = initial, None, [], []
    sigs = signals.to_dict('index')
    for i, (t, bar) in enumerate(window.iterrows()):
        # A candidate from the immediately preceding actual bar only.
        pos = bars.index.get_loc(t)
        previous = bars.index[pos-1] if pos else None
        s = sigs.get(previous) if previous is not None and (start is None or previous >= pd.Timestamp(start)) else None
        if position is None and s is not None:
            side = int(s['side'])
            raw = float(bar.open)
            entry = raw * (1 + side*slip)
            stop, tp = float(s['stop']), float(s['take_profit'])
            if side*(raw-stop) > 0 and side*(tp-raw) > 0 and side*(entry-stop) > 0 and side*(tp-entry) > 0:
                qty = cash/(entry*(1+fee))
                if cfg['sizing'] == 'risk_pct':
                    qty = min(qty, cash*cfg['risk_pct']/abs(entry-stop))
                elif cfg['sizing'] != 'full':
                    raise ValueError('unknown sizing')
                position = dict(s, signal_time=previous, entry_time=t, entry=entry, qty=qty,
                                entry_equity=cash, entry_i=i, entry_fee=qty*entry*fee)
                cash -= position['entry_fee']
        if position is not None:
            p = position
            side, stop, tp = p['side'], p['stop'], p['take_profit']
            stop_hit = bar.low <= stop if side == 1 else bar.high >= stop
            tp_hit = bar.high >= tp if side == 1 else bar.low <= tp
            price, reason = None, None
            if stop_hit:
                price = min(bar.open, stop) if side == 1 else max(bar.open, stop)
                reason = 'stop'
            elif tp_hit:
                price, reason = tp, 'take_profit'
            elif i == len(window)-1:
                price, reason = bar.close, 'end_of_window'
            if price is not None:
                exit_price = float(price)*(1-side*slip)
                exit_fee = p['qty']*exit_price*fee
                gross = side*p['qty']*(exit_price-p['entry'])
                cash += gross-exit_fee
                pnl = gross-exit_fee-p['entry_fee']
                record = {k: p.get(k) for k in TRADE_COLUMNS}
                record.update(exit_time=t, exit=exit_price, pnl=pnl, pnl_pct=pnl/p['entry_equity'],
                              r_multiple=pnl/(p['qty']*abs(p['entry']-stop)), fees=p['entry_fee']+exit_fee,
                              exit_reason=reason, bars_held=i-p['entry_i']+1)
                records.append(record)
                position = None
        mark = cash if position is None else cash+position['side']*position['qty']*(bar.close-position['entry'])
        values.append(float(mark))
    equity = pd.Series(values, index=window.index, name='equity', dtype=float)
    trades = pd.DataFrame(records, columns=TRADE_COLUMNS)
    return BacktestResult(trades, equity, {'initial_capital': initial, 'metrics': compute_metrics(trades, equity, initial)})


def compute_metrics(trades, equity, initial_capital):
    pnl = trades['pnl'].astype(float) if len(trades) else pd.Series(dtype=float)
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    r = trades['r_multiple'].astype(float) if len(trades) else pd.Series(dtype=float)
    curve = np.r_[initial_capital, equity.to_numpy(dtype=float)]
    dd = 1-curve/np.maximum.accumulate(curve)
    monthly, previous = [], initial_capital
    if len(equity):
        for t, value in equity.tz_convert('UTC').resample('ME').last().dropna().items():
            monthly.append({'month': t.strftime('%Y-%m'), 'return': float(value/previous-1)})
            previous = value
    returns = [x['return'] for x in monthly]
    return _clean(dict(trades=len(pnl), win_rate=float((pnl > 0).mean()) if len(pnl) else 0.,
                      payoff_ratio=float(wins.mean()/abs(losses.mean())) if len(wins) and len(losses) else None,
                      profit_factor=float(wins.sum()/abs(losses.sum())) if len(losses) else None,
                      total_return=float(curve[-1]/initial_capital-1), max_drawdown=float(dd.max()),
                      total_r=float(r.sum()), avg_r=float(r.mean()) if len(r) else 0.,
                      expectancy=float(pnl.mean()) if len(pnl) else 0., monthly_returns=monthly,
                      pct_positive_months=float(np.mean(np.array(returns)>0)) if returns else 0.,
                      monthly_return_std=float(np.std(returns)) if returns else 0.))
