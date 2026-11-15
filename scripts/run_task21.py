#!/usr/bin/env python3
"""Reproducible offline Task21 pilot. Never fetches data."""
import argparse
from dataclasses import replace,asdict
import json
from pathlib import Path
import sys,time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import numpy as np
import pandas as pd
from btc_confluence.core.config import load_config,resolve
from btc_confluence.core.bars import resample_closed
from btc_confluence.strategies.mtf_long_v1 import Components,build_context,generate_candidates,target_prices
from btc_confluence.backtest.mtf_long import run_portfolio,simulate_trade,RISK
from btc_confluence.backtest import _clean
from btc_confluence.reports.mtf_long_viewer import build_viewer

START=pd.Timestamp('2021-09-01',tz='UTC');END=pd.Timestamp('2021-10-01',tz='UTC');CAP=END+pd.Timedelta(days=30)

METHOD='''现货1m代理BTCUSDT永续，未下载任何数据。用全部可用窗前历史；完整1m重采样，缺根周期剔除。v2沿用1d/4h 3ATR端点、合并和至少2次守住，无寿命/上限；交易包络为中心±0.3%，以4h收盘穿包络翻转角色；测试计数仍按v2原端点区间。下降线只连最新连续下降高点对，遇非下降高点撤销；收盘上破后须依次确认更高高点及高于突破前低点的回调低点，才开启框架；收盘破最新确认低点关闭。连续三个向下依次破掉的支撑、期间无任何阻力收回，视为单向下跌；任一收回重置。自然反弹定义为低点确认后收盘离开2%，二次测试须在反弹后的后续4h根，且低点±2%内且最低不破原低点、收盘守住；新确认低点重置。快速下跌按6根4h收盘收益，触发本根及后3根禁入。
Vegas触碰按一根4h与带相交且收回上沿计一次，120根内慢带至少两次确认；B两种带均须慢带确认。B突破取最近30根内原阻力收盘翻为支撑的事件，回踩期出现4h收盘低于带下沿即撤销。A允许同根影线跌破并收回；六根含其后第6根，区间冻结于初次跌破，未收回不重复触发。跌破量取首次跌破1h量，历史均量只取此前v2确认守住的支撑访问中最低接触1h量，缺失不补零；作为特征而非筛选。TP按最新确认高→低腿的反弹回撤，低于信号价或不递增的目标替换为下一阻力包络下沿；不足3目标不交易。信号收盘计算计划RR供观察；真正的RR过滤在下一开盘已可见时、按含入场滑点的实际成交价和当时已知4h快照重算目标并执行（不足2不成交），没有提前读取下一开盘。追高过滤使用信号收盘价。A/B同根优先A，单仓，持仓期间信号丢弃。风险为成交价到原止损的1%权益，不含成本，永续不设1倍名义上限，报告隐含杠杆；无清算模型。毛R为同一路径去除费用/资金费/双边滑点的盈亏除以原实际风险；净R全扣。价格保本不等于净收益保本。
1m内原止损优先，跳空穿止损按开盘；TP1后同分钟触及保本先退出剩余，不假定先到TP2。无冲突时同分钟可依次成交多个目标。最后可用分钟标记平仓，最迟2021-10-31 00:00 UTC（末端不含）。资金费使用本地覆盖，不足不补抓；缺分钟期间的结算沿用旧引擎顺延到下一可见开盘价扣除。最大回撤按分钟收盘盯市，未额外计浮仓未来平仓费用。'''


def random_baseline(hourly,contexts,minutes,funding,count,seeds=200, *, start=START, end=END):
    """Uniform hourly time control, structural exits computed at each sampled time.

    No random reclaim exists: explicitly use preceding six closed hourly lows
    as the low reference, same 0.1% buffer and causal fib/resistance targets.
    """
    pool=[];j=0;ctx=None
    lows=hourly.low.rolling(6).min()
    for i,r in enumerate(hourly.itertuples()):
        t=r.Index+pd.Timedelta(hours=1)
        while j<len(contexts) and contexts[j]['time']<=t:ctx=contexts[j];j+=1
        if ctx is None or not start<=t<end:continue
        targets=target_prices(r.close,ctx);stop=float(lows.iloc[i])*.999
        if targets and stop<r.close:
            pool.append(dict(type='random',signal_time=r.Index,entry_time=t,stop=stop,targets=targets,context=ctx))
    # Cache the exact minute path for each possible time. Scaling is linear in equity.
    cache={}
    for c in pool:
        trade,marks=simulate_trade(minutes,c,1000.,funding,target_factory=target_prices)
        if trade is not None:cache[c['entry_time']]=(trade,marks)
    samples=[]
    for seed in range(seeds):
        rng=np.random.default_rng(20261114+seed);available=list(cache);picked=[]
        # Draw uniformly from valid times, reject overlaps; stop once exact N obtained.
        for t in rng.permutation(np.array(available,dtype=object)):
            tr,_=cache[t]
            if any(not(tr['exit_time']<x['entry_time'] or tr['entry_time']>x['exit_time']) for x in picked):continue
            picked.append(tr)
            if len(picked)>=count:break
        if count==0:picked=[]
        if len(picked)!=count:
            samples.append(dict(seed=20261114+seed,count=len(picked),incomplete=True));continue
        equity=1000.;peak=1000.;dd=0.
        for tr in sorted(picked,key=lambda x:x['entry_time']):
            _,marks=cache[tr['entry_time']];scaled=equity/1000*marks.to_numpy()
            peaks=np.maximum.accumulate(np.r_[peak,scaled]);dd=max(dd,float(np.max(1-np.r_[peak,scaled]/peaks)))
            peak=float(peaks[-1]);equity*=1+tr['pnl']/1000
        samples.append(dict(seed=20261114+seed,count=len(picked),avg_r=float(np.mean([x['r_multiple'] for x in picked])) if picked else 0.,
                            gross_avg_r=float(np.mean([x['gross_r'] for x in picked])) if picked else 0.,
                            total_return=equity/1000-1,max_drawdown=dd))
    complete=[x for x in samples if not x.get('incomplete')]
    stats={}
    for key in ('avg_r','gross_avg_r','total_return','max_drawdown'):
        values=[x[key] for x in complete]
        stats[key]=dict(mean=float(np.mean(values)),p05=float(np.quantile(values,.05)),p95=float(np.quantile(values,.95))) if values else None
    return dict(count=count,seeds=seeds,completed_seeds=len(complete),pool=len(cache),stats=stats,samples=samples,
                methodology='均匀抽同月1h入场时间，非重叠单仓且等N；同0.1%低点缓冲、同因果Fib/阻力三目标、同成本/保本/资金费。随机时点没有跌破/回踩事件，低点参考改为此前6根完整1h最低价，因此并非完全相同形态止损；未匹配风险距离，结果仅描述。200种子为20261114至20261313；不筛RR/趋势/量/跳过。')


def report(out,path):
    start=pd.Timestamp(out['window']['start'])
    method=out['methodology']
    text=[f'# MTF LONG v1：{start.year}年{start.month}月单月试验','',
          '**一个月只是 pilot，不构成策略有效或可交易的证据；现货价格代理永续，不是永续价格回测。没有调参。**','',
          'R是原成交价至止损承担的风险；毛R不含成本，净R扣双边手续费、滑点及可用资金费。胜率按净盈利。1000 USDT起，单仓，每笔价格风险为当时权益1%。时间均UTC。','',
          '| 运行 | N | 净胜率 | 毛均R | 净均R | 收益% | 最大回撤% |','|---|---:|---:|---:|---:|---:|---:|']
    for name,r in out['runs'].items():
        m=r['metrics'];text.append(f"|{name}|{m['trades']}|{m['win_rate']*100:.1f}|{m['gross_avg_r']:.3f}|{m['avg_r']:.3f}|{m['total_return']*100:.3f}|{m['max_drawdown']*100:.3f}|")
    text+=['','all=全规则；drop_1/6/7/10=分别仅关闭趋势/量过滤/跳过/RR。全规则若零笔，drop_10就是按要求额外展示的无RR运行；不以消融最佳行替换全规则。N=0时胜率/均R没有统计定义，表中0仅沿用引擎占位；N=0随机对照也是退化结果。','',
           f"全规则拒绝计数：{out['runs']['all']['rejections']}。关闭RR的成交数：{out['runs']['drop_10']['metrics']['trades']}。4h状态数量："+json.dumps(out['htf_diagnostics'],ensure_ascii=False),'','## 全部运行逐笔记录（消融可能重复）','',
           '|运行|入场 UTC|退出 UTC|类型|入场|原止损|TP1/2/3|毛/净R|净盈亏USDT|封顶平仓|','|---|---|---|---|---:|---:|---|---|---:|---|']
    for name,r in out['runs'].items():
        for t in r['trades']:
            text.append(f"|{name}|{t['entry_time']}|{t['exit_time']}|{t['type']}|{t['entry']:.2f}|{t['stop']:.2f}|{' / '.join(f'{p:.2f}' for p in t['targets'])}|{t['gross_r']:.3f}/{t['r_multiple']:.3f}|{t['pnl']:.3f}|{t['cap_mtm']}|")
    if not any(r['trades'] for r in out['runs'].values()):text.append('|全部|—|—|—|—|—|—|—|—|—|')
    text+=['','## 随机入场对照','']
    for name,base in out['baselines'].items():
        text.append(f"{name}：同N={base['count']}，有效种子{base['completed_seeds']}/200，随机池{base['pool']}个。")
        for key,v in base['stats'].items():
            if v:text.append(f"- {key}：均值 {v['mean']:.5f}；5–95% [{v['p05']:.5f}, {v['p95']:.5f}]（收益/回撤为比例）。")
        text+=['',base['methodology'],'']
    text+=['## 数据和口径','',out['data_note'],'',method,'','拒绝计数（按依次执行的首个拒绝原因统计，不可当独立贡献）：','',json.dumps(_clean({n:r['rejections'] for n,r in out['runs'].items()}),ensure_ascii=False),'',
           '## 如何看图','', '[离线查看器](trade_viewer/index.html)：默认1h，支持15m/4h/1d；整月可在4h/1h检查趋势线。所有消融交易供检查，主结果始终为all。整月区间与指标按发布时间逐段显示；分笔水平线是信号时已知快照。','',
           '同一月份、很少交易、重复观察历史和多项消融都会放大偶然性。随机5–95%是种子结果分布，不是优势的置信区间。本次不选择赢家，不推断稳定盈利。']
    path.write_text('\n'.join(text)+'\n')


def parse_args(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output','--out',type=Path,default=ROOT/'reports/mtf_long_v1')
    p.add_argument('--start',default=START,help='Inclusive UTC entry-window start')
    p.add_argument('--end',default=END,help='Exclusive UTC entry-window end; holding cap is 30 days later')
    args=p.parse_args(argv)
    try:
        args.start=pd.Timestamp(args.start)
        args.end=pd.Timestamp(args.end)
        args.start=args.start.tz_localize('UTC') if args.start.tzinfo is None else args.start.tz_convert('UTC')
        args.end=args.end.tz_localize('UTC') if args.end.tzinfo is None else args.end.tz_convert('UTC')
        if pd.isna(args.start) or pd.isna(args.end) or args.start>=args.end:
            raise ValueError('start must precede end')
    except (ValueError,TypeError) as exc:
        p.error(str(exc))
    args.cap=args.end+pd.Timedelta(days=30)
    return args


def main():
    args=parse_args()
    start,end,cap=args.start,args.end,args.cap
    method=METHOD.replace('2021-10-31 00:00 UTC',cap.strftime('%Y-%m-%d %H:%M UTC'))
    began=time.monotonic();cfg=load_config()
    raw=pd.read_parquet(resolve(cfg['data']['raw_path']),columns=['open','high','low','close','volume'])
    raw=raw.loc[raw.index<cap]
    print('loaded history',len(raw),raw.index.min(),raw.index.max(),flush=True)
    hourly,b4,contexts,lines=build_context(raw)
    print('contexts',len(contexts),flush=True)
    minutes=raw.loc[raw.index>=start]
    funding=pd.read_parquet(resolve(cfg['data']['funding_path'])).funding_rate.sort_index()
    f=funding.loc[(funding.index>=start)&(funding.index<cap)]
    missing=pd.date_range(start,cap,freq='min',inclusive='left').difference(minutes.index)
    expected=pd.date_range(start,cap,freq='8h',inclusive='left')
    month_context=[c for c in contexts if start<c['time']<=end]
    out=dict(htf_diagnostics=dict(bars=len(month_context),bullish=sum(c['bullish'] for c in month_context),one_way=sum(c['one_way'] for c in month_context),secondary_test=sum(c['secondary_test'] for c in month_context)),window=dict(start=start,end=end,cap=cap,seed=20261114),risk=RISK,components=asdict(Components()),
             history_start=raw.index.min(),history_end=raw.index.max()+pd.Timedelta(minutes=1),
             data_note=f'本地现货价格代理永续。窗前历史自{raw.index.min()}全部使用；资金费结算覆盖{len(expected.intersection(f.index))}/{len(expected)}，缺失按0，缺失不表示免费。没有API/下载/订单。窗口至退出封顶共缺{len(missing)}分钟'+(f'（{missing[0]}至{missing[-1]}）' if len(missing) else '')+'；不填充，缺失触价不可知，退出按下一可见分钟处理；高周期不完整则剔除。',
             methodology=method,runs={},baselines={})
    variants={'all':Components(),'drop_1':replace(Components(),trend=False),'drop_6':replace(Components(),volume=False),
              'drop_7':replace(Components(),skips=False),'drop_10':replace(Components(),rr=False)}
    for name,c in variants.items():
        candidates,rejections=generate_candidates(hourly,contexts,start,end,c)
        result,curve=run_portfolio(minutes,candidates,f,target_factory=target_prices)
        result.update(candidate_count=len(candidates),rejections=rejections,components=asdict(c))
        out['runs'][name]=result
        print(name,'candidates',len(candidates),'trades',len(result['trades']),result['metrics'],flush=True)
    counts={len(r['trades']) for r in out['runs'].values()}
    if not out['runs']['all']['trades']:counts.add(len(out['runs']['drop_10']['trades']))
    for n in sorted(counts):out['baselines'][f'N={n}']=random_baseline(hourly,contexts,minutes,f,n,start=start,end=end)
    args.output.mkdir(parents=True,exist_ok=True)
    frames={'1h':hourly,'4h':b4,**{tf:resample_closed(raw,tf,60000,False) for tf in ('15m','1d')}}
    out['viewer_bytes']=build_viewer(frames,contexts,lines,out['runs'],args.output/'trade_viewer/index.html',start,end)
    out['runtime_seconds']=time.monotonic()-began
    (args.output/'results.json').write_text(json.dumps(_clean(out),ensure_ascii=False,indent=2,allow_nan=False)+'\n')
    report(out,args.output/'summary.md')
    print('finished',out['runtime_seconds'],'seconds; viewer',out['viewer_bytes'],flush=True)

if __name__=='__main__':main()
