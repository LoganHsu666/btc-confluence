"""Small offline Task18c/20-style viewer, sharing the vendored chart library."""
import json
from pathlib import Path
import pandas as pd
from btc_confluence.backtest import _clean


def build_viewer(frames,contexts,lines,runs,path,start,end):
    from scripts.make_trade_viewer import LIBRARY, timestamp
    trades=[dict(t,run=name) for name,r in runs.items() for t in r['trades']]
    first=start-pd.Timedelta(days=15)
    last=max([end+pd.Timedelta(days=1)]+[t['exit_time']+pd.Timedelta(days=3) for t in trades])
    windows={tf:[[timestamp(r.Index),round(r.open,4),round(r.high,4),round(r.low,4),round(r.close,4)]
                 for r in f.loc[first:last].itertuples()] for tf,f in frames.items()}
    rows=[]
    for c in contexts:
        if first<=c['time']<=last:
            rows.append(dict(time=timestamp(c['time']),zones=c['zones'],vegas=c['vegas'],leg=c['down_leg'],
                             bullish=c['bullish'],secondary_test=c['secondary_test'],one_way=c['one_way']))
    relevant=[l for l in lines if l['start']<=last and (l['end'] is None or l['end']>=first)]
    payload=_clean(dict(windows=windows,contexts=rows,lines=relevant,trades=trades,start=timestamp(start),end=timestamp(end)))
    # Visits are inspection metadata in results.json; avoid repeating them per chart snapshot.
    for c in payload['contexts']:
        for z in c['zones']:z.pop('visits',None)
    data=json.dumps(payload,ensure_ascii=False,separators=(',',':'),allow_nan=False).replace('<','\\u003c')
    template=Path(__file__).with_name('mtf_long_viewer.html').read_text()
    library='/*\n'+(LIBRARY.parent/'lightweight-charts.NOTICE').read_text()+'\n'+(LIBRARY.parent/'lightweight-charts.LICENSE').read_text()+'\n*/\n'+LIBRARY.read_text()
    html=template.replace('/*LIBRARY*/',library).replace('__PAYLOAD__',data)
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(html)
    assert path.stat().st_size<30_000_000
    return path.stat().st_size
