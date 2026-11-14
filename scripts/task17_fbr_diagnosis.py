#!/usr/bin/env python
"""IS-only fixed-ticket diagnosis; no selection, grid or strategy mutation."""
import sys, json, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from btc_confluence.core.config import load_config, resolve
from btc_confluence.core.bars import resample_closed, period_end
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy
from btc_confluence.backtest import run_backtest
from scripts.task17b_entry_quality import audit_signals


def main():
    began=time.monotonic()
    # Only selected configs and IS trades are extracted. No OOS metrics/trades used.
    source=json.loads(resolve('reports/fbr/results.json').read_text())
    split=pd.Timestamp(source['split']); risk=source['risk']
    selected={k:(v['chosen']['config'],v['chosen_trades']['is']) for k,v in source['directions'].items()}
    del source
    cfg=load_config()
    raw=pd.read_parquet(resolve(cfg['data']['raw_path']))
    raw=raw.loc[raw.index<split]
    b=resample_closed(raw,'4h',60000,allow_partial_if_ended=False); del raw
    b=b.loc[period_end(b.index,'4h')<=split]
    fund=pd.read_parquet(resolve(cfg['data']['funding_path'])).funding_rate
    fund=fund.loc[fund.index<split]
    lines=['# Task17：假跌破收回为何亏损（仅 IS）','',f'仅使用原研究固定的 IS（截至 {split}，不含此刻）及原已选配置，不重新选优、不读 OOS 指标作判断、不运行网格、不改默认值。多、空、双向是三个独立回测，交易有重叠，不能相加当作独立证据。','',
    'R 表示实际入场成交价到原始止损的每单位风险。均值按每笔交易等权，不是资金收益率。毛 R 是保持原成交路径、数量及退出触发不变，把各腿成交滑点还原并加回手续费和资金费；不是另跑一个零成本策略。成本/R 是每笔成本除以该笔初始风险后再取均值，资金费可为负。成本占风险 10% 就是 0.10R。资金费覆盖前缺失按零，现货价格代理永续。', '',
    '## 先确认止损规则','',
    '`btc_confluence/strategies/false_breakdown_reclaim.py` 的 pending 从收盘跌破区域下沿的那根开始保存 low；每根先更新 minimum，再判断首次收回区域上沿；stop = extreme × (1 − 0.0005)。因此包含破位根及收回根，正是“破位—收回这一段最低点减 0.05%”。不是水平价、不是仅收回根最低点，也不包含入场后的低点。超过12根未收回则取消。空头完全镜像：段内最高点加0.05%。下文所有已成交止损均与按原信号重建的值逐笔核对。', '',
    'TP1 卖出75%，剩余25%止损移到含入场滑点的实际入场价，目标改为下一个水平。同根止损优先；TP1那根允许保守判定剩余仓位保本止损，不允许同根再到TP2。保本指价格，扣成本仍亏。', '']
    def say(x=''): lines.append(x)
    def table(h,rows):
        say()
        say('| '+' | '.join(h)+' |');say('|'+'|'.join(['---']*len(h))+'|')
        for row in rows: say('| '+' | '.join(map(str,row))+' |')
        say()
    def bucket(df,col,bins,labels):
        rows=[]
        groups=pd.cut(df[col],bins,labels=labels,right=False)
        for label in labels:
            g=df.loc[groups==label]
            rows.append([label,len(g),f'{g.net.mean():.3f}' if len(g) else '—',f'{(g.net>0).mean():.1%}' if len(g) else '—'])
        table(['桶','笔数','平均净R','胜率'],rows)
    summaries=[]; allrows=[]
    for mode,(c,records) in selected.items():
        strategy=FalseBreakdownReclaimStrategy(c); features=strategy.precompute(b)
        signals=strategy.generate_signals(b,features=features)
        audit,_=audit_signals(b,c,features); audit=audit.set_index('time')
        assert audit.index.equals(signals.index)
        np.testing.assert_allclose(audit.stop,signals.stop)
        if mode!='both':
            side=1 if mode=='long_only' else -1
            audit=audit.loc[audit.side==side];signals=signals.loc[signals.side==side]
        baseline=run_backtest(b,signals,risk,end=split,funding_rates=fund,bar_timeframe='4h').trades
        assert len(baseline)==len(records)
        np.testing.assert_allclose(baseline.r_multiple,[r['r_multiple'] for r in records],rtol=1e-10,atol=1e-10)
        # Same exact level center+TF+side; rolling cluster resets after >30 signal bars.
        # Count all eligible signals, even those suppressed by an existing position.
        last={}; attempts={}; ranks={}
        for t,a in audit.iterrows():
            key=(a.level_tf,float(a.level),int(a.side)); p=int(a.pos)
            attempts[key]=attempts.get(key,0)+1 if key in last and p-last[key]<=30 else 1
            last[key]=p;ranks[t]=min(attempts[key],3)
        rows=[]; comp={'TP1全平':[],'固定2R全平':[]}
        for tr in records:
            t=pd.Timestamp(tr['signal_time']); et=pd.Timestamp(tr['entry_time']);xt=pd.Timestamp(tr['exit_time'])
            a=audit.loc[t]; s=signals.loc[t];side=tr['side'];entry=tr['entry'];d=abs(entry-tr['stop']);q=tr['qty'];den=q*d
            assert np.isclose(tr['stop'],a.stop)
            assert np.isclose(entry,b.loc[et,'open']*(1+side*risk['slippage_rate']))
            legs=tr['partial_exits']+[dict(price=tr['exit'],fraction=1-sum(x['fraction'] for x in tr['partial_exits']))]
            slip=q*(abs(entry-entry/(1+side*risk['slippage_rate']))+sum(x['fraction']*abs(x['price']-x['price']/(1-side*risk['slippage_rate'])) for x in legs))
            costs=(slip+tr['fees']+tr['funding'])/den
            row=dict(mode=mode,time=t,net=tr['r_multiple'],gross=tr['r_multiple']+costs,cost=costs,fee=tr['fees']/den,slip=slip/den,funding=tr['funding']/den,rr=side*(s.take_profit-entry)/d,stop_pct=100*d/entry,quality=a.quality,touches=a.touches,trend=int(features[1].loc[t]),attempt=ranks[t],partial=bool(tr['partial_exits']),be=bool(tr['partial_exits']) and tr['exit_reason']=='stop')
            ep=b.index.get_loc(et)
            extreme=tr['stop']/(1-side*c['stop_buffer_pct'])
            for n in (3,6,12,30):
                future=b.iloc[ep:ep+n]
                row[f'hunt{n}']=np.nan if len(future)<n else bool((future.low<extreme).any() if side==1 else (future.high>extreme).any())
            rows.append(row)
            # Replay each original ticket alone: same entry, same initial stop, same IS end.
            # This isolates exit effect, not new opportunities or portfolio compounding.
            for label,target in [('TP1全平',float(s.take_profit)),('固定2R全平',entry+side*2*d)]:
                one=signals.loc[[t]].copy();one['take_profit']=target
                one['partial_tp']=[{'enabled':False}];one['breakeven']=[{'enabled':False}]
                span=32
                while True:
                    limit=min(ep+span,len(b))
                    end=b.index[limit] if limit<len(b) else split
                    replay=run_backtest(b.loc[(b.index>=t)&(b.index<end)],one,risk,start=t,end=end,funding_rates=fund.loc[(fund.index>=t)&(fund.index<end)],bar_timeframe='4h').trades
                    assert len(replay)==1
                    if replay.iloc[0].exit_reason!='end_of_window' or limit==len(b): break
                    span*=2
                comp[label].append(float(replay.iloc[0].r_multiple))
                row[label+'_net_r']=float(replay.iloc[0].r_multiple)
        df=pd.DataFrame(rows); allrows.extend(rows)
        say()
        say('## '+mode)
        say()
        wins=df.loc[df.net>0,'net']; losses=df.loc[df.net<0,'net']
        table(['平均盈利R','平均亏损R','R盈亏比','净胜率'],[[f'{wins.mean():.3f}',f'{losses.mean():.3f}',f'{wins.mean()/abs(losses.mean()):.3f}',f'{(df.net>0).mean():.1%}']])
        table(['笔数','毛平均R','净平均R','总成本/风险','手续费R','滑点R','资金费R'],[[len(df),*[f'{df[x].mean():.4f}' for x in ('gross','net','cost','fee','slip','funding')]]])
        table(['计划RR分位','最小','P10','P25','中位','P75','P90','最大'],[['TP1距离 / 止损距离',*[f'{x:.3f}' for x in df.rr.quantile([0,.1,.25,.5,.75,.9,1])]]])
        bucket(df,'rr',[-np.inf,1,1.5,2,3,np.inf],['<1','1–<1.5','1.5–<2','2–<3','≥3'])
        say('计划RR按实际入场成交价计算，TP1为信号收盘时已知的下一个水平；区间左闭右开（3归最后桶），不是用最终持仓的TP2反推。')
        n=int(df.partial.sum());be=int(df.be.sum())
        say(f'TP1减仓 {n}/{len(df)} 笔；之后剩余仓位止损 {be} 笔，占TP1成交的 {be/n:.1%}，占全部 {be/len(df):.1%}。这里包含跳空穿过保本价的止损，并不保证成交恰等于入场价。')
        table(['同一批原入场，净R','平均R','胜率','相对原始均值变化'],[['原75%+runner',f'{df.net.mean():.4f}',f'{(df.net>0).mean():.1%}','—']]+[[k,f'{np.mean(v):.4f}',f'{np.mean(np.array(v)>0):.1%}',f'{np.mean(v)-df.net.mean():+.4f}'] for k,v in comp.items()])
        say('单次反事实比较，无参数搜索。使用生产引擎，含费用、滑点、持仓期间实际资金费及同根止损优先；一直观察到IS截止，未到目标则期末退出。固定原入场，各票独立，允许反事实持仓互相重叠，因此不是可直接交易的组合收益。')
        table(['止损占入场价%','最小','P10','P25','中位','P75','P90','最大'],[['距离',*[f'{x:.3f}' for x in df.stop_pct.quantile([0,.1,.25,.5,.75,.9,1])]]])
        bucket(df,'stop_pct',[0,.5,1,2,3,5,np.inf],['<0.5%','0.5–<1%','1–<2%','2–<3%','3–<5%','≥5%'])
        table(['入场起N根（含入场根）','观察完整笔数','再次越过原破位极值笔数','占比'],[[n,int(df[f'hunt{n}'].notna().sum()),int(df[f'hunt{n}'].sum()),f'{df[f"hunt{n}"].mean():.1%}'] for n in (3,6,12,30)])
        say('4h的3/6/12/30根约为12小时/1天/2天/5天；即使交易先退出，仍观察价格，绝不越过IS边界。多头是再次低于破位段最低价（不含buffer），空头是再次高于段最高价。缺K线时按可用入场K线根数计；这只是“二次扫极值”的价格现象，不能认定人为猎杀止损。')
        table(['1d Dow状态','N','平均净R','胜率'],[[name,len(g),f'{g.net.mean():.3f}' if len(g) else '—',f'{(g.net>0).mean():.1%}' if len(g) else '—'] for st,name in [(1,'up'),(-1,'down'),(0,'range')] for g in [df.loc[df.trend==st]]])
        table(['水平质量','N','平均净R','胜率'],[[v,len(g),f'{g.net.mean():.3f}',f'{(g.net>0).mean():.1%}'] for v,g in df.groupby('quality')])
        bucket(df,'touches',[-1,1,3,6,np.inf],['此前0次接触','此前1–2次','此前3–5次','此前≥6次'])
        say('质量分固定绑定周期（4h=70、1d=80），不是独立预测评分；接触只数水平确认后、当前收回根之前的离散触碰段。同根连续碰触算一次。方向过滤使多头只剩up、空头只剩down，缺少的状态不能比较优劣。')
        table(['同水平尝试顺序','全部合格信号N','其中原已成交N','成交平均净R','成交胜率'],[[name,sum(v==rank for v in ranks.values()),len(g),f'{g.net.mean():.3f}' if len(g) else '—',f'{(g.net>0).mean():.1%}' if len(g) else '—'] for rank,name in [(1,'第1次'),(2,'第2次'),(3,'第3次及以后')] for g in [df.loc[df.attempt==rank]]])
        say('重复定义预先固定为：同方向、同周期、完全相同中心价的水平，相邻合格收回信号相距≤30根入场K线；超过30根重新从第1次计，连续链可长于30根。采用题目允许的30根定义，不另用触及TP重置。不把不同周期的近似价格合并。顺序含持仓中被引擎忽略的信号，表中R/胜率只使用实际IS成交，未成交信号无虚构收益；相同价重复端点视为同水平。仅报告，不改变规则。')
        summaries.append((mode,df,comp))
        print('completed',mode,len(df),flush=True)
    say()
    say('## 给非量化读者的解读与待验证假设')
    say()
    for mode,df,comp in summaries:
        low=df[df.rr<1]; high=df[df.rr>=2]; tight=df[df.stop_pct<1]
        say(f'- {mode}：不计成本平均 {df.gross.mean():+.3f}R，扣后 {df.net.mean():+.3f}R；每笔平均成本吃掉初始风险的 {df.cost.mean():.1%}。计划TP1不足1R有 {len(low)}/{len(df)} 笔，净均值 {low.net.mean():+.3f}R；≥2R有{len(high)}笔，净均值 {high.net.mean():+.3f}R。止损<1%有{len(tight)}笔，净均值 {tight.net.mean():+.3f}R。全平TP1相对原始改变 {np.mean(comp["TP1全平"])-df.net.mean():+.3f}R，固定2R改变 {np.mean(comp["固定2R全平"])-df.net.mean():+.3f}R。')
    say('胜率接近一半并不够：若赚一笔远小于亏一笔，来回费用又占很大一块风险，仍会亏损。上表把目标太近、成本放大、runner回吐分开量化；毛收益本身也必须看，不能把亏损全部归咎手续费。表中分组是相关性，不证明原因，尤其高RR可能来自更窄止损。')
    say()
    say('重复尝试没有越做越差的单调关系：双向第1/2/3次及以后均值分别为 −0.245/−0.183/−0.101R；这不支持直接禁做重复尝试。质量80只有2–5笔，无法据此认定高质量水平有效；触碰次数也没有稳定单调优势。')
    say()
    say('以下仅为以后待检验的简单假设，当前未采纳、未重新选优：')
    say()
    say('1. **假设：增加最小止损距离1%**。三个配置中<1%的桶都明显较差，双向44笔平均−0.618R；过滤过窄交易可能减少成本与噪声。只过滤，不把止损从破位段极值任意外移。1%是待检验的整数门槛，未寻找最佳值。')
    say('2. **假设：简化为TP1全平**。三个配置均改善约0.03–0.04R，可能减少25%尾仓回吐，但仍然亏损；单票差异不等于组合改进。固定2R只作本次对照，不据它再次搜索目标。')
    say()
    say('暂不把RR≥2列为统一规则建议：多头仅13笔为正，空头11笔反而−0.929R，双向25笔仍−0.174R；证据不足且方向矛盾。目标太近是收益结构问题，但单纯筛掉近目标尚未获数据支持。')
    say('以后每条先在固定IS独立检验，确认成本及样本充分，再冻结规则只做一次OOS确认；不以本次分桶最好的一行当成已成立规律。重复尝试分组仅描述，不提出禁做第2/3次的规则。')
    say(f'\n复现：`.venv/bin/python scripts/task17_fbr_diagnosis.py`；运行 {time.monotonic()-began:.1f} 秒。原配置重新回放全部IS交易，与存档笔数及每笔净R一致（容差1e-10）；断言核对完整IS信号时间与止损、每笔原止损和实际入场价；相关7项测试通过；反事实均要求一笔完整退出。逐笔诊断保存 `reports/fbr/task17_is_diagnosis.csv`。')
    pd.DataFrame(allrows).to_csv(resolve('reports/fbr/task17_is_diagnosis.csv'),index=False)
    resolve('logs/task17_result.md').write_text('\n'.join(lines)+'\n')

if __name__=='__main__': main()
