"""Point-in-time, forward-resolved calibration. No backfilled today's fundamentals/news.
All observations are captured from fully covered, actually observed live setups.
No orders, no fee/tax assumptions. Default shadow mode; opt-in guarded activation.
"""
from __future__ import annotations
import json,os,sqlite3,math,itertools
from datetime import timedelta
import numpy as np
import pandas as pd
from mp_v4_disk_cache import scope
from mp_v41_research import WEIGHTS, liquidity, number
from mp_v4_freshness import evaluate_tick

FACTORS=("Technical","Fundamental","Sector","News")
MIN_DAYS=120
MIN_SPAN=180
MIN_ROWS=600
MIN_SELECTED=100
MIN_SELECTED_DAYS=15
VERSION="v44-cal-1"

def default_profile(mode):
    return {"id":"BASELINE","weights":dict(WEIGHTS[mode]),"strong":80,"gap":2.0,"spread":50.0}

def profile_valid(mode,p):
    try:
        w=p["weights"]; base=WEIGHTS[mode]
        return (set(w)==set(base) and sum(w.values())==100 and
                all(isinstance(w[k],(int,float)) and math.isfinite(w[k]) and w[k]>=5 and abs(w[k]-base[k])<=10 for k in base)
                and p["strong"] in (80,82,85) and p["gap"] in (1.5,2.0) and p["spread"] in (40.,50.))
    except (KeyError,TypeError,ValueError):return False

def candidates(mode):
    b=default_profile(mode)
    weights=[b["weights"]]
    for src,dst in itertools.permutations(FACTORS,2):
        w=dict(b["weights"]);w[src]-=5;w[dst]+=5
        if min(w.values())>=5:weights.append(w)
    for i,(w,t,g,s) in enumerate(itertools.product(weights,(80,82,85),(2.,1.5),(50.,40.))):
        yield {"id":f"{VERSION}-{mode}-{i}","weights":w,"strong":t,"gap":g,"spread":s}

def next_result(sample,bars,now,calendar,mode):
    """Independent fixed-horizon return, next observed-bar open, no target fitting.
    Require exact future trading sessions/slots. No fabricated zero return for gaps."""
    if bars is None or bars.empty:return None
    obs=pd.Timestamp(sample["observed"]);now=pd.Timestamp(now)
    f=bars.sort_index()
    if not isinstance(f.index,pd.DatetimeIndex) or f.index.tz is None:return None
    if mode=="Intraday":
        session=calendar.session(obs.date()) if hasattr(calendar,"session") else None
        if not session or now<pd.Timestamp(session.end)+pd.Timedelta(minutes=2):return None
        start=pd.Timestamp(session.start)
        offset=(obs-start)//pd.Timedelta(minutes=15)+1
        first=start+offset*pd.Timedelta(minutes=15)
        last=pd.Timestamp(session.end)-pd.Timedelta(minutes=15)
        if first>last:return {"status":"EXCLUDED / NO NEXT FULL BAR"}
        idx=pd.date_range(first,last,freq="15min")
        if len(f) and f.index[0]>idx[0]:return None  # old observation requires longer price history
        if not idx.isin(f.index).all():return {"status":"EXCLUDED / SESSION GAP"}
        future=f.loc[idx]
        end=pd.Timestamp(session.end)
    else:
        days=[];d=obs.date()+timedelta(days=1)
        for _ in range(45):
            if calendar.session(d):days.append(d)
            if len(days)==10:break
            d+=timedelta(days=1)
        if len(days)!=10:return None
        end=pd.Timestamp(calendar.session(days[-1]).end)
        if now<end+pd.Timedelta(minutes=2):return None
        if f.index[0].date()>days[0]:return None  # do not destroy unresolved observations on rolling-cache truncation
        future=f.loc[np.isin(f.index.date,days)]
        if list(future.index.date)!=days:return {"status":"EXCLUDED / SESSION GAP"}
    o=number(future.Open.iloc[0]);c=number(future.Close.iloc[-1])
    if not o or not c or min(o,c)<=0:return {"status":"EXCLUDED / INVALID PRICE"}
    gap=(future.Open/future.Close.shift()-1).abs()
    previous=number(sample.get("reference"))
    if gap.gt(.35).any() or previous and abs(o/previous-1)>.35:return {"status":"EXCLUDED / ACTION OR PRICE GAP"}
    return {"status":"RESOLVED","end":end.isoformat(),"return_pct":round((c/o-1)*100,5)}

def _matrix(rows):
    days,idx=np.unique(np.array([r["day"] for r in rows]),return_inverse=True)
    return (np.array([r["features"] for r in rows],float),np.array([r["coverage"] for r in rows],float),
            np.array([r.get("confidence_extra",0.) for r in rows]),np.abs(np.array([r["gap"] for r in rows])),
            np.array([r["spread"] for r in rows]),np.array([r["return_pct"] for r in rows]),days,idx)

def _daily_returns(matrix,p):
    score,coverage,extra,gap,spread,returns,days,idx=matrix
    w=np.array([p["weights"][k] for k in FACTORS])
    eff=coverage*w
    total=eff.sum(axis=1)
    score=np.round((score*eff).sum(axis=1)/np.maximum(total,1e-9)*10,1)
    confidence=.55*total+.20*(coverage[:,1]*100)+extra
    selected=(total>=70)&(confidence>=70)&(score>=p["strong"])&(gap<p["gap"])&(spread<=p["spread"])
    counts=np.bincount(idx[selected],minlength=len(days))
    sums=np.bincount(idx[selected],weights=returns[selected],minlength=len(days))
    ret=np.divide(sums,counts,out=np.zeros_like(sums,dtype=float),where=counts>0)
    return pd.Series(ret,index=days),int(selected.sum()),int((counts>0).sum())

def evaluate(rows,mode,prior_end=None):
    """Three chronological partitions; purge all labels reaching next partition.
    One validation-selected candidate is tested once on unseen holdout dates."""
    rows=sorted(rows,key=lambda r:(r["day"],r["observed"]))
    # Deduplicate cross-listings across separate capture intervals, not merely batch.
    seen=set();unique=[]
    for r in rows:
        k=(r["day"],r.get("company") or r.get("identity",r["observed"]))
        if k not in seen:seen.add(k);unique.append(r)
    rows=unique
    dates=sorted({r["day"] for r in rows})
    status={"mode":mode,"version":VERSION,"samples":len(rows),"days":len(dates),"status":"COLLECTING OBSERVATIONS","candidate":None}
    if len(rows)<MIN_ROWS or len(dates)<MIN_DAYS or (pd.Timestamp(dates[-1])-pd.Timestamp(dates[0])).days<MIN_SPAN:return status
    a,b=int(len(dates)*.5),int(len(dates)*.75)
    if prior_end and dates[b]<=prior_end:
        status["status"]="AWAITING NEW UNSEEN HOLDOUT";return status
    train=[r for r in rows if r["day"]<dates[a] and pd.Timestamp(r["end"]).date()<pd.Timestamp(dates[a]).date()]
    valid=[r for r in rows if dates[a]<=r["day"]<dates[b] and pd.Timestamp(r["end"]).date()<pd.Timestamp(dates[b]).date()]
    test=[r for r in rows if r["day"]>=dates[b]]
    status.update({"train_rows":len(train),"validation_rows":len(valid),"test_rows":len(test),"holdout_start":dates[b],"holdout_end":dates[-1]})
    if any(len(x)<MIN_SELECTED or len({r["day"] for r in x})<MIN_SELECTED_DAYS for x in (train,valid,test)):
        status["status"]="INSUFFICIENT PURGED SAMPLE";return status
    base=default_profile(mode)
    train,valid,test=map(_matrix,(train,valid,test))
    def metric(x,p):
        s,n,d=_daily_returns(x,p);return float(s.mean()),n,d,s
    baseline=[metric(x,base) for x in (train,valid,test)]
    if any(n<MIN_SELECTED or d<MIN_SELECTED_DAYS for _,n,d,_ in baseline):
        status["status"]="INSUFFICIENT BASELINE ENTRIES";return status
    best=None
    for p in candidates(mode):
        if all(p[k]==base[k] for k in ("weights","strong","gap","spread")):continue
        tr,va=metric(train,p),metric(valid,p)
        if min(tr[1],va[1])<MIN_SELECTED or min(tr[2],va[2])<MIN_SELECTED_DAYS:continue
        if tr[0]<=baseline[0][0] or va[0]<=baseline[1][0]:continue
        key=(va[0]-baseline[1][0],tr[0]-baseline[0][0])
        if best is None or key>best[0]:best=(key,p)
    if best is None:status["status"]="BASELINE RETAINED / NO ROBUST CANDIDATE";return status
    p=best[1];r,n,d,series=metric(test,p)
    base_mean,_,_,base_series=baseline[2]
    # Paired blocks account for clustered cross-sectional observations and
    # overlapping swing labels. Small sample or uncertain improvement fails closed.
    diff=(series-base_series).to_numpy()
    block=10 if mode=="Swing" else 5
    blocks=np.array([np.mean(diff[i:i+block]) for i in range(0,len(diff)-block+1,block)])
    low=float(np.quantile(np.random.default_rng(44).choice(blocks,(1000,len(blocks)),replace=True).mean(axis=1),.05)) if len(blocks)>=3 else None
    status.update({"holdout_baseline_mean_pct":round(base_mean,4),"holdout_candidate_mean_pct":round(r,4),
                   "holdout_candidate_count":n,"improvement_pct":round(r-base_mean,4),"block_lower_90_pct":None if low is None else round(low,4)})
    if n>=MIN_SELECTED and d>=MIN_SELECTED_DAYS and r>0 and r-base_mean>=.10 and low is not None and low>0:
        status.update({"status":"HOLDOUT PASSED / SHADOW","candidate":p})
    else:status["status"]="BASELINE RETAINED / HOLDOUT FAILED"
    return status

class Calibration:
    def __init__(self,cache,key):
        self.cache=cache;self.scope=scope(key+"|v44-point-in-time");self.last_capture=None;self.last_cal=None
    def _db(self):return self.cache._db()
    def record(self,mode,records):
        if not records:return
        with self._db() as db:
            db.executemany("INSERT INTO v44_calibration VALUES(?,?,?,?,?,NULL) ON CONFLICT DO NOTHING",[(self.scope,mode,r["identity"],r["day"],json.dumps(r,allow_nan=False)) for r in records])
        db.close()
    def resolve(self,mode,identity,bars,now,calendar,action):
        if not hasattr(calendar,"session"):return
        with self._db() as db:
            rows=db.execute("SELECT day,observation FROM v44_calibration WHERE scope=? AND mode=? AND identity=? AND outcome IS NULL",(self.scope,mode,identity)).fetchall()
            for day,obs in rows:
                if day>=now.date().isoformat() and mode=="Swing":continue
                result={"status":"EXCLUDED / CORPORATE ACTION"} if "REVIEW" in str(action) else next_result(json.loads(obs),bars,now,calendar,mode)
                if result:db.execute("UPDATE v44_calibration SET outcome=? WHERE scope=? AND mode=? AND identity=? AND day=?",(json.dumps(result),self.scope,mode,identity,day))
        db.close()
    def recover(self,mode,identity,bars,now,calendar,actions=()):
        """Repair unresolved genuine observations from a longer OHLCV window.
        Never backfill feature values, never change a resolved result."""
        if bars is None or bars.empty:return 0
        action_days={pd.Timestamp(x).date() for x in actions}
        count=0
        with self._db() as db:
            rows=db.execute("SELECT day,observation,outcome FROM v44_calibration WHERE scope=? AND mode=? AND identity=? AND day>=?",(self.scope,mode,identity,str(bars.index[0].date()))).fetchall()
            for day,obs,old in rows:
                if old and json.loads(old).get("status")!="EXCLUDED / SESSION GAP":continue
                result=next_result(json.loads(obs),bars,now,calendar,mode)
                if not result or result.get("status")!="RESOLVED":continue
                if any(pd.Timestamp(day).date()<=d<=pd.Timestamp(result["end"]).date() for d in action_days):continue
                db.execute("UPDATE v44_calibration SET outcome=? WHERE scope=? AND mode=? AND identity=? AND day=? AND (outcome IS NULL OR outcome=?)",(json.dumps(result),self.scope,mode,identity,day,old))
                count+=1
        return count
    def status(self,mode):
        try:
            value=self.cache.get("calibration_v44",self.scope+":"+mode)
            return json.loads(value[0]) if value else {"status":"COLLECTING OBSERVATIONS","samples":0,"days":0}
        except Exception:return {"status":"CALIBRATION UNAVAILABLE","samples":0,"days":0}
    def profile(self,mode):
        state=self.status(mode);p=state.get("candidate")
        if os.getenv("MP_CALIBRATION_AUTO_APPLY","0")=="1" and state.get("status")=="HOLDOUT PASSED / SHADOW" and profile_valid(mode,p or {}):
            return p
        return default_profile(mode)
    def update(self,mode,now):
        prior=self.status(mode)
        if prior.get("checked_day")==now.date().isoformat():return prior
        with self._db() as db:
            raw=db.execute("SELECT observation,outcome FROM v44_calibration WHERE scope=? AND mode=? AND outcome IS NOT NULL AND day>=?",(self.scope,mode,(now.date()-timedelta(days=730)).isoformat())).fetchall()
        db.close()
        res=[]
        for o,v in raw:
            outcome=json.loads(v)
            if outcome.get("status")=="RESOLVED":res.append({**json.loads(o),**outcome})
        state=evaluate(res,mode,prior.get("holdout_end"))
        if state["status"]=="AWAITING NEW UNSEEN HOLDOUT":
            # Retain prior decision for the same test; do not re-fit on its reused dates.
            state={**prior,"samples":len(res),"days":len({r["day"] for r in res}),"next_test":"AWAITING NEW UNSEEN HOLDOUT"}
        state["checked_day"]=now.date().isoformat()
        self.cache.put("calibration_v44",self.scope+":"+mode,json.dumps(state))
        return state

def capture_run(run,now):
    """Collect at most first eligible live observation per listing/day. Include all
    qualifying setups independent of current score/recommendation."""
    if getattr(run,"is_post",False) or not hasattr(run.open,"session"):return
    from mp_v43_stable import today_session,expected_bar,event_block
    from mp_v4_auto_analysis import research_at
    from mp_v4_session import session_for
    status,_,ticks,subs=run.manager.snapshot()
    if status!="CONNECTED" or not run.open(now):return
    with run.lock:
        plans=dict(run.plans); entries={t:dict(v) for t,v in run.research.items()}; five=dict(run.entry5); alerts={t:e for t,e in getattr(run,"urgent_alerts",{}).items() if pd.Timestamp(e["until"])>pd.Timestamp(now)};latches=dict(run.latches)
    session=today_session(run.open,now);previous=session_for(run.open,now)
    expected=expected_bar(session,now,15); expected5=expected_bar(session,now,5)
    rec=[];seen=set()
    for t in subs:
        plan=plans.get(t);tick=ticks.get(t,{})
        if not plan or t in alerts or t in latches or not evaluate_tick(tick,now)["trade_fresh"]:continue
        _,tech,row=plan
        vals,states=research_at(entries.get(t,{}),now)
        if not all(v=="READY" for v in states.values()):continue
        if not previous or (pd.Timestamp(tech["Candle time"]).date()!=previous.day if run.mode=="Swing" else pd.Timestamp(tech["Candle time"])!=expected):continue
        if run.mode=="Intraday" and five.get(t)!=("BULLISH",expected5):continue
        if tech.get("Signal")!="BUY SETUP" or tech.get("Timeframe Confirmation")!="ALIGNED" or tech.get("Market Regime") in {"BEARISH","HIGH VOLATILITY"} or tech.get("Level Status") in {"RESISTANCE BEFORE T1","LEVELS UNAVAILABLE","WIDE RISK DISTANCE"} or "REVIEW" in str(tech.get("Corporate Action Status")):continue
        if event_block(vals["news"].get("Event Risk")) or vals["news"].get("Event Risk") in (None,"UNAVAILABLE"):continue
        fs=number(row.get("Fundamental /10"));fc=number(row.get("Fundamental Coverage %"));nc=number(row.get("News Confidence %"));ss=number(row.get("Sector /10"))
        features=[number(row.get(k+" /10")) for k in FACTORS]
        if None in features or None in (fs,fc,nc,ss) or fs<6 or fc<60 or nc<45 or ss<5 or not row.get("Filing Published") or (row.get("Filing Facts Count") or 0)<3:continue
        liquid=liquidity(tick,None,traded_value=tech.get("Average Traded Value"))
        spread=number(liquid.get("Bid Ask Spread (bps)")); opening=number((tick.get("ohlc") or {}).get("open")); prev=number(tech.get("Previous Close"));p=number(tick.get("last_price"))
        lo=number(tech.get("Entry Low"));hi=number(tech.get("Entry High"))
        if None in (spread,opening,prev,p,lo,hi) or prev<=0 or liquid.get("Liquidity Status") not in {"OK","WIDE SPREAD"} or not lo<=p<=hi:continue
        # Avoid duplicated cross-listed companies within the same capture.
        it=run.items[t];company=it.get("ISIN") or it["Exchange"]+":"+it["Symbol"]
        if company in seen:continue
        seen.add(company)
        rec.append({"identity":it["Exchange"]+":"+it["Symbol"],"company":company,"day":now.date().isoformat(),"observed":now.isoformat(),
                    "features":features,"coverage":[1.,fc/100,1.,1.],"confidence_extra":.15*nc+10.,
                    "gap":100*(opening/prev-1),"spread":spread,"reference":p,
                    "evidence":{"capture_version":"v45","original_score_computed":row.get("Research scored at"),
                                "technical_candle_start":str(tech.get("Candle time")),"filing_published":str(row.get("Filing Published")),
                                "filing_url":str(row.get("Filing URL")),"fundamental_retrieved":str(row.get("Fundamental retrieved")),
                                "news_publication":str(row.get("News latest publication")),
                                "sector_method":str(row.get("Sector method")),"source":"ACTUALLY OBSERVED LIVE V4 REPORT"}})
    run.calibration.record(run.mode,rec)
