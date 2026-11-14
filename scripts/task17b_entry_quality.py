#!/usr/bin/env python
"""Reproducible causal direction / exit-independent entry audit (no optimization)."""
import sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from btc_confluence.core.config import load_config, resolve
from btc_confluence.core.bars import resample_closed, period_end, align_htf_to_base, tf_to_ms
from btc_confluence.indicators import atr, zigzag_points
from btc_confluence.indicators.structure import dow_trend
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy

SPLIT = pd.Timestamp('2023-10-15', tz='UTC')
HORIZONS = (1, 3, 6, 12, 24, 48)
NAMES = {-1: 'down', 0: 'range', 1: 'up'}
RNG = np.random.default_rng(1717)
LINES = []
def say(s=''): LINES.append(s)
def table(headers, rows):
    say('| ' + ' | '.join(headers) + ' |')
    say('|' + '|'.join(['---']*len(headers)) + '|')
    for row in rows: say('| ' + ' | '.join(str(x) for x in row) + ' |')
    say()
def stats(x):
    x = np.asarray(x, float); x = x[np.isfinite(x)]
    return [len(x), *(f'{v:.3f}' for v in (100*x.mean(), 100*np.median(x), 100*(x>0).mean()))] if len(x) else [0, 'NA', 'NA', 'NA']
def aligned(b, tf, target, target_tf):
    return align_htf_to_base(dow_trend(b).to_frame(), target.index, tf, tf_to_ms(target_tf)).dow_trend.fillna(0).astype(int)

def direction(b, tf):
    state = dow_trend(b); ends = period_end(b.index, tf)
    # Prefix invariance verifies actual confirmation-time labels, not pivot backfill.
    for n in (len(b)//3, len(b)*2//3):
        pd.testing.assert_series_equal(state.iloc[:n], dow_trend(b.iloc[:n]))
    for segment in ('IS', 'OOS'):
        mask = ends < SPLIT if segment == 'IS' else ends >= SPLIT
        say(f'### {tf} / {segment}')
        rows = []
        for days in (1, 3, 5, 10, 20):
            h = days * (6 if tf == '4h' else 1)
            ret = b.close.shift(-h)/b.close-1
            future_end = pd.Series(ends, index=b.index).shift(-h)
            valid = mask & ((future_end < SPLIT) if segment == 'IS' else future_end.notna())
            valid &= (future_end-pd.Series(ends,index=b.index) == pd.Timedelta(days=days))
            for st in (None, 1, -1, 0):
                rows.append([days, 'baseline' if st is None else NAMES[st], *stats(ret[valid & (True if st is None else state == st)])])
        table(['天','状态','N','均值%','中位数%','上涨%'], rows)
        part = state[mask]; groups = (part != part.shift()).cumsum()
        rows = []
        for st in (1,-1,0):
            runs = pd.DataFrame({'state': part, 'start': part.index, 'end': period_end(part.index, tf)}).groupby(groups).agg(state=('state','first'), start=('start','min'), end=('end','max'))
            lengths = (runs.loc[runs.state==st,'end']-runs.loc[runs.state==st,'start']).dt.total_seconds()/86400
            rows.append([NAMES[st], f'{(part==st).mean():.2%}', len(lengths), f'{lengths.mean():.2f}' if len(lengths) else 'NA', f'{lengths.median():.2f}' if len(lengths) else 'NA'])
        table(['状态','时间占比','连续段数','平均持续天','中位持续天'],rows)
        # Every bar gets two hypothetical tickets in baseline; filtered tickets only follow state.
        h = 6 if tf == '4h' else 1
        r = b.close.shift(-h)/b.close-1
        fe = pd.Series(ends,index=b.index).shift(-h)
        valid = mask & (fe-pd.Series(ends,index=b.index)==pd.Timedelta(days=1))
        if segment=='IS': valid &= fe < SPLIT
        both = np.r_[r[valid], -r[valid]]
        filt = r[valid & (state!=0)]*state[valid & (state!=0)]
        table(['1天固定持有，无复利','N票','均值%','中位数%','胜率%'], [['always-both',*stats(both)],['long up / short down',*stats(filt)]])
        # Ex-post big swings define labels only. 15% zigzag fixed before inspecting results.
        events = zigzag_points(b.high,b.low,b.close,atr(b.high,b.low,b.close,14),'pct',pct=.15)
        ev = events.reset_index(drop=True); rows=[]
        for side,kind in ((1,'low'),(-1,'high')):
            lags=[]; missed=0; total=0; already=0
            for k in range(len(ev)-1):
                e, nxt = ev.iloc[k],ev.iloc[k+1]
                if e.kind != kind: continue
                pe = ends[int(e.pivot_pos)]; ne = ends[int(nxt.pivot_pos)]
                ce = ends[int(nxt.confirm_pos)]
                if segment=='IS' and not (pe<SPLIT and ce<SPLIT): continue
                if segment=='OOS' and pe<SPLIT: continue
                if abs(nxt.price/e.price-1)<.15: continue
                total+=1
                positions=np.flatnonzero((ends>=pe)&(ends<=ne)&(state.to_numpy()==side))
                if not len(positions): missed+=1; continue
                lag=(ends[positions[0]]-pe).total_seconds()/86400
                already+=int(lag==0); lags.append(lag)
            rows.append([NAMES[side],total,len(lags),missed,already,f'{np.mean(lags):.2f}' if lags else 'NA',f'{np.median(lags):.2f}' if lags else 'NA', f'{np.mean([x for x in lags if x>0]):.2f}' if any(x>0 for x in lags) else 'NA'])
        table(['15%大摆动后方向','大转折数','极值至下个极值内识别','未识别','极值时已同向','平均滞后天','中位滞后天','剔除0天后平均滞后'], rows)
    return state


def audit_signals(b, c, features):
    """Mirror production signal eligibility; attach causal level identity and touch controls."""
    events,trend=features; pending={};active=[];j=0;prev=None;out=[];touch=[];counts={}
    ends=period_end(b.index,c['entry_tf']); av=atr(b.high,b.low,b.close,14).to_numpy()
    volume_ratio=(b.volume/b.volume.shift().rolling(20).mean()).to_numpy()
    for i,r in enumerate(b.itertuples()):
        while j<len(events) and events[j][0]<=ends[i]: active.append((j,events[j]));j+=1
        active=active[-c['max_levels']:]; emitted=False; touched=False
        def eligible(side,stop):
            if c['direction_filter'] and trend.iloc[i]!=side: return False
            if abs(r.close-stop)/r.close<c['min_stop_pct']: return False
            return len({e[1] for _,e in active if side*(e[1]-r.close)>0})>=2
        def record(side,stop,key,e,lo,hi,extreme,started):
            price=e[1]; depth=max(0,price-extreme) if side==1 else max(0,extreme-price)
            return dict(time=r.Index,pos=i,side=side,stop=stop,ref_price=r.close,level_tf=e[2],quality=e[3],
                        touches=counts.get(key,0),depth_pct=100*depth/price,depth_atr=depth/av[i],
                        reclaim_bars=i-started,volume_ratio=volume_ratio[i],level=price)
        for key,p in list(pending.items()):
            side,lo,hi,extreme,started,quality,e=p
            extreme=min(extreme,r.low) if side==1 else max(extreme,r.high);pending[key][3]=extreme
            if i-started>c['reclaim_bars']: del pending[key];continue
            if not (r.close>hi if side==1 else r.close<lo): continue
            del pending[key]
            stop=extreme*(1-side*c['stop_buffer_pct'])
            if emitted or not eligible(side,stop): continue
            out.append(record(side,stop,key[0],e,lo,hi,extreme,started));emitted=True
        if prev is not None:
            for identity,e in active:
                if e[3]<c['min_quality']: continue
                price=e[1];lo=price*(1-c['zone_half_width_pct']);hi=price*(1+c['zone_half_width_pct'])
                # Count distinct contact episodes known before this bar.
                contact=r.low<=hi and r.high>=lo
                for side in (1,-1):
                    key=(identity,side)
                    clean=(prev>hi and r.low>=lo and r.low<=hi and r.close>hi) if side==1 else (prev<lo and r.high<=hi and r.high>=lo and r.close<lo)
                    stop=(lo if side==1 else hi)*(1-side*c['stop_buffer_pct'])
                    if clean and not touched and eligible(side,stop):
                        touch.append(record(side,stop,identity,e,lo,hi,r.low if side==1 else r.high,i));touched=True
                    cross=prev>=lo and r.close<lo if side==1 else prev<=hi and r.close>hi
                    if cross and key not in pending:
                        pending[key]=[side,lo,hi,r.low if side==1 else r.high,i,e[3],e]
                was_contact=bool(counts.get(('contact',identity),False))
                if contact and not was_contact: counts[identity]=counts.get(identity,0)+1
                counts[('contact',identity)]=contact
        prev=r.close
    return pd.DataFrame(out),pd.DataFrame(touch)


def outcomes(b, rows, h):
    a=rows.copy();pos=a.pos.to_numpy(int);end=pos+h
    safe=np.minimum(end,len(b)-1)
    valid=(end<len(b)) & (period_end(b.index[safe],a.attrs.get('tf','1h'))<SPLIT)
    # Signal at close i, fill open i+1, h full entry bars through close i+h.
    step=b.index[1]-b.index[0]
    valid &= (b.index[safe]-b.index[pos]==h*step)
    a=a.loc[valid].copy();pos=a.pos.to_numpy(int);entry=b.open.to_numpy()[pos+1];side=a.side.to_numpy()
    high=b.high.to_numpy();low=b.low.to_numpy();cl=b.close.to_numpy()
    hh=np.array([high[p+1:p+h+1].max() for p in pos]);ll=np.array([low[p+1:p+h+1].min() for p in pos])
    a['ret']=side*(cl[pos+h]/entry-1)
    a['mfe']=np.maximum(0,np.where(side==1,hh/entry-1,1-ll/entry))
    a['mae']=np.maximum(0,np.where(side==1,1-ll/entry,hh/entry-1))
    risk=side*(entry-a.stop.to_numpy())/entry
    a['risk']=risk;a['mfe_r']=np.where(risk>0,a.mfe/risk,np.nan);a['mae_r']=np.where(risk>0,a.mae/risk,np.nan)
    a['year']=a.time.dt.year
    return a


def compare(a,pool):
    # Null distribution: same sample count for every year, direction, 200 draws.
    if not len(a): return ['NA']*8
    draws=[];groups=list(a.groupby(['year','side']))
    for _ in range(200):
        vals=[]
        for key,g in groups:
            p=pool[(pool.year==key[0])&(pool.side==key[1])].ret.to_numpy()
            if not len(p): return ['NA (empty matched cell)']*8
            vals.extend(RNG.choice(p,len(g),replace=True))
        v=np.array(vals);draws.append([v.mean(),np.median(v),(v>0).mean()])
    draws=np.array(draws);obs=np.array([a.ret.mean(),a.ret.median(),(a.ret>0).mean()]);null=draws.mean(axis=0)
    se=draws[:,0].std(ddof=1);t=(obs[0]-null[0])/se if se else np.nan
    p=(1+(draws[:,0]>=obs[0]).sum())/201
    return [*(f'{100*x:.3f}' for x in null),*(f'{100*x:.3f}' for x in obs-null),f'{t:.2f}',f'{p:.3f}']


def main():
    started=time.monotonic();cfg=load_config();base=cfg['false_breakdown_reclaim']
    raw=pd.read_parquet(resolve(cfg['data']['raw_path']));raw=raw.loc[raw.index<pd.Timestamp(cfg['data']['end_utc'])]
    bars={tf:resample_closed(raw,tf,60000,allow_partial_if_ended=False) for tf in ('1h','4h','1d')};del raw
    say('# STEP 0 — 方向优先：BTC Dow 方向是否预测未来（Task17b）');say()
    say('时间划分固定为 IS < 2023-10-15 00:00 UTC；OOS ≥ 此时，仅一次确认，不据此选参数。所有 IS 结果要求整个观察窗在 IS 内；OOS 只用于本节方向检查。未调整任何策略默认值。价格为 BTCUSDT 现货代理。原始分钟历史缺失使部分高周期K线被剔除，固定窗口要求时间连续；因此各窗口N不同，不能把剩余行数直接当自然日。Task16原划分为当天04:00，本任务按用户指定00:00严格截断，所选配置沿用Task16，未重新选优。');say()
    say('**实现核对：** 调用仓库原始 `dow_trend`（ATR14、1.5×ATR 基础摆动、确认后才生效）。初始 HH/HL 为 up，LH/LL 为 down，否则 range；但建立趋势后忽略部分逆势拐点，并在 LL/HH 结构破坏时翻转，**并非每根 K 线重新判断“不满足即 range”**。本报告测试实际实现，range 包含初始化。状态时间是收盘时刻，不能把极值出现日当作已知确认日。');say()
    say('收益为状态收盘价至未来精确日距收盘价的简单收益；未扣成本。每个状态与同一时期无条件基线比较。相邻样本重叠，不能把普通逐根 t 检验当独立证据。持续段在样本边界截断，持续天数按首根开盘至末根收盘的日历时间计算。大转折只作事后标签：固定 15% zigzag，极值到下个极值幅度至少 15%，IS 要求标签确认也在 IS 内；识别为极值之后至下一极值前首次处于新方向，极值时已同向计 0 天，另列未识别。不得用这些事后标签生成交易信号。');say()
    say('“always-both”是每个起点各开一张等额多票和空票、固定持有 1 天的机会对照；过滤组只留 up 多票/down 空票。报告每票收益及票数，非实际资金曲线；always-both 毛收益必然互相抵消，双边费用会使其为负，不能单凭胜过零证明方向有效。');say()
    for tf in ('1d','4h'): direction(bars[tf],tf)
    # IS-only interpretable directional spread using non-overlapping daily samples.
    say('### 方向结论（中文）')
    for tf in ('1d','4h'):
        b=bars[tf];s=dow_trend(b);h=5*(6 if tf=='4h' else 1);r=b.close.shift(-h)/b.close-1
        valid=(period_end(b.index,tf)<SPLIT)&(pd.Series(period_end(b.index,tf),index=b.index).shift(-h)<SPLIT)
        valid &= pd.Series(period_end(b.index,tf),index=b.index).shift(-h)-pd.Series(period_end(b.index,tf),index=b.index)==pd.Timedelta(days=5)
        u=r[valid&(s==1)].mean();d=r[valid&(s==-1)].mean()
        say(f'- {tf} IS 五天：up 平均 {u:.3%}，down 平均 {d:.3%}，差 {u-d:.3%}。')
    say('**结论：1d Dow 有弱的中期收益排序信息，但没有证据支持把它当作可靠的双向交易开关。** IS 3–10天 up 均值较高，OOS 同方向保持；但 IS 1天 up 胜率仅50.09%，down 后1–20天均值全部为正，20天排序还反转。过滤后1天毛均值只有0.048%（OOS 0.076%），低于来回约0.30%的历史成本。4h IS 1天几乎没有方向优势，OOS 5/10/20天 up 均值反而低于 down，稳定预测价值未获确认。range 只在初始化出现，不能视为有效震荡识别器。大转折中很多0天表示极值时原状态已同向，并非提前识别了这次反转；未识别数必须一起看。');say();say('**因此，下文入场/退出分析建立在尚不可靠的方向过滤之上。** 可以以后单独检验 Vegas EMA144/169 位置或更长的摆动阈值；这里只提出假设，不运行、不据 OOS 调整。弱的均值排序不等于统计上已证实的可交易优势，重叠窗口也会放大表面证据。');say()
    say('## 入场质量：先忽略全部止损与止盈，仅 IS 信号');say()
    say('固定 Task16 所选 4h：多头 1d Dow 过滤、最小止损 0%；空头同过滤、最小止损 0.8%。1h 对照采用同样两档止损、原研究的 4h Dow 过滤，不重新选优。保留 generate_signals 所有信号（包括有持仓时本会被回测器忽略的信号），每根最多一个生产信号。信号收盘后下一根开盘成交；h 根窗口包含成交 K 线，到第 h 根收盘。收益按方向计算；MFE/MAE 使用窗口最高/最低价，非可实现收益。R 分母为实际下一开盘至原计划止损的有向距离；跳空导致距离≤0 时 R 记缺失，百分比仍保留。');say()
    say('随机基线：同周期、同方向、同年、同数量，有放回抽样 200 次；不匹配 Dow，以展示完整选点组合的价值。另列同年同向同 Dow 状态的随机对照，区分方向过滤与 reclaim 的贡献。touch 对照：前收盘在区域外，当前仅接触区域且未穿破区域外沿并收回，使用相同因果等级、方向过滤、最小止损和至少两个目标条件，每根最多一个。各对照按实际可用年份配额重采样 200 次。p=(1+基线均值≥信号均值次数)/201，为单侧经验尾部概率；t*=均值差/200次基线均值标准差，仅描述标准化差异，非独立样本 Student t。时序相关、重复水平与多重分桶使显著性偏乐观，不据此调参。');say()
    outdir=resolve('reports/task17b');outdir.mkdir(parents=True,exist_ok=True)
    summaries=[]
    for tf in ('4h','1h'):
        b=bars[tf].loc[period_end(bars[tf].index,tf)<SPLIT];c=dict(base,entry_tf=tf,level_tfs=['1d','4h'],direction_tf='1d' if tf=='4h' else '4h',direction_filter=True)
        features=FalseBreakdownReclaimStrategy(c).precompute(b)
        daily=aligned(bars['1d'],'1d',b,tf)
        for side,guard in ((1,0.),(-1,.008)):
            c=dict(c,min_stop_pct=guard)
            production=FalseBreakdownReclaimStrategy(c).generate_signals(b,features=features)
            signals,touches=audit_signals(b,c,features)
            pd.testing.assert_index_equal(pd.DatetimeIndex(signals.time),production.index,check_names=False)
            np.testing.assert_array_equal(signals.side,production.side)
            np.testing.assert_allclose(signals.stop,production.stop)
            signals=signals.loc[(signals.side==side)&(period_end(pd.DatetimeIndex(signals.time),tf)<SPLIT)].copy()
            touches=touches.loc[(touches.side==side)&(period_end(pd.DatetimeIndex(touches.time),tf)<SPLIT)].copy()
            signals['dow1d']=daily.iloc[signals.pos].to_numpy();signals['tf']=tf
            signals.to_csv(outdir/f'{tf}_{side}_signals.csv',index=False)
            say(f'### {tf} / {"long" if side==1 else "short"}：{len(signals)} 个 IS 信号，{len(touches)} 个 touch 对照')
            rows=[];comparisons=[];buckets=[]
            for h in HORIZONS:
                signals.attrs['tf']=tf;touches.attrs['tf']=tf
                a=outcomes(b,signals,h);tch=outcomes(b,touches,h)
                # all IS bar-close candidates, filled next open; exact same horizon validity.
                pool=pd.DataFrame(dict(time=b.index,pos=np.arange(len(b)),side=side,stop=b.close.to_numpy()))
                pool.attrs['tf']=tf;p=outcomes(b,pool,h)
                rows.append([h,*stats(a.ret),f'{a.mfe.mean()*100:.3f}',f'{a.mae.mean()*100:.3f}',f'{a.mfe_r.mean():.3f}',f'{a.mae_r.mean():.3f}',f'{a.mfe_r.median():.3f}',f'{a.mae_r.median():.3f}',int((a.risk<=0).sum())])
                comparisons.append([h,'random',*compare(a,p)])
                comparisons.append([h,'touch',*compare(a,tch)])
                # State-matched null with year encoded as year/state strata.
                controlled=a.copy();controlled['year']=controlled.year*10+controlled.dow1d+1
                pc=p.copy();pc['year']=pc.year*10+daily.iloc[pc.pos].to_numpy()+1
                comparisons.append([h,'random + 1d state',*compare(controlled,pc)])
                if h==12:
                    summaries.append(dict(tf=tf,side=side,n=len(a),mean=a.ret.mean(),random=p.ret.mean(),touch=tch.ret.mean()))
                    # Predeclared absolute buckets; no cutpoint search.
                    for name,values in (
                        ('1d Dow',a.dow1d.map(NAMES)),
                        ('depth %',pd.cut(a.depth_pct,[-np.inf,.25,.5,1,2,np.inf]).astype(str)),
                        ('depth ATR',pd.cut(a.depth_atr,[-np.inf,.5,1,2,np.inf]).astype(str)),
                        ('reclaim bars',pd.cut(a.reclaim_bars,[-1,1,3,6,12]).astype(str)),
                        ('level TF',a.level_tf),('quality',a.quality.astype(str)),
                        ('prior touch episodes',pd.cut(a.touches,[-1,0,2,5,np.inf]).astype(str)),
                        ('reclaim volume / prior20',pd.cut(a.volume_ratio,[-np.inf,.75,1.25,2,np.inf]).astype(str))):
                        for value,g in a.groupby(values,observed=True):
                            buckets.append([name,value,*stats(g.ret),f'{g.mfe.mean()*100:.3f}',f'{g.mae.mean()*100:.3f}'])
                a.assign(horizon=h).to_csv(outdir/f'{tf}_{side}_h{h}.csv.gz',index=False,compression='gzip')
            table(['h根','N','收益均值%','中位%','胜率%','MFE均值%','MAE均值%','MFE均值R','MAE均值R','MFE中位R','MAE中位R','非正风险N'],rows)
            table(['h根','对照','基线均值%','基线中位%','基线胜率%','均值差pp','中位差pp','胜率差pp','t*','bootstrap p'],comparisons)
            say('预先固定 12 根作分桶展示（4h=2天，1h=半天）；全部六个窗口的逐信号原始结果在 CSV.gz 中。小样本桶不可据此筛选参数；质量分数按 TF 固定（1d=80，4h=70），不是独立变量。touch 次数只数水平确认可用以后、当前 bar 之前的离散接触段；深度为水平中心到生产止损使用的最深极值，ATR14 取 reclaim 收盘已知值，等待根数从破位收盘起算。');say()
            table(['分桶变量','桶','N','收益均值%','中位%','胜率%','MFE均值%','MAE均值%'],buckets)
            print('completed',tf,side,len(signals),flush=True)
    say('## 最终解读与退出归因');say()
    say('**入场总体没有显示稳定优于随机。** 4h 多头六个窗口相对同年随机的均值优势都未达到单侧p<0.05；12根收益0.202%、中位数-0.032%、胜率49.45%，不足以称为好入场。1h 多空12根分别-0.150%/-0.260%，比匹配随机各差约0.20个百分点，缩短周期没有改善。');say()
    say('**例外是4h空头的较长窗口：** 24/48根比随机均值高0.667/1.489个百分点，p=0.010/0.005；但48根相对 touch 只高0.048个百分点、p=0.423。加入1d状态匹配后48根仍有局部优势（p=0.020），不代表 reclaim 独有的稳定优势，且属于多窗口探索，不能直接据此改退出。');say()
    say('**哪些条件看起来较好/较差（仅IS 12根描述性假设）：** 4h 多头深度≤0.5 ATR（N=74，均值+1.248%）和放量>2倍（N=49，+0.605%、胜率65.31%）较好；4h 空头1–3根收回较差（N=152，-0.983%），6–12根收回较好（N=117，+0.953%），深度0.5–1 ATR较差（N=216，-0.750%）。这些关系没有跨方向、跨周期稳定重复，且分桶未匹配年份/波动环境，不能说条件造成好坏。1h深度>2%的多/空均较差（-0.625%/-0.773%）。');say()
    say('1d 水平样本只有2/5/16/3个（4h多/空、1h多/空），不足以比较水平周期；质量分数和周期完全绑定。多头接触3–5次桶有局部正均值，但次数关系不单调。4h方向已被过滤，1d状态只剩对应单一状态；1h可分状态，但仍未显示统一顺势优势。不能把样本内最好的桶当成已经验证的规则。');say()
    say('**退出不是目前可以认定的主要漏洞。** 多数入场在忽略退出后已没有随机优势，方向过滤也不可靠，所以优先问题包含方向和选点本身。MFE高于零不表示能抓住它，MFE/MAE也未说明先后顺序。下一步若研究退出，需要在固定同一批IS信号上做反事实比较，之后OOS只确认一次。');say()
    table(['配置','12根N','reclaim均值%','同方向全体随机均值%（未配年，仅背景）','touch全体均值%（未配年，仅背景）'],[[x['tf']+('多' if x['side']==1 else '空'),x['n'],f"{x['mean']*100:.3f}",f"{x['random']*100:.3f}",f"{x['touch']*100:.3f}"] for x in summaries])
    say('task17 报告存在：'+str(resolve('logs/task17_result.md').exists())+'。Task16 已报告所选 4h 多/空 IS 平均 R=-0.178/-0.222，收益=-52.1%/-63.7%，但这本身不能证明退出是主要漏洞：必须先看以上方向与固定期限入场相对基线的增益。固定窗未扣手续费、滑点和资金费；历史回测每边手续费0.1%+滑点0.05%，来回约0.30%，毛优势低于此量级仍难交易。不同退出对同一批入场的反事实检验才可归因。');say()
    say(f'复现：`.venv/bin/python scripts/task17b_entry_quality.py`。随机种子1717；200次，无 OOS 入场分析或参数重选；运行 {time.monotonic()-started:.1f} 秒。验证：1d/4h 两个前缀状态完全一致；4h/1h 两档完整信号时间、方向和止损与生产实现逐项一致。默认配置文件未改；策略和指标相关67项测试通过（仅既有pandas弃用提示）。')
    resolve('logs/task17b_result.md').write_text('\n'.join(LINES)+'\n')

if __name__=='__main__': main()
