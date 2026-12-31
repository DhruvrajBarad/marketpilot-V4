"""Adaptive, forward-only monitoring of actual V4.7+ observed research setups.

No orders, reconstructed factors, or live success claims. Old V4.4/5 samples are
preserved but do not train this cohort because the V4.7 evidence gate changed.
"""
from __future__ import annotations
from datetime import timedelta
from collections import defaultdict
import itertools,json,math,os
import numpy as np
import pandas as pd
from mp_v44_calibration import Calibration,default_profile,profile_valid,FACTORS,MIN_ROWS,MIN_DAYS,MIN_SPAN,MIN_SELECTED,MIN_SELECTED_DAYS
from mp_v4_disk_cache import scope
from mp_v41_research import number,liquidity
from mp_v4_freshness import evaluate_tick,age_seconds,within_window
from mp_v47_research import evidence_review
from mp_v41_filings import company_id

VERSION="v48-live-1"
KIND="calibration_v48"
MIN_MONITOR=20

def valid_profile(mode,p):
    if not isinstance(p,dict) or not profile_valid(mode,p):return False
    base=default_profile(mode)
    return (p.get("id")=="BASELINE" and p==base or
            str(p.get("id","")).startswith(VERSION+"-"+mode+"-") and
            all(abs(p["weights"][k]-base["weights"][k])<=5 for k in FACTORS) and
            all(p[k]==base[k] for k in ("strong","gap","spread")))

def weight_candidates(mode):
    base=default_profile(mode)
    for i,(src,dst) in enumerate(itertools.permutations(FACTORS,2)):
        w=dict(base["weights"]);w[src]-=5;w[dst]+=5
        if min(w.values())>=5:yield {**base,"weights":w,"id":f"{VERSION}-{mode}-{i}"}

def expected_window(obs,calendar,mode):
    """Exact fixed future path; next fully subsequent bar/session only."""
    when=pd.Timestamp(obs["observed"])
    if when.tzinfo is None:return None,None
    d=when.tz_convert("Asia/Kolkata").date()
    if mode=="Intraday":
        session=calendar.session(d)
        if not session:return None,None
        start=pd.Timestamp(session.start);end=pd.Timestamp(session.end)
        first=start+((when-start)//pd.Timedelta(minutes=15)+1)*pd.Timedelta(minutes=15)
        last=end-pd.Timedelta(minutes=15)
        return pd.date_range(first,last,freq="15min"),end
    if mode!="Swing":return None,None
    days=[]
    for _ in range(60):
        d+=timedelta(days=1);session=calendar.session(d)
        if session:days.append(d)
        if len(days)==10:return days,pd.Timestamp(session.end)
    return None,None

def outcome(obs,bars,now,calendar,mode,action_dates=()):
    """Resolve only after entire horizon. No entry if next open is outside
    archived entry range. Same-bar target/stop ambiguity goes to stop."""
    try:
        idx,end=expected_window(obs,calendar,mode)
        if end is None or pd.Timestamp(now)<end+pd.Timedelta(minutes=2):return None
        if len(idx)==0:return {"status":"NO ENTRY","end":end.isoformat(),"reason":"NO NEXT FULL BAR"}
        if bars is None or bars.empty:return None
        if not isinstance(bars.index,pd.DatetimeIndex) or bars.index.tz is None:return None
        f=bars.sort_index().copy(); f.index=f.index.tz_convert("Asia/Kolkata")
        if f.index.has_duplicates:return None
        day=pd.Timestamp(obs["observed"]).tz_convert("Asia/Kolkata").date()
        if any(day<=pd.Timestamp(a).date()<=max(end.date(),f.index[-1].date()) for a in action_dates):
            return {"status":"EXCLUDED","end":end.isoformat(),"reason":"CORPORATE ACTION / PRICE BASIS"}
        if mode=="Intraday":
            if not idx.isin(f.index).all():return None
            future=f.loc[idx]
        else:
            future=f.loc[np.isin(f.index.date,idx)]
            if list(future.index.date)!=idx:return None
        a=future[["Open","High","Low","Close"]].to_numpy(float)
        if not np.isfinite(a).all() or (a<=0).any() or (a[:,1]<np.maximum(a[:,0],a[:,3])).any() or (a[:,2]>np.minimum(a[:,0],a[:,3])).any() or (a[:,1]<a[:,2]).any():return None
        ref,lo,hi,t1,t2,s1,s2=[number(obs.get(k)) for k in ("reference","entry_low","entry_high","t1","t2","s1","s2")]
        if None in (ref,lo,hi,t1,t2,s1,s2) or not 0<s2<s1<lo<=ref<=hi<t1<t2:return {"status":"EXCLUDED","end":end.isoformat(),"reason":"INVALID LEVELS"}
        opening=float(a[0,0])
        if abs(opening/ref-1)>.35 or (np.abs(a[1:,0]/a[:-1,3]-1)>.35).any():
            return {"status":"EXCLUDED","end":end.isoformat(),"reason":"PRICE BASIS / GAP"}
        if not lo<=opening<=hi:return {"status":"NO ENTRY","end":end.isoformat(),"reason":"NEXT OPEN OUTSIDE ENTRY RANGE"}
        def path(target,stop):
            for o,h,l,c in a:
                if o<=stop:return "STOP",o
                if o>=target:return "TARGET",o
                if l<=stop:return "STOP",stop
                if h>=target:return "TARGET",target
            return "TIME",a[-1,3]
        x,_=path(t1,s2);y,exit_price=path(t2,s2);z,_=path(t1,s1)
        return {"status":"RESOLVED","end":end.isoformat(),"entry_price":opening,
                "return_pct":round((exit_price/opening-1)*100,5),
                "horizon_return_pct":round((a[-1,3]/opening-1)*100,5),
                "t1_hit":int(x=="TARGET"),"t2_hit":int(y=="TARGET"),
                "sl1_hit":int(z=="STOP"),"sl2_hit":int(y=="STOP"),"exit_reason":y}
    except (KeyError,TypeError,ValueError,OverflowError,IndexError):return None

def _eligible(row,run,tick,now,plan,research):
    from mp_v4_auto_analysis import research_at
    from mp_v43_stable import today_session,expected_bar,event_block
    from mp_v4_session import session_for
    if row.get("Feed Status")!="LIVE" or row.get("Analysis Status")!="COMPLETE" or pd.isna(row.get("Rank")) or not plan:return None
    if not evaluate_tick(tick,now)["trade_fresh"] or not all(within_window(age_seconds(now,row.get(c))) for c in ("Last Tick Time","Last Trade Time","Receive Time")):return None
    _,tech,frozen=plan
    if not frozen.get("_rankable") or frozen.get("Research scored at")!=row.get("Research scored at"):return None
    vals,states=research_at(research,now)
    if not all(v=="READY" for v in states.values()):return None
    session=today_session(run.open,now);prior=session_for(run.open,now)
    if not prior or not session:return None
    if run.mode=="Swing":
        if pd.Timestamp(tech["Candle time"]).date()!=prior.day:return None
    elif pd.Timestamp(tech["Candle time"])!=expected_bar(session,now,15) or row.get("5m Entry Trend")!="BULLISH":return None
    if tech.get("Signal")!="BUY SETUP" or tech.get("Timeframe Confirmation")!="ALIGNED" or tech.get("Market Regime") in {"BEARISH","HIGH VOLATILITY"} or tech.get("Level Status") in {"RESISTANCE BEFORE T1","LEVELS UNAVAILABLE","WIDE RISK DISTANCE"} or "REVIEW" in str(tech.get("Corporate Action Status")):return None
    if event_block(vals["news"].get("Event Risk")) or vals["news"].get("Event Risk") in (None,"UNAVAILABLE"):return None
    if row.get("Research Review")!="NO ADDITIONAL FLAG" or evidence_review(tech,vals["fundamental"],vals["news"],now):return None
    if row.get("Valuation Review")=="ABOVE PEER RANGE" or ((number(row.get("Breadth Coverage %")) or 0)>=50 and (number(row.get("Market Breadth %")) or 0)<35):return None
    features=[number(frozen.get(k+" /10")) for k in FACTORS]
    fc=number(frozen.get("Fundamental Coverage %"));nc=number(frozen.get("News Confidence %"));v3=number(frozen.get("V3 Coverage %"))
    if None in features or None in (fc,nc,v3) or not all(0<=x<=10 for x in features) or not 60<=fc<=100 or not 45<=nc<=100 or v3<80 or features[1]<6 or features[2]<5 or not frozen.get("Filing Published") or (number(frozen.get("Filing Facts Count")) or 0)<3:return None
    # Use fresh quote/depth independent of score direction, including candidates
    # below 80; this avoids collecting only today's already-selected winners.
    liquid=liquidity(tick,None,traded_value=tech.get("Average Traded Value"))
    spread=number(liquid.get("Bid Ask Spread (bps)"));opening=number((tick.get("ohlc") or {}).get("open"))
    prev=number(tech.get("Previous Close"));p=number(tick.get("last_price"))
    lo,hi,t1,t2,s1,s2=[number(tech.get(k)) for k in ("Entry Low","Entry High","Target 1","Target 2","Stop Loss 1","Stop Loss 2")]
    if None in (spread,opening,prev,p,lo,hi,t1,t2,s1,s2) or prev<=0 or not 0<s2<s1<lo<=p<=hi<t1<t2:return None
    gap=100*(opening/prev-1)
    if liquid.get("Liquidity Status")!="OK" or abs(gap)>=2 or not 0<=spread<=50:return None
    return {"features":features,"coverage":[1.,fc/100,1.,1.],"confidence_extra":.15*nc+10.,
            "gap":gap,"spread":spread,"reference":p,"entry_low":lo,"entry_high":hi,"t1":t1,"t2":t2,"s1":s1,"s2":s2,
            "displayed_score":number(row.get("Common Score /100")),"displayed_recommendation":str(row.get("Recommendation")),
            "actual_entry_confirmed":bool(row.get("Entry Status")=="LIVE ENTRY CONFIRMED"),
            "profile":str(frozen.get("Calibration Profile","BASELINE")),
            "evidence":{"capture_version":VERSION,"source":"ACTUALLY OBSERVED LIVE REPORT",
                        "research_scored_at":str(frozen.get("Research scored at")),"technical_candle":str(tech.get("Candle time")),
                        "filing_published":str(frozen.get("Filing Published")),"news_publication":str(frozen.get("News latest publication")),
                        "quality_rules":"V49-AUDIT-1","quality_gate":True,"quality_review":row.get("Research Review"),
                        "exchange_tick":str(tick.get("exchange_timestamp")),"last_trade":str(tick.get("last_trade_time")),"receive_time":str(tick.get("received_at"))}}

def capture_frame(run,frame,now):
    """Called only from existing checkpoint, no additional report builds."""
    if getattr(run,"is_post",False) or not hasattr(run.open,"session") or not run.open(now) or frame.empty:return 0
    status,_,ticks,subs=run.manager.snapshot()
    if status!="CONNECTED":return 0
    subs=set(subs);seen=set();seen_confirmed=set();records=[];confirmed=[]
    with run.lock:
        plans=dict(run.plans);research={k:dict(v) for k,v in run.research.items()}
        alerts=dict(getattr(run,"urgent_alerts",{}));latches=dict(run.latches)
    # Avoid processing non-mapped inventory and already-observed companies.
    taken=run.calibration.captured_today(run.mode,now.date())
    taken_confirmed=run.calibration.captured_today(run.mode,now.date(),confirmed=True)
    for row in frame.to_dict("records"):
        token=number(row.get("Token"))
        if token is None or int(token) not in subs:continue
        t=int(token);it=run.items.get(t)
        if not it or t in latches:continue
        alert=alerts.get(t)
        if alert and pd.Timestamp(alert["until"])>pd.Timestamp(now):continue
        company=company_id(it)
        need_candidate=company not in taken and company not in seen
        need_confirmed=(row.get("Entry Status")=="LIVE ENTRY CONFIRMED" and company not in taken_confirmed and company not in seen_confirmed)
        if not need_candidate and not need_confirmed:continue
        eligible=_eligible(row,run,ticks.get(t,{}),now,plans.get(t),research.get(t,{}))
        if not eligible:continue
        record={**eligible,"identity":it["Exchange"]+":"+it["Symbol"],"company":company,
                "day":now.date().isoformat(),"observed":now.isoformat(),"mode":run.mode}
        if need_candidate:records.append(record);seen.add(company)
        if need_confirmed and record["actual_entry_confirmed"]:confirmed.append(record);seen_confirmed.add(company)
    if records:run.calibration.record(run.mode,records)
    if confirmed:run.calibration.record_confirmed(run.mode,confirmed)
    return len(records)

def _matrix(rows):
    dates,idx=np.unique([r["day"] for r in rows],return_inverse=True)
    return (np.asarray([r["features"] for r in rows],float),np.asarray([r["coverage"] for r in rows],float),
        np.asarray([r["confidence_extra"] for r in rows],float),np.asarray([r.get("return_pct",0.) for r in rows],float),
        np.asarray([r["status"]=="RESOLVED" for r in rows],bool),dates,idx)

def _metric(matrix,p):
    features,coverage,extra,returns,filled,dates,idx=matrix
    w=np.array([p["weights"][k] for k in FACTORS]);eff=coverage*w;total=eff.sum(axis=1)
    score=np.round((features*eff).sum(axis=1)/np.maximum(total,1e-9)*10,1)
    confidence=np.round(.55*np.round(total,1)+.20*coverage[:,1]*100+extra,1)
    selected=(np.round(total,1)>=70)&(confidence>=70)&(score>=p["strong"])&filled
    counts=np.bincount(idx[selected],minlength=len(dates));sums=np.bincount(idx[selected],weights=returns[selected],minlength=len(dates))
    daily=np.divide(sums,counts,out=np.zeros(len(dates),dtype=float),where=counts>0)
    return float(daily.mean()),int(selected.sum()),int((counts>0).sum()),daily

def _enough(x):return x[1]>=MIN_SELECTED and x[2]>=MIN_SELECTED_DAYS

def _lower(diff,mode):
    block=10 if mode=="Swing" else 5
    blocks=np.array([diff[i:i+block].mean() for i in range(0,len(diff)-block+1,block)])
    if len(blocks)<3:return None
    return float(np.quantile(np.random.default_rng(48).choice(blocks,(2000,len(blocks)),replace=True).mean(axis=1),.05))

def evaluate_live(rows,mode,incumbent=None,prior_end=None):
    """One weight-only challenger, selected on purged train+validation; one
    non-overlapping later holdout. Compare both current and original profile."""
    base=default_profile(mode);inc=incumbent if valid_profile(mode,incumbent) else base
    ordered=sorted(rows,key=lambda r:(r["day"],r["observed"],r["identity"]))
    unique={}
    for r in ordered:unique.setdefault((r["day"],r.get("company") or r["identity"]),r)
    rows=list(unique.values());dates=sorted({r["day"] for r in rows})
    state={"version":VERSION,"status":"COLLECTING OBSERVATIONS","samples":len(rows),"days":len(dates),"candidate":None}
    if len(rows)<MIN_ROWS or len(dates)<MIN_DAYS or (pd.Timestamp(dates[-1])-pd.Timestamp(dates[0])).days<MIN_SPAN:return state
    a,b=dates[len(dates)//2],dates[3*len(dates)//4]
    if prior_end and b<=prior_end:
        state["status"]="AWAITING NEW UNSEEN HOLDOUT";return state
    train=[r for r in rows if r["day"]<a and pd.Timestamp(r["end"]).date()<pd.Timestamp(a).date()]
    valid=[r for r in rows if a<=r["day"]<b and pd.Timestamp(r["end"]).date()<pd.Timestamp(b).date()]
    test=[r for r in rows if r["day"]>=b]
    if any(len(x)<MIN_SELECTED or len({r["day"] for r in x})<MIN_SELECTED_DAYS for x in (train,valid,test)):
        state["status"]="INSUFFICIENT PURGED SAMPLE";return state
    mats=list(map(_matrix,(train,valid,test)))
    bv=[_metric(m,base) for m in mats];iv=[_metric(m,inc) for m in mats]
    if not all(_enough(x) for x in bv+iv):
        state["status"]="INSUFFICIENT BASELINE / INCUMBENT ENTRIES";return state
    best=None
    for p in weight_candidates(mode):
        if p==inc:continue
        tr,va=_metric(mats[0],p),_metric(mats[1],p)
        if not _enough(tr) or not _enough(va) or tr[0]<=max(bv[0][0],iv[0][0]) or va[0]<=max(bv[1][0],iv[1][0]):continue
        key=(va[0]-max(bv[1][0],iv[1][0]),tr[0]-max(bv[0][0],iv[0][0]))
        if best is None or key>best[0]:best=(key,p)
    # Require enough independent date blocks before looking at any holdout.
    if len(mats[2][-2])<(30 if mode=="Swing" else 15):
        state["status"]="INSUFFICIENT HOLDOUT BLOCKS";return state
    state.update({"holdout_start":b,"holdout_end":dates[-1],"holdout_label_end":max(str(pd.Timestamp(r["end"]).date()) for r in test),"train_rows":len(train),"validation_rows":len(valid),"test_rows":len(test),
                  "holdout_baseline_mean_pct":round(bv[2][0],5),"holdout_incumbent_mean_pct":round(iv[2][0],5)})
    if best:
        challenger=best[1];testval=_metric(mats[2],challenger)
        lows=[_lower(testval[3]-x[3],mode) for x in (bv[2],iv[2])]
        delta=min(testval[0]-bv[2][0],testval[0]-iv[2][0])
        state.update({"holdout_candidate_mean_pct":round(testval[0],5),"improvement_pct":round(delta,5),"lower_90_pct":None if any(x is None for x in lows) else round(min(lows),5),"holdout_candidate_count":testval[1]})
        if _enough(testval) and testval[0]>0 and delta>=.10 and all(x is not None and x>0 for x in lows):
            return {**state,"status":"WEIGHT CHANGE VALIDATED","candidate":challenger}
    if inc!=base:
        lower=_lower(bv[2][3]-iv[2][3],mode)
        if bv[2][0]-iv[2][0]>=.10 and lower is not None and lower>0:
            return {**state,"status":"BASELINE ROLLBACK VALIDATED","candidate":base}
    state["status"]="WEIGHTS RETAINED / NO VALIDATED IMPROVEMENT"
    return state

class AdaptiveCalibration(Calibration):
    def __init__(self,cache,key):
        super().__init__(cache,key)
        self.scope=scope(key+"|"+VERSION);self.confirmed_scope=scope(key+"|"+VERSION+"|confirmed");self._captured={};self._review_cursor=0;self._next_review=None;self._fit_day=None;self._monitor_at=None
    def status(self,mode):
        value=self.cache.get(KIND,self.scope+":"+mode)
        try:return json.loads(value[0]) if value else {"status":"COLLECTING OBSERVATIONS","samples":0,"days":0,"monitor":{}}
        except (ValueError,TypeError):return {"status":"CALIBRATION UNAVAILABLE","samples":0,"days":0,"monitor":{}}
    def profile(self,mode,now=None):
        # Existing explicit shadow-only setting remains respected. No changes
        # to a profile during a session; approval after close is effective on
        # the next calendar date (actual report still uses exchange calendar).
        if os.getenv("MP_CALIBRATION_AUTO_APPLY","1")!="1":return default_profile(mode)
        state=self.status(mode);now=pd.Timestamp.now(tz="Asia/Kolkata") if now is None else pd.Timestamp(now)
        effective=state.get("effective_after")
        p=state.get("candidate") if effective and now.date().isoformat()>effective else state.get("incumbent")
        return p if valid_profile(mode,p) else default_profile(mode)
    def captured_today(self,mode,day,confirmed=False):
        key=(mode,str(day),confirmed)
        if key not in self._captured:
            with self._db() as db:
                rows=db.execute("SELECT observation FROM v44_calibration WHERE scope=? AND mode=? AND day=?",(self.confirmed_scope if confirmed else self.scope,mode,str(day))).fetchall()
            self._captured={k:v for k,v in self._captured.items() if k[1]==str(day)}
            self._captured[key]={json.loads(r[0])["company"] for r in rows}
        return self._captured[key]
    def record(self,mode,records):
        super().record(mode,records)
        for r in records:self._captured.setdefault((mode,r["day"],False),set()).add(r["company"])
    def record_confirmed(self,mode,records):
        # Distinct cohort: a later first actual confirmed entry remains
        # monitorable even if an earlier score-independent setup was sampled.
        with self._db() as db:
            db.executemany("INSERT INTO v44_calibration VALUES(?,?,?,?,?,NULL) ON CONFLICT DO NOTHING",
                [(self.confirmed_scope,mode,r["identity"],r["day"],json.dumps(r,allow_nan=False)) for r in records])
        for r in records:self._captured.setdefault((mode,r["day"],True),set()).add(r["company"])
    def resolve(self,mode,identity,bars,now,calendar,action="",actions=()):
        if not hasattr(calendar,"session") or "REVIEW" in str(action):return 0
        count=0
        with self._db() as db:
            records=db.execute("SELECT scope,day,observation FROM v44_calibration WHERE scope IN (?,?) AND mode=? AND identity=? AND outcome IS NULL",(self.scope,self.confirmed_scope,mode,identity)).fetchall()
            for cohort,day,raw in records:
                result=outcome(json.loads(raw),bars,now,calendar,mode,actions)
                if result:
                    db.execute("UPDATE v44_calibration SET outcome=? WHERE scope=? AND mode=? AND identity=? AND day=? AND outcome IS NULL",(json.dumps(result,allow_nan=False),cohort,mode,identity,day));count+=1
        return count
    def recover(self,mode,identity,bars,now,calendar,actions=()):
        return self.resolve(mode,identity,bars,now,calendar,actions=actions)
    def _rows(self,mode,now,confirmed=False):
        with self._db() as db:
            raw=db.execute("SELECT observation,outcome FROM v44_calibration WHERE scope=? AND mode=? AND day>=?",(self.confirmed_scope if confirmed else self.scope,mode,str(now.date()-timedelta(days=730)))).fetchall()
        unique={}
        for o,v in raw:
            a=json.loads(o)
            if a.get("evidence",{}).get("capture_version")!=VERSION:continue
            a={**a,**(json.loads(v) if v else {"status":"PENDING"})}
            key=(a["day"],a["company"])
            if key not in unique or a["observed"]<unique[key]["observed"]:unique[key]=a
        return list(unique.values())
    def monitor(self,mode,now):
        rows=self._rows(mode,now)
        actual=[x for x in self._rows(mode,now,confirmed=True) if x.get("actual_entry_confirmed")]
        filled=[x for x in actual if x["status"]=="RESOLVED"]
        n=len(filled)
        return {"captured":len(rows),"pending":sum(x["status"]=="PENDING" for x in rows),"resolved":sum(x["status"]=="RESOLVED" for x in rows),
                "actual_confirmed":len(actual),"confirmed_pending":sum(x["status"]=="PENDING" for x in actual),"confirmed_resolved":n,"confirmed_no_entry":sum(x["status"]=="NO ENTRY" for x in actual),
                "confirmed_excluded":sum(x["status"]=="EXCLUDED" for x in actual),
                "t1_hit_pct":round(100*sum(x["t1_hit"] for x in filled)/n,1) if n>=MIN_MONITOR else None,
                "t2_hit_pct":round(100*sum(x["t2_hit"] for x in filled)/n,1) if n>=MIN_MONITOR else None,
                "sl1_hit_pct":round(100*sum(x["sl1_hit"] for x in filled)/n,1) if n>=MIN_MONITOR else None,
                "sl2_hit_pct":round(100*sum(x["sl2_hit"] for x in filled)/n,1) if n>=MIN_MONITOR else None,
                "positive_return_pct":round(100*sum(x["return_pct"]>0 for x in filled)/n,1) if n>=MIN_MONITOR else None}
    def update(self,mode,now):
        prior=self.status(mode);day=now.date().isoformat()
        if prior.get("checked_day")==day:return prior
        rows=self._rows(mode,now)
        inc=self.profile(mode,now)
        # Preserve approved shadow candidate when explicit auto-apply is off;
        # compare the previously validated profile, not an untested setting.
        old=prior.get("candidate") if prior.get("effective_after","9999")<day else prior.get("incumbent")
        if valid_profile(mode,old):inc=old
        usable=[r for r in rows if r["status"] in {"RESOLVED","NO ENTRY"}]
        state=evaluate_live(usable,mode,inc,prior.get("holdout_label_end") or prior.get("holdout_end"))
        candidate=state.get("candidate")
        state.update({"checked_day":day,"incumbent":inc,"monitor":self.monitor(mode,now)})
        if candidate is not None:
            state.update({"candidate":candidate,"effective_after":day})
        elif prior.get("holdout_end") and not state.get("holdout_end"):
            state["holdout_end"]=prior["holdout_end"]
            if prior.get("holdout_label_end"):state["holdout_label_end"]=prior["holdout_label_end"]
        # An unsuccessful or insufficient new fit retains incumbent; never
        # silently reverts a proven profile just because no new data has arrived.
        from mp_v45_storage import UPSERT
        stamp=pd.Timestamp.now(tz="UTC").isoformat()
        payload=json.dumps(state,allow_nan=False)
        with self._db() as db:
            if state.get("holdout_end") and state.get("holdout_end")!=prior.get("holdout_end"):
                db.execute(UPSERT,("calibration_audit_v48",self.scope+":"+mode+":"+state["holdout_end"],payload,stamp))
            db.execute(UPSERT,(KIND,self.scope+":"+mode,payload,stamp))
        return state
    def review(self,run,now,warmed):
        """Bounded shared worker: reuse warmed completed history in both modes.
        Only after core warm-up and market close, one targeted extra 15m fetch
        per batch for a due Intraday setup if selected mode is Swing."""
        if self._next_review is not None and now<self._next_review:return
        self._next_review=now+timedelta(seconds=60)
        if not hasattr(run.open,"session"):return
        post=bool(getattr(run,"is_post",False));active=run.open(now)
        scopes=self.observation_scopes() if hasattr(self,"observation_scopes") and post and not active and warmed else (self.scope,self.confirmed_scope)
        marks=",".join("?" for _ in scopes)
        with self._db() as db:
            pending=db.execute(f"SELECT scope,mode,identity,MIN(day) FROM v44_calibration WHERE scope IN ({marks}) AND outcome IS NULL AND day<=? AND day>=? GROUP BY scope,mode,identity ORDER BY mode,identity",(*scopes,str(now.date()),str(now.date()-timedelta(days=730)))).fetchall()
        due=[];maturity={}
        post_scopes={v for (phase,grade),v in getattr(self,"shadow_scopes",{}).items() if phase=="POST MARKET"}
        for cohort,mode,identity,day in pending:
            key=(cohort,mode,day)
            if key not in maturity:
                d=pd.Timestamp(day).date();session=run.open.session(d)
                if cohort in post_scopes:
                    from mp_v49_history import shadow_window,WINDOW_RULE
                    # Earliest possible maturity; resolver checks each actual
                    # observation time/rule before touching its outcome.
                    _,end=shadow_window({"observed":pd.Timestamp(day,tz="Asia/Kolkata").isoformat(),"phase":"POST MARKET","window_rule":WINDOW_RULE},run.open,mode)
                else:_,end=expected_window({"observed":session.start.isoformat()},run.open,mode) if session else (None,None)
                maturity[key]=bool(end is not None and pd.Timestamp(now)>=end+pd.Timedelta(minutes=2))
            if maturity[key]:due.append((mode,identity))
        pending=list(dict.fromkeys(due))
        lookup={it["Exchange"]+":"+it["Symbol"]:t for t,it in run.items.items()}
        # Select due identities with warmed data; round-robin retry rather
        # than one-shot claims or rescanning every listing every refresh.
        extra=False
        for i in range(min(24,len(pending))):
            if run.stop_event.is_set():return
            mode,identity=pending[(self._review_cursor+i)%len(pending)];token=lookup.get(identity)
            if token is None:continue
            with run.lock:h=run.history.get(token,{}).copy()
            frame=h.get("daily" if mode=="Swing" else "intraday")
            if (frame is None or frame.empty) and mode=="Intraday" and post and warmed and not extra:
                extra=True
                try:frame=run._completed(token,"15minute")
                except Exception:continue
            if frame is None or frame.empty:continue
            # No intraday current-session incomplete frames are eligible before close.
            from mp_v41_filings import rows_for
            item=run.items[token]
            try:
                events,_=rows_for("corporate_events",item,now)
                if run.exchange_sources:events+=run.exchange_sources.matching("corporate_events",item,now)
                actions=[r["event_date"] for r in events if r.get("category","").upper() in {"SPLIT","BONUS","RIGHTS","DEMERGER","DIVIDEND"} and r.get("event_date") and r.get("event_date_basis") in (None,"","EX-DATE")]
                self.resolve(mode,identity,frame,now,run.open,h.get("factors",{}).get("Corporate Action Status",""),actions)
            except Exception:continue
        self._review_cursor+=min(24,len(pending))
        # Review both profiles after close, once per day and after report warm-up.
        if post and not active and warmed and self._review_cursor>=len(pending) and self._fit_day!=now.date():
            for mode in ("Intraday","Swing"):
                self.update(mode,now)
            self._fit_day=now.date()
        # Refresh counts/outcomes without fitting again. Once per 15 minutes,
        # after close, never during live scanner/rendering.
        if post and warmed and (self._monitor_at is None or now-self._monitor_at>=timedelta(minutes=15)):
            for mode in ("Intraday","Swing"):
                state=self.status(mode)
                state["monitor"]=self.monitor(mode,now)
                state["monitor_checked"]=now.isoformat()
                self.cache.put(KIND,self.scope+":"+mode,json.dumps(state,allow_nan=False))
            self._monitor_at=now
        run.calibration_state=self.status(run.mode)
