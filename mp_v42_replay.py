"""Automatic historical technical setup replay on completed Zerodha bars.
Separate from observed forward multi-factor V4 signals. No model fitting.
"""
from __future__ import annotations
import hashlib,json,math
import pandas as pd
import numpy as np
from mp_v4_trade_report import levels
from mp_v4_disk_cache import scope
from mp_v4_freshness import IST

VERSION="v43-replay-2"
def wilson(hits,n):
    if not n:return None,None
    p=hits/n;z=1.96;d=1+z*z/n
    mid=(p+z*z/(2*n))/d;half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return round(100*max(0,mid-half),1),round(100*min(1,mid+half),1)
def replay_metrics(records,signals=0,no_entry=0,excluded=0,reason=None,start=None,end=None):
    n=len(records)
    result={"Replay Sample Size":n,"Replay Signals":signals,"Replay No Entry":no_entry,"Replay Excluded":excluded,
            "Replay T1 Hit %":None,"Replay T2 Hit %":None,"Replay SL1 Hit %":None,"Replay SL2 Hit %":None,
            "Replay T1 95% CI Low":None,"Replay T1 95% CI High":None,"Replay T2 95% CI Low":None,"Replay T2 95% CI High":None,
            "Replay Window Start":start,"Replay Window End":end,"Replay Model":"Zerodha OHLC technical replay (not full V4)",
            "Replay Status":reason or ("NO RESOLVED ENTRIES" if n==0 else "LOW SAMPLE / EXPLORATORY" if n<20 else "HISTORICAL TECHNICAL SAMPLE")}
    if not n:return result
    for hit,title in (("t1","T1"),("t2","T2"),("s1","SL1"),("s2","SL2")):
        count=sum(int(r[hit]) for r in records);result["Replay "+title+" Hit %"]=round(100*count/n,1)
        if title in {"T1","T2"}:
            lo,hi=wilson(count,n);result["Replay "+title+" 95% CI Low"]=lo;result["Replay "+title+" 95% CI High"]=hi
    return result

def completed(frame,mode,now):
    if frame is None or frame.empty:return pd.DataFrame()
    f=frame[["Open","High","Low","Close","Volume"]].copy()
    f.index=pd.DatetimeIndex(f.index)
    f.index=f.index.tz_localize(IST) if f.index.tz is None else f.index.tz_convert(IST)
    f=f.sort_index();f=f.loc[~f.index.duplicated(keep="last")]
    f=f.apply(pd.to_numeric,errors="coerce")
    f=f.loc[np.isfinite(f).all(axis=1)&(f[["Open","High","Low","Close"]]>0).all(axis=1)&(f.Volume>=0)&(f.High>=f[["Open","Low","Close"]].max(axis=1))&(f.Low<=f[["Open","High","Close"]].min(axis=1))]
    # Deliberately exclude current date in both modes (post-market completed date enters next day).
    # This makes replay stable across UI refresh and never consumes an incomplete bar.
    f=f.loc[f.index.date<pd.Timestamp(now).date()]
    if mode=="Intraday":
        f=f.loc[(f.index.hour*60+f.index.minute>=555)&(f.index.hour*60+f.index.minute<=915)&(f.index.minute%15==0)]
    return f

def outcome(f,v,target,stop):
    for r in f.itertuples():
        o,h,l=float(r.Open),float(r.High),float(r.Low)
        if o<=stop:return "STOP"
        if o>=target:return "TARGET"
        # A single OHLC candle cannot tell which touched first.
        if l<=stop:return "STOP"
        if h>=target:return "TARGET"
    return "TIME"

def replay(frame,mode,now,action_dates=(),holding_days=10):
    f=completed(frame,mode,now)
    if len(f)<65:return replay_metrics([],reason="INSUFFICIENT COMPLETED HISTORY")
    start=f.index[0].date().isoformat();end=f.index[-1].date().isoformat()
    intr=mode=="Intraday";c=f.Close
    tr=pd.concat([f.High-f.Low,(f.High-c.shift()).abs(),(f.Low-c.shift()).abs()],axis=1).max(axis=1)
    atr=tr.ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    e20=c.ewm(span=20,min_periods=20,adjust=False).mean()
    e50=c.ewm(span=50,min_periods=50,adjust=False).mean()
    ch=c.diff();gain=ch.clip(lower=0).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    loss=(-ch.clip(upper=0)).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    rsi=100-100/(1+gain/loss.replace(0,np.nan))
    # Frozen, reproducible technical candidate: bullish trend + RSI range, positive close,
    # breakout or pullback recovery. All inputs through this completed signal candle.
    high20=f.High.shift().rolling(20).max()
    low10=f.Low.shift().rolling(10).min()
    signal=(c>e20)&(e20>e50)&rsi.between(45,75)&(c>c.shift())&((c>=high20)|(f.Low<=e20*1.01))
    records=[];seen=set();signals=no_entry=excluded=0;next_index=0
    actions={pd.Timestamp(x).date() for x in action_dates}
    for i in np.flatnonzero(signal.fillna(False).to_numpy()):
        if i<50 or i<next_index or f.index[i].date() in seen:continue
        signals+=1;seen.add(f.index[i].date())
        v=levels(c.iloc[i],atr.iloc[i],low10.iloc[i],mode,high20.iloc[i])
        if not v or (v["Entry"]-v["Stop Loss 2"])>4*atr.iloc[i]:excluded+=1;continue
        if i+1>=len(f):excluded+=1;continue
        if intr:
            day=f.index[i].date()
            j=i+1
            while j<len(f) and f.index[j].date()==day:j+=1
            future=f.iloc[i+1:j]
            if future.empty:no_entry+=1;continue
            # Require consecutive 15m bars through the regular close. Skip partial/special sessions.
            expected=pd.date_range(f.index[i]+pd.Timedelta(minutes=15),f.index[i].normalize()+pd.Timedelta(hours=15,minutes=15),freq="15min")
            if not future.index.equals(expected):excluded+=1;continue
        else:
            future=f.iloc[i+1:i+1+holding_days]
            if len(future)<holding_days:excluded+=1;continue
            if max((b-a).days for a,b in zip(f.index[i:i+holding_days],f.index[i+1:i+holding_days+1]))>7:excluded+=1;continue
        # Known corporate actions and large discontinuities make price replay unreliable.
        if any(f.index[max(0,i-50)].date()<=d<=future.index[-1].date() for d in actions):excluded+=1;continue
        segment=f.iloc[max(0,i-50):i+len(future)+1]
        if (segment.Open/segment.Close.shift()-1).abs().gt(.35).any():excluded+=1;continue
        opening=float(future.Open.iloc[0])
        if not v["Stop Loss 1"]<opening<v["Target 1"] or abs(opening-v["Entry"])>.25*atr.iloc[i]+.01:no_entry+=1;continue
        a=outcome(future,v,v["Target 1"],v["Stop Loss 2"])
        b=outcome(future,v,v["Target 2"],v["Stop Loss 2"])
        a1=outcome(future,v,v["Target 1"],v["Stop Loss 1"])
        records.append({"t1":a=="TARGET","t2":b=="TARGET","s1":a1=="STOP","s2":b=="STOP"})
        # Non-overlapping fixed horizon observations; prevents counting the same move many times.
        next_index=i+len(future)+1
    return replay_metrics(records,signals,no_entry,excluded,start=start,end=end)

def load_or_replay(cache,key,item,mode,frame,now,auto=None):
    f=completed(frame,mode,now)
    if f.empty:return replay_metrics([],reason="INSUFFICIENT COMPLETED HISTORY")
    # Corporate actions are used only to reject suspect historical observations, not as predictors.
    from mp_v41_filings import rows_for
    imported,_=rows_for("corporate_events",item,now)
    records=imported+(auto.matching("corporate_events",item,now) if auto else [])
    actions=sorted({r["event_date"] for r in records if r.get("event_date") and (not r.get("event_date_basis") or r["event_date_basis"]=="EX-DATE") and r.get("category") in {"SPLIT","BONUS","RIGHTS","DEMERGER","DIVIDEND"}})
    identity=scope(key)+":"+item["Exchange"]+":"+item["Symbol"]+":"+mode
    digest=hashlib.sha256(pd.util.hash_pandas_object(f,index=True).values.tobytes()+json.dumps(actions).encode()).hexdigest()
    found=cache.get("replay_v42",identity)
    if found:
        try:
            old=json.loads(found[0])
            if old.get("key")==[VERSION,digest]:return old["result"]
        except (ValueError,KeyError,TypeError):pass
    result=replay(f,mode,now,actions)
    if mode=="Swing":
        for days in (5,10,20):
            r=result.copy() if days==10 else replay(f,mode,now,actions,holding_days=days)
            for metric in ("Sample Size","T1 Hit %","T2 Hit %","SL1 Hit %","SL2 Hit %","Status"):
                result[f"Swing {days}D {metric}"]=None if "Hit %" in metric and r.get("Replay Sample Size",0)<20 else r.get("Replay "+metric)
    cache.put("replay_v42",identity,json.dumps({"key":[VERSION,digest],"result":result}))
    return result
