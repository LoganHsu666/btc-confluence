"""Strategy-independent, next-open research simulator."""
from dataclasses import dataclass
import numpy as np
import pandas as pd
from ..core.bars import tf_to_ms
from .execution import fill_price, stop_target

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
                 'bars_held', 'funding', 'confidence', 'layers', 'detail', 'partial_exits']


def run_backtest(bars, signals, risk_cfg, start=None, end=None, *, intrabar_bars=None, bar_timeframe=None, funding_rates=None):
    if intrabar_bars is not None and bar_timeframe is None:
        raise ValueError('bar_timeframe is required with intrabar_bars')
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
    consumed_zones = set()
    funding = {} if funding_rates is None else funding_rates.to_dict()
    step = pd.Timedelta(milliseconds=tf_to_ms(bar_timeframe)) if bar_timeframe else (bars.index.to_series().diff().dropna().min() if len(bars) > 1 else None)
    if funding and step is not None and any((t-bars.index[0]) % step != pd.Timedelta(0) for t in funding if bars.index[0] <= t <= bars.index[-1]):
        raise ValueError('funding settlements must align with bar opens; use a finer timeframe')
    funding_events = sorted((t, rate) for t, rate in funding.items() if len(window) and t >= window.index[0])
    funding_i = 0
    first_pos = bars.index.get_loc(window.index[0]) if len(window) else 0
    for i, bar in enumerate(window.itertuples()):
        t = bar.Index
        settled_rate = 0.
        while funding_i < len(funding_events) and funding_events[funding_i][0] <= t:
            settled_rate += funding_events[funding_i][1]
            funding_i += 1
        if position is not None and settled_rate:
            cost = position['side']*position['qty']*position['remaining']*float(bar.open)*float(settled_rate)
            cash -= cost
            position['funding'] += cost
        # A candidate from the immediately preceding actual bar only.
        pos = first_pos+i
        previous = bars.index[pos-1] if pos else None
        s = sigs.get(previous) if previous is not None and (start is None or previous >= pd.Timestamp(start)) else None
        if position is None and s is not None and s.get('no_reentry_zone_id') not in consumed_zones:
            side = int(s['side'])
            raw = float(bar.open)
            entry = fill_price(raw, side, slip, entering=True)
            stop, tp = float(s['stop']), float(s['take_profit'])
            if cash > 0 and abs(entry-stop)/entry >= float(s.get('min_stop_pct', 0.)) and side*(raw-stop) > 0 and side*(tp-raw) > 0 and side*(entry-stop) > 0 and side*(tp-entry) > 0:
                qty = cash/(entry*(1+fee))
                if cfg['sizing'] == 'risk_pct':
                    qty = min(qty, cash*cfg['risk_pct']/abs(entry-stop))
                elif cfg['sizing'] != 'full':
                    raise ValueError('unknown sizing')
                position = dict(s, signal_time=previous, entry_time=t, entry=entry, qty=qty,
                                entry_equity=cash, entry_i=i, entry_fee=qty*entry*fee)
                position.update(initial_stop=stop, funding=0., remaining=1., realized=0., exit_fees=0., partial_exits=[],
                                partial_cfg=s.get('partial_tp', cfg.get('partial_tp', {})),
                                be_cfg=s.get('breakeven', cfg.get('breakeven', {})))
                cash -= position['entry_fee']
        if position is not None:
            p = position
            side, stop, tp = p['side'], p['stop'], p['take_profit']
            stop_hit = bar.low <= stop if side == 1 else bar.high >= stop
            tp_hit = bar.high >= tp if side == 1 else bar.low <= tp
            # Resolve competing exits using chronological closed 1m candles. Missing
            # minutes retain the conservative stop-first fallback.
            if stop_hit and tp_hit and intrabar_bars is not None:
                from ..core.bars import period_end
                close_time = period_end(pd.DatetimeIndex([t]), bar_timeframe)[0]
                minutes = intrabar_bars.loc[t:close_time - pd.Timedelta(minutes=1)]
                expected = pd.date_range(t, close_time, freq='min', inclusive='left')
                if minutes.index.equals(expected):
                    for minute in minutes.itertuples():
                        sh = minute.low <= stop if side == 1 else minute.high >= stop
                        th = minute.high >= tp if side == 1 else minute.low <= tp
                        if sh or th:
                            stop_hit, tp_hit = sh, th
                            if sh:
                                bar = pd.Series(bar._asdict())
                                bar['open'] = minute.open
                            break
            price, reason = None, None
            if stop_hit:
                price, reason = stop_target(bar, stop, tp, side)
            elif tp_hit:
                price, reason = tp, 'take_profit'
            elif i == len(window)-1:
                price, reason = bar.close, 'end_of_window'
            if price is not None:
                exit_price = fill_price(price, side, slip)
                pc, bc = p['partial_cfg'], p['be_cfg']
                partial = reason == 'take_profit' and pc.get('enabled', False) and not p['partial_exits']
                fraction = float(pc.get('tp1_fraction', .75)) if partial else p['remaining']
                if not 0 < fraction <= p['remaining']:
                    raise ValueError('invalid partial TP fraction')
                exit_fee = p['qty']*fraction*exit_price*fee
                gross = side*p['qty']*fraction*(exit_price-p['entry'])
                cash += gross-exit_fee
                p['realized'] += gross
                p['exit_fees'] += exit_fee
                p['remaining'] -= fraction
                if partial:
                    p['partial_exits'].append(dict(time=t, price=exit_price, fraction=fraction, reason=reason))
                    distance = abs(p['entry']-p['initial_stop'])
                    p['stop'] = p['entry']+side*float(bc.get('offset_r', 0.))*distance
                    p['take_profit'] = p.get('runner_target', p['entry']+side*float(pc.get('runner_r', 4.))*distance)
                    if p.get('no_reentry_zone_id') is not None:
                        consumed_zones.add(p['no_reentry_zone_id'])
                    # With unknown intrabar ordering, conservatively allow a runner BE
                    # stop on the TP bar; never assume a second target was hit after TP1.
                    runner_stop = bar.low <= p['stop'] if side == 1 else bar.high >= p['stop']
                    if (runner_stop or i == len(window)-1) and p['remaining'] > 0:
                        px = float(p['stop'] if runner_stop else bar.close)*(1-side*slip)
                        f = p['qty']*p['remaining']*px*fee
                        g = side*p['qty']*p['remaining']*(px-p['entry'])
                        cash += g-f
                        p['realized'] += g
                        p['exit_fees'] += f
                        p['remaining'] = 0.
                        exit_price, reason = px, 'stop' if runner_stop else 'end_of_window'
                if p['remaining'] <= 0:
                    pnl = p['realized']-p['exit_fees']-p['entry_fee']-p['funding']
                    record = {k: p.get(k) for k in TRADE_COLUMNS}
                    record.update(stop=p['initial_stop'], exit_time=t, exit=exit_price, pnl=pnl, pnl_pct=pnl/p['entry_equity'],
                                  r_multiple=pnl/(p['qty']*abs(p['entry']-p['initial_stop'])),
                                  fees=p['entry_fee']+p['exit_fees'], exit_reason=reason, bars_held=i-p['entry_i']+1)
                    records.append(record)
                    if reason == 'take_profit' and p.get('no_reentry_zone_id') is not None:
                        consumed_zones.add(p['no_reentry_zone_id'])
                    position = None
            if position is not None:
                bc = p['be_cfg']
                distance = abs(p['entry']-p['initial_stop'])
                if bc.get('enabled', False) and side*(bar.close-p['entry']) >= float(bc.get('trigger_r', 1.))*distance:
                    new_stop = p['entry']+side*float(bc.get('offset_r', 0.))*distance
                    p['stop'] = max(p['stop'], new_stop) if side == 1 else min(p['stop'], new_stop)
        mark = cash if position is None else cash+position['side']*position['qty']*position['remaining']*(bar.close-position['entry'])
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
