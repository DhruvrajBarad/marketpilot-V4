"""Zerodha-only, separate technical research experiment. No live profile mutation."""
from __future__ import annotations
import hashlib,json,itertools
from datetime import timedelta
from threading import Thread,RLock
import numpy as np
import pandas as pd
from mp_v4_disk_cache import scope
from mp_v44_calibration import MIN_ROWS,MIN_DAYS,MIN_SPAN,MIN_SELECTED,MIN_SELECTED_DAYS
from mp_v4_auto_analysis import clean_history

VERSION="v45-technical-1"
BASE=(40,35,25)
FEATURES=("Trend","Momentum","Volume")
LOCK=RLock()

def observations(raw,mode,cutoff,calendar,actions=()):
    """One predeclared observation/listing/session. Features through completed bar,
    entry at a later open; outcome uses ten sessions or same-day close.
    Exact expected session bars required. Never infer missing prices."""
    f=clean_history(raw)
    if f.empty:return []
    f=f.loc[f.index.date<=pd.Timestamp(cutoff).date()]
    if len(f)<80:return []
    intr=mode=="Intraday"
    # Exclude non-regular intraday sessions and incomplete grids.
    if intr:
        good=[]
        for d,g in f.groupby(f.index.date):
            s=calendar.session(d)
            if s and (s.end-s.start)==timedelta(minutes=375):
                ix=pd.date_range(s.start,s.end-timedelta(minutes=15),freq="15min")
                if ix.equals(g.index):good.append(g)
        if not good:return []
        f=pd.concat(good)
    if len(f)<80:return []
    c=f.Close; e20=c.ewm(span=20,adjust=False).mean();e50=c.ewm(span=50,adjust=False).mean()
    delta=c.diff();gain=delta.clip(lower=0).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    loss=(-delta.clip(upper=0)).ewm(alpha=1/14,min_periods=14,adjust=False).mean()
    rsi=(100-100/(1+gain/loss.replace(0,np.nan))).mask((loss==0)&(gain>0),100).mask((loss==0)&(gain==0),50)
    macd=c.ewm(span=12,adjust=False).mean()-c.ewm(span=26,adjust=False).mean()
    mh=macd-macd.ewm(span=9,adjust=False).mean()
    hi=f.High.shift().rolling(20).max()
    tr=pd.concat([f.High-f.Low,(f.High-c.shift()).abs(),(f.Low-c.shift()).abs()],axis=1).max(axis=1)
    atr=100*tr.ewm(alpha=1/14,min_periods=14,adjust=False).mean()/c
    if intr:volume=f.Volume.groupby(f.index.strftime("%H:%M")).transform(lambda x:x.shift().rolling(20).mean())
    else:volume=f.Volume.shift().rolling(20).mean()
    rvol=f.Volume/volume.replace(0,np.nan)
    trend=np.where((c>e20)&(e20>e50),100,np.where(c>e20,50,0))
    momentum=(40*rsi.between(52,72).astype(int)+30*((mh>0)&(mh>mh.shift())).astype(int)+30*(c>hi).astype(int))
    vol=np.where(rvol>=1.4,100,np.where(rvol>=1.1,50,0))
    daylist=f.index.date
    bad=(f.Open/c.shift()-1).abs().gt(.35)
    bad_prefix=np.r_[0,np.cumsum(bad.astype(int))]
    known=sorted({pd.Timestamp(d).date() for d in actions})
    out=[]
    for i in range(60,len(f)):
        d=daylist[i];s=calendar.session(d)
        if not s or not np.isfinite([rsi.iloc[i],rvol.iloc[i],atr.iloc[i]]).all() or atr.iloc[i]<=0:continue
        if intr:
            # 09:45 bar completes at 10:00, enter at 10:15 after one full bar delay.
            if f.index[i]!=pd.Timestamp(s.start)+pd.Timedelta(minutes=30):continue
            j=i+2;k=i+22
            if k>=len(f) or f.index[j]!=pd.Timestamp(s.start)+pd.Timedelta(minutes=60) or f.index[k]!=pd.Timestamp(s.end)-pd.Timedelta(minutes=15):continue
        else:
            j=i+1;k=i+10
            if k>=len(f):break
            expected=[];a=d
            for _ in range(40):
                a+=timedelta(days=1)
                if calendar.session(a):expected.append(a)
                if len(expected)==10:break
            if list(daylist[j:k+1])!=expected:continue
            # Reject missing sessions during feature warm-up too.
            start=daylist[i-60];a=start
            if (d-start).days>120:continue
            expected_past=[]
            while a<=d:
                if calendar.session(a):expected_past.append(a)
                a+=timedelta(days=1)
            if list(daylist[i-60:i+1])!=expected_past:continue
        if bad_prefix[k+1]-bad_prefix[i-60] or any(daylist[i-60]<=a<=daylist[k] for a in known):continue
        opening=float(f.Open.iloc[j]);ret=100*(float(c.iloc[k])/opening-1)
        gap=100*abs(opening/float(c.iloc[i])-1)
        if not np.isfinite([ret,gap]).all():continue
        out.append([d.isoformat(),daylist[k].isoformat(),int(trend[i]),int(momentum.iloc[i]),int(vol[i]),round(float(atr.iloc[i]),4),round(gap,4),round(ret,5)])
    return out

def evaluate(rows,mode):
    """Chronological training + validation selection; one untouched holdout.
    Daily cross-sectional mean with no-entry days treated as zero; not portfolio P&L."""
    days=sorted({r[0] for r in rows})
    result={"version":VERSION,"source":"ZERODHA COMPLETED OHLCV / CURRENT CONSTITUENT SAMPLE",
            "mode":mode,"observations":len(rows),"dates":len(days),"status":"INSUFFICIENT OBSERVATIONS","activation":"SHADOW ONLY — NOT A V4 COMMON SCORE PROFILE","candidate":None}
    if len(rows)<MIN_ROWS or len(days)<MIN_DAYS or (pd.Timestamp(days[-1])-pd.Timestamp(days[0])).days<MIN_SPAN:return result
    a,b=days[len(days)//2],days[3*len(days)//4]
    # Future labels may not cross the next partition, even for training.
    partitions=([r for r in rows if r[0]<a and r[1]<a],[r for r in rows if a<=r[0]<b and r[1]<b],[r for r in rows if r[0]>=b])
    result.update({"train":len(partitions[0]),"validation":len(partitions[1]),"holdout":len(partitions[2]),"holdout_start":b,"holdout_end":days[-1]})
    if any(len(p)<MIN_SELECTED or len({r[0] for r in p})<MIN_SELECTED_DAYS for p in partitions):return result
    def matrix(rows):
        d,idx=np.unique([r[0] for r in rows],return_inverse=True)
        return np.asarray([r[2:] for r in rows],float),idx,len(d)
    mats=list(map(matrix,partitions))
    cap=6. if mode=="Swing" else 2.
    base=(BASE,65,cap,2.)
    def metric(mat,p):
        x,ix,n=mat;w,t,risk,gap=p
        sel=(x[:,:3]@np.array(w)/100>=t)&(x[:,3]<=risk)&(x[:,4]<=gap)
        counts=np.bincount(ix[sel],minlength=n);sums=np.bincount(ix[sel],weights=x[sel,5],minlength=n)
        v=np.divide(sums,counts,out=np.zeros(n),where=counts>0)
        return float(v.mean()),int(sel.sum()),int((counts>0).sum()),v
    baseline=[metric(m,base) for m in mats]
    def enough(m):return m[1]>=MIN_SELECTED and m[2]>=MIN_SELECTED_DAYS
    if not all(map(enough,baseline)):
        result["status"]="INSUFFICIENT BASELINE ENTRIES";return result
    weights=[BASE]
    for i,j in itertools.permutations(range(3),2):
        w=list(BASE);w[i]-=10;w[j]+=10;weights.append(tuple(w))
    best=None
    for p in itertools.product(weights,(60,65,70,75),(cap,cap*.75),(2.,1.5)):
        if p==base:continue
        tr,va=metric(mats[0],p),metric(mats[1],p)
        if not enough(tr) or not enough(va) or tr[0]<=baseline[0][0] or va[0]<=baseline[1][0]:continue
        rank=(va[0]-baseline[1][0],tr[0]-baseline[0][0])
        if best is None or rank>best[0]:best=(rank,p)
    if best is None:
        result["status"]="BASELINE RETAINED / NO VALIDATION IMPROVEMENT";return result
    p=best[1];test=metric(mats[2],p);prior=baseline[2];diff=test[3]-prior[3]
    block=10 if mode=="Swing" else 5
    blocks=np.asarray([diff[i:i+block].mean() for i in range(0,len(diff)-block+1,block)])
    low=float(np.quantile(np.random.default_rng(45).choice(blocks,(1000,len(blocks)),replace=True).mean(axis=1),.05)) if len(blocks)>=3 else None
    result.update({"baseline_holdout_mean_pct":round(prior[0],4),"candidate_holdout_mean_pct":round(test[0],4),"holdout_entries":test[1],"improvement_pct":round(test[0]-prior[0],4),"block_lower_90_pct":None if low is None else round(low,4)})
    if enough(test) and test[0]>0 and test[0]-prior[0]>=.10 and low is not None and low>0:
        result.update({"status":"TECHNICAL HOLDOUT PASSED / SHADOW","candidate":{"weights":dict(zip(FEATURES,p[0])),"minimum_score":p[1],"max_atr_pct":p[2],"max_entry_gap_pct":p[3]}})
    else:result["status"]="BASELINE RETAINED / HOLDOUT FAILED"
    return result

def _get(cache,kind,key):
    val=cache.get_strict(kind,key)
    return json.loads(val[0]) if val else None

def _put(cache,kind,key,value):
    if not cache.put(kind,key,json.dumps(value,allow_nan=False,separators=(",",":"))):raise RuntimeError("Research persistence failed")

def job_key(api_key,mode):return scope(api_key)+":"+mode
def job_status(cache,api_key,mode):return _get(cache,"hist_job_v45",job_key(api_key,mode))

def universe_sample(items,limit):
    # Stable, exchange-balanced order, exclude known shared company ISINs.
    groups={ex:sorted(((t,it) for t,it in items.items() if it["Exchange"]==ex),key=lambda x:hashlib.sha256((ex+":"+x[1]["Symbol"]).encode()).digest()) for ex in ("NSE","BSE")}
    result=[];seen=set()
    for pair in itertools.zip_longest(groups["NSE"],groups["BSE"]):
        for entry in pair:
            if not entry:continue
            t,it=entry;ident=it["Exchange"]+":"+it["Symbol"]
            isin=str(it.get("ISIN") or "").strip().upper()
            company=isin if isin and isin!="NAN" else ident
            if company in seen:continue
            result.append([int(t),ident,company]);seen.add(company)
            if len(result)>=limit:return result
    return result

def start_job(run,limit=60):
    """One fixed experiment per mode; resumable per-listing checkpoints.
    Never starts during cash-market session, never competes with live WS."""
    with LOCK:
        if run.stop_event.is_set() or not getattr(run,"is_post",False) or run.open(run.now()):raise ValueError("Available only after market close")
        if getattr(run,"historical_thread",None) and run.historical_thread.is_alive():return False
        key=job_key(run.api_key,run.mode)
        state=job_status(run.cache,run.api_key,run.mode)
        if state and state.get("result"):return False
        if not state:
            session=run.open.completed(run.now())
            if session is None:raise ValueError("Completed session unavailable")
            cutoff=min(session.day,run.now().date()-timedelta(days=1)).isoformat()
            state={"version":VERSION,"mode":run.mode,"cutoff":cutoff,
                   "days":1095 if run.mode=="Swing" else 365,"sample":universe_sample(run.items,limit),
                   "status":"READY","processed":0,"failures":0}
            if not state["sample"]:raise ValueError("No mapped stocks")
            _put(run.cache,"hist_job_v45",key,state)
        if state["version"]!=VERSION:raise ValueError("Historical experiment version mismatch")
        thread=Thread(target=_worker,args=(run,key,state),daemon=True,name="MarketPilot-HistoricalCalibration")
        run.historical_thread=thread;thread.start()
        return True

def _worker(run,key,state):
    cache=run.cache;cut=pd.Timestamp(state["cutoff"]).date();mode=state["mode"]
    try:
        for token,identity,company in state["sample"]:
            if run.stop_event.is_set() or run.open(run.now()):return
            sample_key=key+":"+identity
            if _get(cache,"hist_sample_v45",sample_key) is not None:continue
            item=run.items.get(token,{})
            if item.get("Exchange","")+":"+item.get("Symbol","")!=identity:continue
            actual_isin=str(item.get("ISIN") or "").strip().upper()
            if company!=identity and company!=actual_isin:continue
            try:
                days=state["days"]+max(0,(run.now().date()-cut).days)
                raw=run._fetch(token,days,"day" if mode=="Swing" else "15minute")
                if run.stop_event.is_set() or run.open(run.now()):return
                if raw.empty:continue
                from mp_v41_filings import rows_for
                records,_=rows_for("corporate_events",item,run.now())
                if run.exchange_sources:records+=run.exchange_sources.matching("corporate_events",item,run.now())
                actions=[r["event_date"] for r in records if r.get("event_date") and r.get("category") in {"SPLIT","BONUS","RIGHTS","DEMERGER","DIVIDEND"}]
                raw=raw.loc[raw.index.date>=cut-timedelta(days=state["days"])]
                rows=observations(raw,mode,cut,run.open,actions)
                # Longer real history may resolve older genuine forward observations
                # that had fallen outside the rolling cache. Never synthesize features.
                recovered=0
                if getattr(run,"calibration",None):
                    recovered=run.calibration.recover(mode,identity,raw,run.now(),run.open,actions)
                _put(cache,"hist_sample_v45",sample_key,{"rows":rows,"recovered":recovered,"bars":len(raw),"first":str(raw.index[0]) if not raw.empty else None,"last":str(raw.index[-1]) if not raw.empty else None})
            except Exception:continue
            # Incremental durable records make resume idempotent.
            state["processed"]+=1;state["status"]="RUNNING"
            _put(cache,"hist_job_v45",key,state)
            if run.stop_event.wait(.5):return
        allrows=[];done=0;covered=0;recovered=0;first=[];last=[]
        for _,identity,_ in state["sample"]:
            rec=_get(cache,"hist_sample_v45",key+":"+identity)
            if rec is not None:
                done+=1;allrows.extend(rec["rows"]);covered+=bool(rec["rows"])
                recovered+=rec.get("recovered",0)
                if rec.get("first"):first.append(rec["first"])
                if rec.get("last"):last.append(rec["last"])
        state.update({"processed":done,"failures":len(state["sample"])-done,"covered":covered,"repaired_genuine_forward_observations":recovered})
        if done!=len(state["sample"]):
            state["status"]="PAUSED / RETRY MISSING SYMBOLS"
        else:
            state["result"]=evaluate(allrows,mode)
            state["result"].update({"earliest_returned_candle":min(first) if first else None,"latest_returned_candle":max(last) if last else None,"sampled_listings":done,"listings_with_valid_observations":covered})
            state["status"]="FINISHED / SHADOW ONLY"
        _put(cache,"hist_job_v45",key,state)
    except Exception:
        # Never claim completion if persistence failed; previous checkpoint remains.
        return
