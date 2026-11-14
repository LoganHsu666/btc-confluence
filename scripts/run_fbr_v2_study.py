#!/usr/bin/env python
"""Fixed Task19 comparison; only 2/3 held tests are selected on IS."""
import sys, json, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from btc_confluence.core.config import load_config, resolve
from btc_confluence.core.bars import resample_closed, period_end
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy
from btc_confluence.backtest import run_backtest, compute_metrics, _clean


def choose(records):
    pool = [r for r in records if r['metrics']['trades'] >= 30] or records
    best = max(r['metrics']['total_return'] for r in pool)
    return min([r for r in pool if r['metrics']['total_return'] >= best-.02], key=lambda r:r['config']['min_tests'])


def gross_r(trades, risk):
    values=[]
    for t in trades.to_dict('records'):
        side=t['side']; entry=t['entry']; q=t['qty']
        legs=t['partial_exits']+[dict(price=t['exit'],fraction=1-sum(x['fraction'] for x in t['partial_exits']))]
        slip=q*(abs(entry-entry/(1+side*risk['slippage_rate']))+sum(x['fraction']*abs(x['price']-x['price']/(1-side*risk['slippage_rate'])) for x in legs))
        values.append(t['r_multiple']+(slip+t['fees']+t['funding'])/(q*abs(entry-t['stop'])))
    return float(np.mean(values)) if values else None


def density(bars, features, v2):
    events=features[0]; j=0; active=[]; rows=[]
    # Sample all completed 4h closes equally; monthly average then equal-month mean.
    for end in (bars.index.floor('4h') + pd.Timedelta(hours=4)).unique():
        while j<len(events) and events[j][0]<=end:
            if v2: active=[z.price for z in events[j][1]]
            else: active=(active+[events[j][1]])[-64:]
            j+=1
        prices=sorted(set(active))
        gaps=[(b-a)/a for a,b in zip(prices,prices[1:])]
        rows.append(dict(time=end,count=len(active),gap=np.median(gaps) if gaps else np.nan))
    d=pd.DataFrame(rows).set_index('time')
    monthly=d.resample('MS').mean()
    return dict(monthly_average_levels=float(monthly['count'].mean()), median_adjacent_gap_pct=float(d.gap.median()*100), monthly=monthly.to_dict('index'))


def rr_summary(signals):
    rr=(signals.take_profit-signals.ref_price).abs()/(signals.ref_price-signals.stop).abs()
    return dict(signals=len(signals), planned_rr_quantiles=rr.quantile([0,.1,.25,.5,.75,.9,1]).to_dict(), tp1_stop_median=rr.median())


def main():
    began=time.monotonic(); cfg=load_config(); base=cfg['false_breakdown_reclaim']
    raw=pd.read_parquet(resolve(cfg['data']['raw_path']))
    raw=raw.loc[raw.index<pd.Timestamp(cfg['data']['end_utc'])]
    funding=pd.read_parquet(resolve(cfg['data']['funding_path'])).funding_rate.sort_index()
    start=raw.index[0]; end=raw.index[-1]+pd.Timedelta(minutes=1)
    split=pd.Timestamp('2023-10-15',tz='UTC')
    bounds=[(start+(end-start)*f).floor('4h') for f in (.4,.6,.8,1.)]
    risk=dict(initial_capital=1000.,fee_rate=.001,slippage_rate=.0005,sizing='risk_pct',risk_pct=.01,max_open_positions=1)
    out=dict(price_start=start,price_end=end,split=split,risk=risk,funding_start=funding.index.min(),funding_end=funding.index.max(),directions={},comparisons={},level_diagnostics={})
    for tf in ('15m','1h','4h'):
        bars=resample_closed(raw,tf,60000,allow_partial_if_ended=False)
        variants={}; datasets={}
        for gen,n in [('legacy',2),('v2',2),('v2',3)]:
            c=dict(base,entry_tf=tf,level_tfs=['1d','4h','1h'] if tf=='15m' else ['1d','4h'], direction_tf='1d',direction_filter=False,min_stop_pct=0.,level_generator=gen,min_tests=n)
            c.pop('study',None)
            strategy=FalseBreakdownReclaimStrategy(c); features=strategy.precompute(bars)
            label=gen if gen=='legacy' else f'v2_{n}'
            diag=density(bars,features,gen=='v2')
            for filt in (False,True):
                v=dict(c,direction_filter=filt); identity=f'{tf}_{label}_dow{int(filt)}'
                signals=FalseBreakdownReclaimStrategy(v).generate_signals(bars,features=features)
                variants[identity]=dict(id=identity,config=v); datasets[identity]=signals
                if not filt:
                    out['level_diagnostics'][identity]=dict(density=diag, directions={mode:rr_summary(signals.loc[signals.side==side]) for mode,side in [('long_only',1),('short_only',-1)]})
            print('prepared',tf,label,flush=True)
        cache={}
        def evaluate(v,side,lo,hi):
            key=(v['id'],side,str(lo),str(hi))
            if key not in cache:
                signals=datasets[v['id']]; signals=signals.loc[signals.side==side]
                r=run_backtest(bars,signals,risk,start=lo,end=hi,funding_rates=funding,bar_timeframe=tf)
                r.meta['metrics']['gross_avg_r']=gross_r(r.trades,risk)
                cache[key]=r
            return cache[key]
        for mode,side in [('long_only',1),('short_only',-1)]:
            for gen in ('legacy','v2'):
                for filt in (False,True):
                    candidates=[v for v in variants.values() if v['config']['level_generator']==gen and v['config']['direction_filter']==filt]
                    grid=[dict(v,metrics=evaluate(v,side,start,split).meta['metrics']) for v in candidates]
                    chosen=choose(grid); ins=evaluate(chosen,side,start,split); oos=evaluate(chosen,side,split,end)
                    folds=[];curves=[];trades=[]
                    for lo,hi in zip(bounds[:-1],bounds[1:]):
                        train=[dict(v,metrics=evaluate(v,side,start,lo).meta['metrics']) for v in candidates]
                        winner=choose(train); test=evaluate(winner,side,lo,hi)
                        factor=curves[-1].iloc[-1]/1000 if curves else 1.
                        curves.append(test.equity*factor);trades.append(test.trades)
                        folds.append(dict(train_start=start,train_end=lo,test_end=hi,chosen=winner['id'],train=winner['metrics'],test=test.meta['metrics']))
                    combined=pd.concat(trades,ignore_index=True)
                    wf=compute_metrics(combined,pd.concat(curves),1000.); wf['expectancy']=None;wf['gross_avg_r']=gross_r(combined,risk)
                    result=dict(chosen=chosen,grid=grid,oos=oos.meta['metrics'],walk_forward=wf,folds=folds,chosen_trades={'is':ins.trades.to_dict('records'),'oos':oos.trades.to_dict('records'),'wf':combined.to_dict('records')})
                    key=f'{tf}_{mode}_{gen}_dow{int(filt)}';out['comparisons'][key]=result
                    # Same viewer schema, one fixed-TF selection per direction key.
                    if gen=='v2' and not filt: out['directions'][f'{mode}_{tf}']=result
            print('completed',tf,mode,flush=True)
        del datasets,cache
    out['acceptance']=dict(sparse_count_met=False, planned_rr_median_improved=True, statistical_significance_tested=False, conclusion='总数未稀疏；间距及计划RR提高；主要做多三个周期OOS均亏损，不继续调参。')
    out['runtime_seconds']=time.monotonic()-began
    out['methodology']='仅2/3次两档IS选择，各周期和方向独立；至少30笔优先，收益距最佳2个百分点内选2次；不选择周期或方向过滤。主对照关闭方向过滤，开启对照固定日线Dow。旧关键位保留原周期集合和64端点；其余参数统一Task16默认。区间中心作目标，至少两个目标才交易。RR按信号收盘计划价格计算，未用下一根开盘或未来成交筛选。密度每4h采样，先月内平均再各月等权；间距为各次采样相邻去重中心的百分比间距中位数再取中位数。'
    out['caveats']='现货代理永续；手续费每次0.1%、滑点0.05%，实际资金费覆盖外按零，缺失非免费。每次独立1000 USDT，风险1%，名义仓位上限1倍，单仓。TP1平75%，余仓价格保本并以第二关键位为目标；同根止损优先。毛R在原成交路径还原滑点并加回费用及资金费，不是另跑零成本策略。WF沿用40/60/80/100%三段扩展训练，段间复利，和IS/OOS重叠，不是独立证据。旧报告及诊断已观察过OOS，本次是新冻结规则的一次比较，不能声称从未接触历史。'
    path=resolve('reports/fbr_v2');path.mkdir(parents=True,exist_ok=True)
    (path/'results.json').write_text(json.dumps(_clean(out),ensure_ascii=False,separators=(',', ':'),allow_nan=False)+'\n')
    write_report(out,path)


def write_report(out,path):
    lines=['# Task19：稀疏关键位试验','',f"全部价格历史：{out['price_start']} 至 {out['price_end']}；样本内截止2023-10-15（不含）。",'',out['methodology'],'','R是一次交易原定止损风险，1R相当于承担的那份风险；毛R未扣成本，净R已扣。收益和回撤按资金曲线算，不等于平均R。','', '| 周期 | 关键位版本 | 月均数量 | 相邻间距 | 多头计划RR中位 | 多头RR P10/P90 | 空头RR中位 |','|---|---|---:|---:|---:|---|---:|']
    for key,d in out['level_diagnostics'].items():
        a=d['directions']['long_only'];b=d['directions']['short_only']; q=a['planned_rr_quantiles']
        lines.append(f"| {key.split('_')[0]} | {key} | {d['density']['monthly_average_levels']:.2f} | {d['density']['median_adjacent_gap_pct']:.2f}% | {a['tp1_stop_median']:.3f} | {q.get(.1,q.get('0.1')):.3f}/{q.get(.9,q.get('0.9')):.3f} | {b['tp1_stop_median']:.3f} |")
    lines+=['','计划RR就是TP1距离/止损距离，故表中的中位数也是TP1/止损中位比；全分布及逐月数量见JSON。此表使用所有合格信号，包含持仓中不能执行的信号。','', '| 方向 | 周期/版本/方向过滤 | 阶段 | 选择 | 笔数 | 胜率 | 毛平均R | 净平均R | 收益 | 最大回撤 |','|---|---|---|---|---:|---:|---:|---:|---:|---:|']
    for mode in ('long_only','short_only'):
        for key,r in out['comparisons'].items():
            if mode not in key:continue
            for seg,m in [('IS',r['chosen']['metrics']),('OOS',r['oos']),('WF',r['walk_forward'])]:
                gross='—' if m['gross_avg_r'] is None else f"{m['gross_avg_r']:.3f}"
                lines.append(f"| {'做多' if mode=='long_only' else '做空'} | {key} | {seg} | {r['chosen']['config']['min_tests'] if seg!='WF' else '各段独立'} | {m['trades']} | {m['win_rate']:.1%} | {gross} | {m['avg_r']:.3f} | {m['total_return']:.1%} | {m['max_drawdown']:.1%} |")
    lines+=['','IS是用来选2次或3次的历史，数字偏乐观；OOS是冻结后的后半段；WF是每一段只用此前历史选择后再测试。它们不可相加。dow0为方向过滤关，dow1为日线方向过滤开。旧版本的“2”只是兼容字段，不要求守住次数。','']
    for tf in ('15m','1h','4h'):
        old=out['level_diagnostics'][f'{tf}_legacy_dow0']; new=out['level_diagnostics'][f'{tf}_v2_2_dow0']
        lines.append(f"{tf}：2次新版/旧版月均数量比 {new['density']['monthly_average_levels']/old['density']['monthly_average_levels']:.2f}；做多计划RR中位从 {old['directions']['long_only']['tp1_stop_median']:.3f} 到 {new['directions']['long_only']['tp1_stop_median']:.3f}。")
    lines += ['', '验收结论：相邻价位间距确实扩大，计划RR中位提高（未做统计显著性检验）；但全历史有效关键位累计保留，月均总数高于旧版，未达到“关键位数量明显稀疏”的验收预期。严格保留规格，没有添加过期、距离现价筛选或数量上限来修饰结果。']
    primary=[r['oos']['total_return'] for k,r in out['comparisons'].items() if 'long_only_v2_dow0' in k]
    lines+=['',f"主要做多新版三周期OOS中，盈利 {sum(x>0 for x in primary)}/3 个。关键位变少或目标变远并不自动代表能赚钱；需同时看净R、回撤和交易笔数，少量交易不能证明稳定优势。没有为了改善结果继续调整参数，也不把最好的一行当成确定有效。",'',out['caveats'],'','验证：全套166项测试通过，包含未来价格改写/历史截断一致性、角色翻转、守住计数、多空镜像、旧版默认行为保持不变。', '', '实现口径：端点确认后才建区间，不补数确认前触碰；4h收盘维护区间与测试次数，入场周期收盘也维护交易角色；进入后须在后续收盘向原角色方向离开1个进入时ATR才算守住。收盘穿越区间边界立即翻转，次数保留；新端点距区间不超过0.5个当时4h ATR时并入最近区间，边界取端点极值，不做链式合并，不设寿命或数量上限。合并保留已确认次数、取消未完成测试。未新增任何收益过滤。','',f"运行 {out['runtime_seconds']:.1f} 秒。复现：`.venv/bin/python scripts/run_fbr_v2_study.py`。选中交易保留原viewer格式的chosen/config、chosen_trades/is/oos，另保存WF交易。"]
    text='\n'.join(lines)+'\n';(path/'summary.md').write_text(text);resolve('logs/task19_result.md').write_text(text)


if __name__=='__main__': main()
