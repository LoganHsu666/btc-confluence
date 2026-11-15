#!/usr/bin/env python3
"""Frozen long-only volume event study. No strategy mutation or trading access."""
import sys, json, time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import pandas as pd
from btc_confluence.core.config import load_config, resolve
from btc_confluence.core.bars import resample_closed, period_end, tf_to_ms
from btc_confluence.indicators import atr, zigzag_points
from btc_confluence.levels.key_levels_v2 import KeyLevelsV2
from btc_confluence.strategies.false_breakdown_reclaim import FalseBreakdownReclaimStrategy
from btc_confluence.backtest import _clean
SPLIT=pd.Timestamp('2023-10-15',tz='UTC')
TFS=('15m','1h','4h'); HORIZONS=(6,12,24); DRAWS=1000
FEATURES=('vol_break_vs_last_visit','vol_break_vs_mean_visits','norm_break_vs_last_visit','norm_break_vs_mean_visits','leg_vs_last_visit','leg_vs_mean_visits','norm_leg_vs_last_visit','norm_leg_vs_mean_visits','vol_reclaim_vs_break','reclaim_norm','leg_norm','depth_atr','speed')


def visit_record(b, norm, start, end, role, lo, hi):
    """Project one causally confirmed 4h held test to entry bars."""
    w=b.loc[(b.index>=start)&(b.index<end)]
    if w.empty:return None
    # Visit ends at confirmation; contact bars precede the departure.
    contact=w.loc[(w.low<=hi)&(w.high>=lo)]
    if contact.empty:return None
    touch=contact.low.idxmin(); leg=w.loc[:touch]
    return dict(start=start,end=end,role=role,zone_lo=lo,zone_hi=hi,touch_time=touch,
                touch_volume=float(b.loc[touch,'volume']),touch_norm=float(norm.loc[touch]),
                volume_sum=float(w.volume.sum()),norm_sum=float(norm.loc[w.index].sum(min_count=len(w))),
                leg_sum=float(leg.volume.sum()),leg_norm=float(norm.loc[leg.index].sum(min_count=len(leg))))


def histories(b,tf):
    """Replay original tracker, retaining immutable completed-test provenance."""
    b4=resample_closed(b,'4h',tf_to_ms(tf),False); a4=atr(b4.high,b4.low,b4.close,14)
    endpoints=[]
    for source in ('1d','4h'):
        x=resample_closed(b,source,tf_to_ms(tf),False)
        for e in zigzag_points(x.high,x.low,x.close,atr(x.high,x.low,x.close,14),'atr',3.).itertuples():
            endpoints.append((period_end(pd.DatetimeIndex([e.confirm_time]),source)[0],e.price,source))
    endpoints.sort(); tracker=KeyLevelsV2(2);j=0;pending={}; visits={};sources={};created={}; snapshots=[]
    norm=b.volume/b.volume.shift(1).rolling(200,min_periods=200).median()
    for i,r in enumerate(b4.itertuples()):
        end=r.Index+pd.Timedelta(hours=4); es=[]
        while j<len(endpoints) and endpoints[j][0]<=end:es.append(endpoints[j]);j+=1
        old={z.identity:(z.touches,z.testing,z.lo,z.hi) for z in tracker.zones}
        def annotated_prices():
            # Generator runs inside the production endpoint loop, so each
            # source observes exactly the merge state used for that endpoint.
            for _,price,source in es:
                near=[zone for zone in tracker.zones if max(zone.lo-price,price-zone.hi,0)<=.5*a4.iloc[i]]
                key=min(near,key=lambda zone:(abs(zone.price-price),zone.identity)).identity if near else len(tracker.zones)
                sources.setdefault(key,set()).add(source)
                yield price
        tracker.step(r.high,r.low,r.close,a4.iloc[i],annotated_prices())
        for zone in tracker.zones:
            k=zone.identity;before=old.get(k,(0,0,zone.lo,zone.hi))
            created.setdefault(k,end);sources.setdefault(k,set())
            if zone.touches>before[0] and k in pending:
                start,role,lo,hi=pending[k]
                v=visit_record(b,norm,start,end,role,lo,hi)
                if v:visits.setdefault(k,[]).append(v)
            if zone.testing and not before[1]:pending[k]=(r.Index,zone.testing,zone.lo,zone.hi)
            if not zone.testing:pending.pop(k,None)
        snapshots.append((end,{z.identity:dict(tests=z.touches,sources=sorted(sources[z.identity])) for z in tracker.valid()}))
    return visits,snapshots,norm


def event_features(b,tf,signals,visits,snapshots,norm,trend):
    av=atr(b.high,b.low,b.close,14); out=[];j=0;active={}
    for t,s in signals.loc[signals.side==1].iterrows():
        end=t+pd.Timedelta(milliseconds=tf_to_ms(tf))
        while j<len(snapshots) and snapshots[j][0]<=end:active=snapshots[j][1];j+=1
        d=json.loads(s.detail); start=pd.Timestamp(d['break_time']); k=d['level_id'];leg=b.loc[start:t]; lowtime=leg.low.idxmin(); leg=leg.loc[:lowtime]
        # Only tests confirmed before this breakdown can establish its level.
        prior=[v for v in visits.get(k,[]) if v['end']<=start]
        f=dict(tf=tf,time=t,reclaim_close=end,break_time=start,low_time=lowtime,zone_lo=d['zone_lo'],zone_hi=d['zone_hi'],breakdown_low=d['extreme'],stop=float(s.stop),level_id=k,prior_visits=prior,prior_held_tests=active.get(k,{}).get('tests',0),level_source=active.get(k,{}).get('sources',[]),daily_dow=int(trend.loc[t]),speed=int(b.index.get_loc(t)-b.index.get_loc(start)),depth_atr=max(0,d['zone_lo']-d['extreme'])/av.loc[t],break_volume=float(b.loc[start,'volume']),reclaim_volume=float(b.loc[t,'volume']),reclaim_norm=float(norm.loc[t]),leg_volume=float(leg.volume.sum()),leg_norm=float(norm.loc[leg.index].sum(min_count=len(leg))))
        def ratio(a,v):return a/v if np.isfinite(v) and v>0 else np.nan
        for label,key,a in [('vol_break','touch_volume',f['break_volume']),('norm_break','touch_norm',float(norm.loc[start])),('leg','leg_sum',f['leg_volume']),('norm_leg','leg_norm',f['leg_norm'])]:
            vals=[v[key] for v in prior]
            f[label+'_vs_last_visit']=ratio(a,vals[-1]) if vals else np.nan
            f[label+'_vs_mean_visits']=ratio(a,float(np.mean(vals))) if vals else np.nan
        f['vol_reclaim_vs_break']=ratio(f['reclaim_volume'],f['break_volume'])
        out.append(f)
    return out


def freeze(events,thresholds=None):
    if thresholds is None:
        thresholds={}
        for name in FEATURES:
            x=[e[name] for e in events if e['reclaim_close']<SPLIT and np.isfinite(e[name])]
            thresholds[name]=list(np.quantile(x,[1/3,2/3])) if x else [None,None]
    for e in events:
        e['buckets']={k:('missing' if not np.isfinite(e[k]) or q[0] is None else ('low' if e[k]<=q[0] else 'mid' if e[k]<=q[1] else 'high')) for k,q in thresholds.items()}
        e['C1']=bool(e['norm_break_vs_mean_visits']<1 and e['vol_reclaim_vs_break']>1)
        e['C2']=e['buckets']['leg_norm']=='high' and e['buckets']['depth_atr']=='low'
        e['C3']=e['C1'] and e['speed']<=3
    return thresholds


def outcome(raw,entry_time,entry,stop,low,h,tf):
    end=entry_time+pd.Timedelta(milliseconds=tf_to_ms(tf)*h)
    a=raw.index.searchsorted(entry_time);z=raw.index.searchsorted(end)
    if z-a!=h*tf_to_ms(tf)//60000 or a>=len(raw) or raw.index[a]!=entry_time:return None
    if '_study_arrays' not in raw.attrs:
        raw.attrs['_study_arrays']=(raw.low.to_numpy(),raw.high.to_numpy(),raw.close.to_numpy())
    la,ha,ca=raw.attrs['_study_arrays'];risk=entry-stop
    if risk<=0:return None
    lows=la[a:z];highs=ha[a:z];length=z-a
    def first(x):
        ix=np.flatnonzero(x);return int(ix[0]) if len(ix) else length+1
    st=first(lows<=stop);hit1=first(highs>=entry+risk);hit2=first(highs>=entry+2*risk)
    net1=first(highs>=entry+risk+entry*.003);net2=first(highs>=entry+2*risk+entry*.003)
    ret=(float(ca[z-1])/entry-1)*100; mfe=max(0,float(highs.max())/entry-1)*100;mae=max(0,1-float(lows.min())/entry)*100
    rp=risk/entry*100
    return dict(net_hit1=float(net1<st and net1<length),net_hit2=float(net2<st and net2<length),ret_pct=ret,net_ret_pct=ret-.30,mfe_pct=mfe,mae_pct=mae,mfe_r=mfe/rp,mae_r=mae/rp,ret_r=ret/rp,net_ret_r=(ret-.30)/rp,net_mfe_pct=mfe-.30,net_mae_pct=mae+.30,net_mfe_r=(mfe-.30)/rp,net_mae_r=(mae+.30)/rp,hit1=float(hit1<st and hit1<length),hit2=float(hit2<st and hit2<length),false_reclaim=float((lows<low).any()),stopped_first=float(st<=hit1 and st<length))


BASE_CACHE=None

def bootstrap(rows,base,random,rng):
    global BASE_CACHE
    if not rows:return dict(N=0,insufficient=True,metrics={})
    x=np.array([list(r.values()) for r in rows]);a=np.array([list(r.values()) for r in base]);r=np.array([list(v.values()) for v in random]);n=len(x)
    if BASE_CACHE is None or BASE_CACHE[0] is not base:
        am=[];ad=[]
        for start in range(0,DRAWS,25):
            count=min(25,DRAWS-start)
            ab=a.T[:,rng.integers(len(a),size=(count,len(a)))]
            am.extend(ab.mean(-1).T);ad.extend(np.median(ab,axis=-1).T)
        BASE_CACHE=(base,np.array(am),np.array(ad))
    _,am,ad=BASE_CACHE
    means=[];diff=[];rdiff=[];med=[];md=[];mr=[]
    for start in range(0,DRAWS,25):
        count=min(25,DRAWS-start)
        xb=x.T[:,rng.integers(n,size=(count,n))];rb=r.T[:,rng.integers(len(r),size=(count,n))]
        xm=xb.mean(-1).T;rm=rb.mean(-1).T
        xd=np.median(xb,axis=-1).T;rd=np.median(rb,axis=-1).T
        means.extend(xm);diff.extend(np.zeros_like(xm) if rows==base else xm-am[start:start+count]);rdiff.extend(xm-rm)
        med.extend(xd);md.extend(np.zeros_like(xd) if rows==base else xd-ad[start:start+count]);mr.extend(xd-rd)
    return dict(N=n,insufficient=n<30,metrics={k:dict(mean=float(x[:,i].mean()),median=float(np.median(x[:,i])),mean_ci=np.quantile(np.array(means)[:,i],[.025,.975]).tolist(),difference_all=float(x[:,i].mean()-a[:,i].mean()),ci_all=np.quantile(np.array(diff)[:,i],[.025,.975]).tolist(),difference_random=float(x[:,i].mean()-r[:,i].mean()),ci_random=np.quantile(np.array(rdiff)[:,i],[.025,.975]).tolist(),median_difference_all=float(np.median(x[:,i])-np.median(a[:,i])),median_ci_all=np.quantile(np.array(md)[:,i],[.025,.975]).tolist(),median_difference_random=float(np.median(x[:,i])-np.median(r[:,i])),median_ci_random=np.quantile(np.array(mr)[:,i],[.025,.975]).tolist()) for i,k in enumerate(rows[0])})


def viewer(events,frames,path):
    from scripts.make_trade_viewer import LIBRARY
    payload=[];windows={tf:{} for tf in frames};visit_windows_cache={}
    for e in events:
        v=dict(e);v['windows']={};v['visit_windows']=[]
        for tf,b in frames.items():
            p=b.index.searchsorted(e['time']); a=max(0,p-300);z=min(len(b),p+101)
            v['windows'][tf]=[int(b.index[a].timestamp()),int(b.index[z-1].timestamp())]
            for r in b.iloc[a:z].itertuples():
                stamp=int(r.Index.timestamp())
                windows[tf][stamp]=[stamp,round(r.open,4),round(r.high,4),round(r.low,4),round(r.close,4),round(r.volume,3)]
        for visit in e['prior_visits']:
            cachekey=visit['touch_time']
            if cachekey in visit_windows_cache:
                v['visit_windows'].append(visit_windows_cache[cachekey]);continue
            vw={}
            for tf,b in frames.items():
                p=b.index.searchsorted(visit['touch_time']);a=max(0,p-30);z=min(len(b),p+31)
                vw[tf]=[int(b.index[a].timestamp()),int(b.index[z-1].timestamp())]
                for r in b.iloc[a:z].itertuples():
                    stamp=int(r.Index.timestamp())
                    windows[tf][stamp]=[stamp,round(r.open,4),round(r.high,4),round(r.low,4),round(r.close,4),round(r.volume,3)]
            visit_windows_cache[cachekey]=vw
            v['visit_windows'].append(vw)
        payload.append(v)
    windows={tf:sorted(rows.values(),key=lambda x:x[0]) for tf,rows in windows.items()}
    data=json.dumps(_clean(dict(events=payload,windows=windows)),ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    html=r'''<!doctype html><meta charset="utf-8"><title>多头同支撑成交量研究</title><style>body{background:#101722;color:#d9e4ee;font:14px system-ui;margin:16px}select,button{margin:5px;padding:6px;background:#223044;color:white}#layout{display:flex}#chart{width:72vw;height:75vh}#side{width:24vw;overflow:auto;height:80vh;white-space:pre-wrap}h2{margin:6px}</style><h2>同一支撑：跌破后收回（仅研究）</h2><div id="filters"></div><button onclick="step(-1)">上一条</button><select id="event" onchange="draw()"></select><button onclick="step(1)">下一条</button><select id="view" onchange="draw(false)"><option>15m</option><option>1h</option><option>4h</option><option>1d</option></select><select id="history" onchange="draw(false)"></select><div id="layout"><div id="chart"></div><div id="side"></div></div><script>LIB</script><script>const D=DATA;let rows=[],chart,series;const filters={tf:['全部','15m','1h','4h'],sample:['全部','IS','OOS'],held:['全部','2','3'],combo:['全部','C1','C2','C3'],breakBucket:['全部','low','mid','high','missing'],reclaimBucket:['全部','low','mid','high','missing'],outcome:['全部','hit1','stopped_first']};const names={tf:'入场周期',sample:'样本',held:'守住次数',combo:'组合',breakBucket:'跌破/上次量分桶',reclaimBucket:'收回量分桶',outcome:'12根先后结果'};for(let k in filters){let s=document.createElement('select');s.id=k;s.innerHTML=filters[k].map(v=>`<option>${v}</option>`).join('');s.onchange=apply;document.querySelector('#filters').append(names[k],s)}function apply(){let f=Object.fromEntries(Object.keys(filters).map(k=>[k,document.getElementById(k).value]));rows=D.events.filter(e=>(f.tf==='全部'||e.tf===f.tf)&&(f.sample==='全部'||e.sample===f.sample)&&(f.held==='全部'||e.held==f.held)&&(f.combo==='全部'||e[f.combo])&&(f.breakBucket==='全部'||e.buckets.norm_break_vs_last_visit===f.breakBucket)&&(f.reclaimBucket==='全部'||e.buckets.reclaim_norm===f.reclaimBucket)&&(f.outcome==='全部'||e.outcomes['12']?.[f.outcome]===1));document.querySelector('#event').innerHTML=rows.map((e,i)=>`<option value="${i}">${e.tf} ${e.time} ${e.sample} 守住${e.held}</option>`).join('');draw()}function step(d){let s=document.querySelector('#event');s.selectedIndex=Math.max(0,Math.min(rows.length-1,s.selectedIndex+d));draw()}const labels={tf:'周期',time:'收回K线时间',reclaim_close:'收回确认时间',break_time:'跌破时间',low_time:'跌破段最低点时间',zone_lo:'支撑下沿',zone_hi:'支撑上沿',breakdown_low:'跌破段最低价',stop:'止损',level_id:'关键位编号',prior_visits:'历史已守住测试',prior_held_tests:'已守住次数',level_source:'关键位来源',daily_dow:'日线道氏状态',speed:'收回用时（根）',depth_atr:'跌破深度（ATR）',break_volume:'跌破K线量',reclaim_volume:'收回K线量',reclaim_norm:'归一化收回量',leg_volume:'跌破腿总量',leg_norm:'归一化跌破腿总量',vol_break_vs_last_visit:'跌破量/上次触碰量',vol_break_vs_mean_visits:'跌破量/历史平均触碰量',norm_break_vs_last_visit:'归一化跌破量/上次触碰量',norm_break_vs_mean_visits:'归一化跌破量/历史平均触碰量',leg_vs_last_visit:'跌破腿量/上次访问腿量',leg_vs_mean_visits:'跌破腿量/历史平均访问腿量',norm_leg_vs_last_visit:'归一化跌破腿量/上次',norm_leg_vs_mean_visits:'归一化跌破腿量/历史均量',vol_reclaim_vs_break:'收回量/跌破量',buckets:'分桶',held:'守住档位',sample:'IS/OOS',entry_time:'入场时间',entry:'入场价',risk_pct:'风险比例',outcomes:'观察期限结果',start:'访问开始',end:'守住确认',role:'测试角色（1支撑/-1阻力）',touch_time:'触碰K线',touch_volume:'触碰量',touch_norm:'归一化触碰量',volume_sum:'访问总量',norm_sum:'访问归一化总量',leg_sum:'访问腿总量',ret_pct:'毛收盘收益%',net_ret_pct:'净收盘收益%',hit1:'先到+1R',hit2:'先到+2R',false_reclaim:'假收回',stopped_first:'先止损'};function translate(v){if(Array.isArray(v))return v.map(translate);if(v&&typeof v==='object')return Object.fromEntries(Object.entries(v).filter(([k])=>!['windows','visit_windows'].includes(k)).map(([k,x])=>[labels[k]||k,translate(x)]));if(typeof v==='number')return Number(v.toFixed(4));return ({low:'低',mid:'中',high:'高',missing:'缺失'})[v]||v}function sec(t){return Date.parse(t)/1000}function draw(reset=true){let e=rows[+document.querySelector('#event').value];if(!e){if(chart){chart.remove();chart=null}document.querySelector('#side').textContent='没有符合条件的事件';document.querySelector('#history').innerHTML='';return}if(reset){document.querySelector('#view').value=e.tf;document.querySelector('#history').innerHTML='<option value="-1">当前事件</option>'+e.prior_visits.map((v,i)=>`<option value="${i}">历史测试 ${v.touch_time} 量 ${Math.round(v.touch_volume)}</option>`).join('')}let vi=+document.querySelector('#history').value;let bounds=vi>=0?e.visit_windows[vi]:e.windows;let tf=document.querySelector('#view').value,b=D.windows[tf].filter(x=>x[0]>=bounds[tf][0]&&x[0]<=bounds[tf][1]);if(chart)chart.remove();chart=LightweightCharts.createChart(document.querySelector('#chart'),{autoSize:true,layout:{background:{color:'#101722'},textColor:'#c8d4e4'},grid:{vertLines:{color:'#233244'},horzLines:{color:'#233244'}},timeScale:{timeVisible:true}});series=chart.addSeries(LightweightCharts.CandlestickSeries);series.setData(b.map(x=>({time:x[0],open:x[1],high:x[2],low:x[3],close:x[4]})));let vol=chart.addSeries(LightweightCharts.HistogramSeries,{priceFormat:{type:'volume'},priceScaleId:'volume'});vol.priceScale().applyOptions({scaleMargins:{top:.82,bottom:0}});vol.setData(b.map(x=>({time:x[0],value:x[5],color:x[4]>=x[1]?'#247c6b':'#963f52'})));for(let [p,n,c] of [[e.zone_lo,'支撑下沿 '+e.level_source,'#edba56'],[e.zone_hi,'支撑上沿','#edba56'],[e.entry,'入场','#4bbaf3'],[e.stop,'止损','#ee6570']])if(p)series.createPriceLine({price:p,color:c,lineWidth:1,title:n});let marks=[];function mark(t,text,color){if(sec(t)<b[0][0]||sec(t)>b.at(-1)[0]+({"15m":900,"1h":3600,"4h":14400,"1d":86400})[tf])return;let x=b.filter(x=>x[0]<=sec(t)).at(-1);if(x)marks.push({time:x[0],position:'belowBar',color,shape:'arrowUp',text})}for(let v of e.prior_visits)mark(v.touch_time,'历史测试量 '+Math.round(v.touch_volume),'#bfa8ef');mark(e.break_time,'跌破','#ee6570');mark(e.time,'收回','#65dab2');mark(e.entry_time,'入场','#4bbaf3');marks.sort((a,b)=>a.time-b.time);LightweightCharts.createSeriesMarkers(series,marks);chart.timeScale().fitContent();document.querySelector('#side').textContent='归一化：各根量÷此前200根量中位数。\nC1：较历史均量缩量跌破且收回量大于跌破量。\nC2：跌破段量高、深度低。\nC3：C1且3根内收回。\n缺失历史不补零。道氏状态：1上涨/-1下跌/0盘整。\n\n'+JSON.stringify(translate({...e,prior_visits:undefined}),null,2)+'\n\n历史已守住测试明细：\n'+JSON.stringify(translate(e.prior_visits),null,2)}apply();</script>'''
    library='/*'+(LIBRARY.parent/'lightweight-charts.NOTICE').read_text()+'\n'+(LIBRARY.parent/'lightweight-charts.LICENSE').read_text()+'*/\n'+LIBRARY.read_text()
    html=html.replace('LIB',library).replace('DATA',data)
    path.mkdir(parents=True,exist_ok=True);(path/'index.html').write_text(html)


def annotate_outcomes(out):
    """Account explicitly for every signal, including unusable forward windows."""
    counts={}
    for e in out['events']:
        key=f"{e['tf']}/{e['held']}/{e['sample']}"
        counts.setdefault(key,dict(signals=0,valid={str(h):0 for h in HORIZONS}))
        counts[key]['signals']+=1
        e['outcome_exclusions']={}
        for h in HORIZONS:
            if str(h) in e['outcomes']:
                counts[key]['valid'][str(h)]+=1
                continue
            if 'entry_time' not in e:reason='no next entry bar'
            elif e.get('risk_pct',0)<=0:reason='nonpositive entry minus stop'
            elif e['sample']=='IS' and pd.Timestamp(e['entry_time'])+pd.Timedelta(milliseconds=tf_to_ms(e['tf'])*h)>=SPLIT:reason='observation crosses IS boundary'
            else:reason='incomplete minute window or end of data'
            e['outcome_exclusions'][str(h)]=reason
    out['event_counts']=counts


def main():
    began=time.monotonic();cfg=load_config();raw=pd.read_parquet(resolve(cfg['data']['raw_path']));raw=raw.loc[raw.index<pd.Timestamp(cfg['data']['end_utc'])]
    frames={tf:resample_closed(raw,tf,60000,False) for tf in (*TFS,'1d')};rng=np.random.default_rng(2020);all_events=[];result={};thresholds={}
    for tf in TFS:
        b=frames[tf];visits,snapshots,norm=histories(b,tf)
        c=dict(cfg['false_breakdown_reclaim'],entry_tf=tf,level_tfs=['1d','4h'],direction_tf='1d',direction_filter=False,min_stop_pct=0.,level_generator='v2');c.pop('study',None)
        for held in (2,3):
            c['min_tests']=held;strategy=FalseBreakdownReclaimStrategy(c);features=strategy.precompute(b);sig=strategy.generate_signals(b,features=features)
            events=event_features(b,tf,sig,visits,snapshots,norm,features[1]); thresholds[f'{tf}/{held}']=freeze(events)
            for e in events:
                e['held']=held;e['sample']='IS' if e['reclaim_close']<SPLIT else 'OOS';p=b.index.get_loc(e['time']);e['outcomes']={}
                if p+1>=len(b):continue
                e['entry_time']=b.index[p+1];e['entry']=float(b.open.iloc[p+1])*1.0005;e['risk_pct']=(e['entry']-e['stop'])/e['entry']
                for h in HORIZONS:
                    if e['sample']=='IS' and e['entry_time']+pd.Timedelta(milliseconds=tf_to_ms(tf)*h)>=SPLIT:continue
                    o=outcome(raw,e['entry_time'],e['entry'],e['stop'],e['breakdown_low'],h,tf)
                    if o:e['outcomes'][str(h)]=o
            all_events.extend(events)
            print('features',tf,held,len(events),flush=True)
            for sample in ('IS','OOS'):
                for h in HORIZONS:
                    pool=[e for e in events if e['sample']==sample and str(h) in e['outcomes']];base=[e['outcomes'][str(h)] for e in pool]
                    candidates=b.index[(b.index>=SPLIT if sample=='OOS' else b.index+pd.Timedelta(milliseconds=tf_to_ms(tf)*h)<SPLIT)]
                    groups={'all':pool}
                    for f in FEATURES:
                        for bucket in ('low','mid','high','missing'):groups[f'{f}/{bucket}']=[e for e in pool if e['buckets'][f]==bucket]
                    for f in ('C1','C2','C3'):groups[f]=[e for e in pool if e[f]]
                    for f in ('daily_dow','prior_held_tests','level_source'):
                        for value in sorted({str(e[f]) for e in pool}):groups[f'{f}/{value}']=[e for e in pool if str(e[f])==value]
                    records={}
                    for label,subset in groups.items():
                        if not subset:continue
                        # Independent random entries, same period/TF and empirical stop-distance distribution.
                        random=[]
                        for _ in range(max(1000,len(subset)*5)):
                            e=subset[int(rng.integers(len(subset)))];t=candidates[int(rng.integers(len(candidates)))];price=float(b.loc[t,'open'])*1.0005;stop=price*(1-e['risk_pct'])
                            o=outcome(raw,t,price,stop,stop/(1-.0005),h,tf)
                            if o:random.append(o)
                        records[label]=bootstrap([e['outcomes'][str(h)] for e in subset],base,random,rng)
                    result[f'{tf}/{held}/{sample}/{h}']=records
                    print('stats',tf,held,sample,h,flush=True)
    out=dict(price_start=raw.index[0],price_end=raw.index[-1]+pd.Timedelta(minutes=1),settings=dict(direction='long_only',direction_filter=False,held_counts=[2,3],horizons=list(HORIZONS),cost_round_trip_pct=.30,slippage_rate=.0005,primary_display_horizon=12,normalization='volume / median of strictly preceding 200 entry-TF bars',random_baseline='finite random pool with empirical subset risk distribution, then 1000 matched-count bootstrap draws',same_minute_order='stop first'),split=SPLIT,seed=2020,bootstrap_draws=DRAWS,thresholds=thresholds,results=result,events=all_events,runtime_seconds=time.monotonic()-began)
    annotate_outcomes(out)
    path=resolve('reports/entry_volume');path.mkdir(parents=True,exist_ok=True)
    (path/'results.json').write_text(json.dumps(_clean(out),ensure_ascii=False,separators=(',',':'),allow_nan=False))
    report(out,path);viewer(all_events,frames,path/'trade_viewer')
    print('finished',time.monotonic()-began,flush=True)


def report(out,path):
    lines=['# Task20：同一支撑位的多头入场成交量研究','', '使用仓库BTC现货分钟数据作为研究代理，不计永续资金费。这是独立事件研究，不是资金曲线；包含已有持仓时仍出现的信号。保留原信号生成器的至少两个目标关键位和每根最多一个信号限制，再仅提取多头。仅多头，守住2次为主，3次为稳健性对照；日线Dow不筛选。IS是2023-10-15 00:00 UTC之前，OOS是此后（含分界时刻）；跨分界观察窗剔除。历史OOS已在前任务中被查看，本次规则固定后一次评估，不代表全新未见数据。', '', '入场是收回后下一根开盘，加0.05%既有滑点；止损是跌破段最低价再下移0.05%。R是入场至止损的价格距离。ATR14是14期平均真实波幅，用来衡量当时价格波动大小。MFE是窗口内最大向上空间，MAE是最大向下波动，均不因先止损而截断；未来收盘收益是固定窗口末端价格涨跌。+1R/+2R概率要求先于止损，1分钟同根冲突止损优先。假收回是窗口内再跌破跌破段最低价。6/12/24根表示入场周期K线数量，不同周期实际时间不同。', '', '归一化量=该根成交量÷此前200根成交量中位数，历史不足200根记缺失。历史访问只包含原4h关键位追踪器已确认守住的测试（包括角色互换前的阻力测试，role=-1标明）；映射到入场周期，触碰K线取接触区间中最低价的一根，访问总量覆盖进入至守住确认；访问腿量是进入至该最低价。当前跌破腿从首次收盘跌破至最低价（含收回K线可能产生的新低）。新区间合并不追溯补数，未守住测试不算访问。来源由原追踪器处理每个端点时同步记录，合并后保留1d/4h来源集合。', '', 'H1看归一化跌破量/上次或历史平均触碰量。H2看收回量、放量跌不动和收回速度。C1固定为跌破/历史平均归一化量<1且收回量>跌破量；C2固定为跌破腿归一化总量高三分位且深度低三分位；C3为C1且3根内收回。低/中/高分界只由各周期、各守住档IS计算并冻结。三分位就是把IS数值由小到大约分成三等份，OOS继续使用同一分界。没有增加其他组合。日线Dow是原程序根据高低点结构确认的上涨、下跌或盘整状态，本次仅记录。', '', '均值是平均数，中位数是排序后居中的数。自助抽样是反复从已有样本重抽来估计不确定性；95%区间跨过零，表示尚不能排除随机波动。每项指标JSON均给均值、中位数、相对全事件和随机入场的差值及95%自助抽样区间。随机池同周期同阶段，按该行经验止损百分比分布独立抽取，至少1000条或5倍N，再做1000次等N重抽；这是有限随机池近似，不是每次重新扫描分钟数据。全事件差值采用独立重抽；事件窗口重叠、同一支撑重复出现，区间未按时间或支撑聚类，可能偏窄，不能当独立证据。N<30标记不足。', '', '毛数值以含既有入场滑点价格计算；净收盘收益再扣0.30个百分点来回成本（保守地重复含入场滑点），净R扣0.30%/风险百分比；净MFE减成本、净MAE加成本，属于空间换算，不代表可实现退出。毛命中概率按原1R/2R价格阈值；净命中概率要求再覆盖0.30%成本，止损价保持原样。这仅为研究标签，不改变策略止盈止损。', '', '以下固定12根为主展示，6/24根及全部分桶见results.json。概率差为百分点；收益单位为%。不因OOS挑最优行。', '', '| 周期 | 阶段 | 条件 | N(2次/3次) | 毛/净均收益(2次) | +1R概率 | 对随机收益差95%CI | 对全事件收益差95%CI | 3次净均收益/对随机差95%CI |','|---|---|---|---:|---:|---:|---|---|---|']
    labels={'all':'全部事件','norm_break_vs_last_visit/low':'较上次缩量（低桶）','norm_break_vs_last_visit/high':'较上次放量（高桶）','norm_break_vs_mean_visits/low':'较历史均量缩量（低桶）','reclaim_norm/high':'收回放量（高桶）','speed/low':'快速收回（低桶）','C1':'C1 缩量跌破+放量收回','C2':'C2 放量跌不动','C3':'C3 C1+3根内收回'}
    for tf in TFS:
        if tf!='15m':lines+=['','| 周期 | 阶段 | 条件 | N(2次/3次) | 毛/净均收益(2次) | +1R概率 | 对随机收益差95%CI | 对全事件收益差95%CI | 3次净均收益/对随机差95%CI |','|---|---|---|---:|---:|---:|---|---|---|']
        for sample in ('IS','OOS'):
            rows=out['results'][f'{tf}/2/{sample}/12'];rob=out['results'][f'{tf}/3/{sample}/12']
            for label in ('all','norm_break_vs_last_visit/low','norm_break_vs_last_visit/high','norm_break_vs_mean_visits/low','reclaim_norm/high','speed/low','C1','C2','C3'):
                r=rows.get(label)
                if not r:continue
                m=r['metrics'];rr=rob.get(label,{}).get('metrics',{});rob_text=f"{rr['net_ret_pct']['mean']:.3f}/{[round(v,3) for v in rr['ret_pct']['ci_random']]}{'（不足30例）' if rob[label]['insufficient'] else ''}" if rr else '无样本';fmt=lambda x:'['+', '.join(f'{v:.3f}' for v in x)+']'
                lines.append(f"|{tf}|{sample}|{labels[label]}|{r['N']}/{rob.get(label,{}).get('N',0)}{' 不足' if r['insufficient'] else ''}|{m['ret_pct']['mean']:.3f}/{m['net_ret_pct']['mean']:.3f}|{m['hit1']['mean']:.1%}|{fmt(m['ret_pct']['ci_random'])}|{fmt(m['ret_pct']['ci_all'])}|{rob_text}|")
        o=out['results'][f'{tf}/2/OOS/12'];a=o['all']['metrics']['ret_pct']; useful=[]
        for label in ('norm_break_vs_last_visit/low','norm_break_vs_mean_visits/low','reclaim_norm/high','speed/low','C1','C2','C3'):
            row=o.get(label)
            ins=out['results'][f'{tf}/2/IS/12'].get(label)
            if row and ins and not row['insufficient'] and not ins['insufficient'] and ins['metrics']['ret_pct']['difference_all']>0 and row['metrics']['ret_pct']['ci_all'][0]>0:useful.append(label)
        lines+=['',f"{tf}：12根OOS未来收盘收益{'高于随机且区间排除零' if a['ci_random'][0]>0 else '未证明优于随机'}；H1/H2候选中，IS方向为正且OOS对全事件收益差区间排除零、N≥30的条件：{'、'.join(useful) if useful else '无'}。H1是否成立应同时核对上次与均量比的低/高桶；H2应核对放量、吸收和速度，单个条件不能代表整套假设。当前结果不足以断言哪种假设稳定更有用；不以最高一行改策略。"]
        if tf=='15m':
            gross=o['all']['metrics']['hit1'];net=o['all']['metrics']['net_hit1'];robust=out['results']['15m/3/OOS/12']['all']['metrics']['hit1']
            percent_ci=lambda ci:'['+', '.join(f'{v*100:.1f}' for v in ci)+']'
            lines += [f"15m有一个有限的正面信号：守住2次档，OOS 12根毛+1R命中率{gross['mean']:.1%}，对随机差的95%区间为{percent_ci(gross['ci_random'])}个百分点；6/24根同向。这说明短线向上触价有局部优势。可是覆盖成本后的+1R概率差区间为{percent_ci(net['ci_random'])}，守住3次档毛+1R概率差区间为{percent_ci(robust['ci_random'])}，均包含零，未来收盘净收益也为负。因此不能称为稳定、可交易的精准入场。"]
        def reading(label):
            r=o.get(label)
            if not r:return '无样本'
            m=r['metrics'];ci=m['ret_pct']['ci_all']
            return f"N={r['N']}，净均收益{m['net_ret_pct']['mean']:.3f}%，相对全部事件收益差{m['ret_pct']['difference_all']:.3f}个百分点，95%区间[{ci[0]:.3f},{ci[1]:.3f}]"+('（不足30例）' if r['insufficient'] else '')
        h1=[k for k in useful if k.startswith('norm_break')];h2=[k for k in useful if k in ('reclaim_norm/high','speed/low','C2')]
        lines += [f"H1：较上次缩量：{reading('norm_break_vs_last_visit/low')}；较历史均量缩量：{reading('norm_break_vs_mean_visits/low')}。{'存在局部支持' if h1 else '没有达到预设的样本外确认标准'}。",f"H2：收回放量：{reading('reclaim_norm/high')}；放量跌不动：{reading('C2')}；快收回：{reading('speed/low')}。{'部分条件有局部支持' if h2 else '没有达到预设的样本外确认标准'}。这些属于多个指标的探索性比较，未校正多重检验。",f"比较实用性：{'H1的局部证据较多' if len(h1)>len(h2) else 'H2的局部证据较多' if len(h2)>len(h1) else '两者均无明确胜出'}；仍需结合3次档、6/24根方向和净收益判断，局部支持不等于可交易优势。"]
        lines += ['', '| OOS 12根条件 | 毛/净+1R概率 | 对全事件概率差95%区间（百分点） | 对随机概率差95%区间（百分点） |','|---|---:|---|---|']
        for label in ('all','norm_break_vs_last_visit/low','norm_break_vs_mean_visits/low','reclaim_norm/high','speed/low','C1','C2','C3'):
            row=o.get(label)
            if not row:continue
            m=row['metrics'];f=lambda ci:'['+', '.join(f'{100*v:.1f}' for v in ci)+']'
            lines.append(f"|{labels[label]}|{m['hit1']['mean']:.1%}/{m['net_hit1']['mean']:.1%}|{f(m['hit1']['ci_all'])}|{f(m['hit1']['ci_random'])}|")
        lines += ['', '概率解读：缩量桶在部分周期的先到+1R比例较高，但要同时看对全事件和对随机的区间；命中概率提高也可能只是止损距离较小，不能替代净收益。收回放量和收回速度的效果并不一致。']
        if tf=='4h':lines+=['4h尤其需要谨慎：收回放量高桶的先到+1R概率低于全事件，三个期限的该概率差区间均低于零；这与“放量收回必定更好”的简单说法相反。但对匹配止损距离随机的区间包含零，不能把它直接当作反向交易规则。']
        if tf=='15m':lines += ['15m收回放量桶对随机的毛+1R概率有局部优势，但对全部收回事件的概率差区间仍含零；因此没有证明成交量条件带来额外改善。']
        if tf in ('15m','1h'):lines += [f'{tf}较快收回在12根内先到+1R的比例高于全事件，差值区间局部排除零；但对随机区间仍含零，净平均收盘收益也为负，所以只算局部描述，未确认可交易优势。']
    lines+=['','3次列只检查同一冻结研究流程的样本稳健性，不选择2/3档。3次各项均值和区间、三个期限全部特征分桶、逐事件及历史访问明细均在JSON。随机对照的假收回参考价从止损按同一0.05%缓冲反推。随机对照只匹配阶段和风险分布，未匹配年份/波动，描述的是条件关联而非因果。','',f"复现：`.venv/bin/python scripts/task20_entry_volume.py`；统计运行{out['runtime_seconds']:.1f}秒。"]
    text='\n'.join(lines)+'\n';(path/'summary.md').write_text(text);resolve('logs/task20_result.md').write_text(text)

if __name__=='__main__':main()
