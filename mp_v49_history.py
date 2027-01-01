"""V4.9: audited training history and a separate forward research cohort.

A historical report, replay, or unconfirmed setup is not a confirmed live
trade. Original observations/outcomes are immutable; incompatible records
are audited but never silently promoted to the live calibration cohort.
"""
from collections import Counter
from datetime import timedelta
import json
import hashlib
import math
import pandas as pd
import numpy as np
from mp_v48_calibration import AdaptiveCalibration, VERSION, KIND, expected_window
from mp_v44_calibration import default_profile, FACTORS
from mp_v4_disk_cache import scope
from mp_v41_research import number
from mp_v41_filings import company_id
from mp_v4_freshness import evaluate_tick, within_window
from mp_v45_storage import UPSERT

AUDIT_KIND="calibration_quality_v49"
RULES="V49-AUDIT-1"
SHADOW_VERSION="v49-forward-research-1"
WINDOW_RULE="V4.9.1 FIRST FUTURE FULL SESSION"
PHASES=("LIVE","POST MARKET")
GRADES=("PARTIAL","FULL")

def _stamp(x):
    t=pd.Timestamp(x)
    if pd.isna(t) or t.tzinfo is None:raise ValueError("Missing timezone-qualified timestamp")
    return t

def _finite(x,lo,hi):
    n=number(x)
    return n is not None and lo<=n<=hi

def validate_observation(a,mode,now,identity=None,day=None,confirmed=False):
    """Validate actual earlier V4.8+ capture contents without inventing evidence."""
    reasons=[]
    try:
        ev=a.get("evidence") or {}
        if ev.get("capture_version")!=VERSION or ev.get("source")!="ACTUALLY OBSERVED LIVE REPORT":reasons.append("Incompatible capture version / source")
        if a.get("mode")!=mode or (identity is not None and a.get("identity")!=identity) or (day is not None and a.get("day")!=day) or not isinstance(a.get("company"),str) or not a["company"].strip():reasons.append("Identity / mode mismatch")
        when=_stamp(a.get("observed"))
        if str(when.tz_convert("Asia/Kolkata").date())!=a.get("day") or when>_stamp(now):reasons.append("Observation time mismatch")
        if not str(a.get("identity","")).startswith(("NSE:","BSE:")):reasons.append("Invalid listing")
        features=a.get("features",[]);coverage=a.get("coverage",[])
        if len(features)!=4 or not all(_finite(x,0,10) for x in features) or number(features[1])<6 or number(features[2])<5:reasons.append("Incomplete / invalid scoring factors")
        if len(coverage)!=4 or not all(_finite(x,0,1) for x in coverage) or any(number(coverage[i])!=1. for i in (0,2,3)) or not _finite(coverage[1],.6,1):reasons.append("Insufficient factor coverage")
        if not _finite(a.get("confidence_extra"),16.75,25):reasons.append("News confidence missing / low")
        if not _finite(a.get("gap"),-2,2) or abs(float(a["gap"]))>=2 or not _finite(a.get("spread"),0,50):reasons.append("Liquidity / gap filter")
        v=[number(a.get(k)) for k in ("s2","s1","entry_low","reference","entry_high","t1","t2")]
        if None in v or not 0<v[0]<v[1]<v[2]<=v[3]<=v[4]<v[5]<v[6]:reasons.append("Missing / invalid original entry and target levels")
        for field in ("research_scored_at","technical_candle","filing_published"):
            try:
                t=_stamp(ev.get(field))
                if t>when:reasons.append("Future "+field)
            except Exception:reasons.append("Missing "+field)
        # V48 recorded only summarized evidence. V49 additionally preserves tick and
        # quality-gate evidence; do not invent these fields for earlier observations.
        if ev.get("quality_rules")==RULES:
            for field in ("exchange_tick","last_trade","receive_time"):
                try:
                    age=(when-_stamp(ev.get(field))).total_seconds()
                    if not within_window(age):reasons.append("Unverified "+field)
                except Exception:reasons.append("Missing "+field)
            if ev.get("quality_review")!="NO ADDITIONAL FLAG" or ev.get("quality_gate") is not True:reasons.append("Quality review not passed")
        if confirmed and a.get("actual_entry_confirmed") is not True:reasons.append("Not an actual confirmed setup")
    except (ValueError,TypeError,KeyError,IndexError,OverflowError,AttributeError):reasons.append("Malformed observation")
    return sorted(set(reasons))

def validate_result(a,r,now):
    if r is None:return []
    try:
        end=_stamp(r.get("end"))
        if not _stamp(a["observed"])<end<=_stamp(now):return ["Outcome date mismatch"]
        status=r.get("status")
        if status in ("EXCLUDED","NO ENTRY"):return [] if r.get("reason") else ["Missing outcome reason"]
        if status!="RESOLVED":return ["Unknown outcome status"]
        if not all(_finite(r.get(k),-100,1e6) for k in ("return_pct","horizon_return_pct")):return ["Invalid outcome return"]
        if not _finite(r.get("entry_price"),float(a["entry_low"]),float(a["entry_high"])):return ["Invalid outcome entry"]
        if not all(r.get(k) in (0,1) for k in ("t1_hit","t2_hit","sl1_hit","sl2_hit")):return ["Invalid target/stop result"]
        if r.get("exit_reason") not in ("TARGET","STOP","TIME"):return ["Invalid exit reason"]
        if r["t2_hit"] and not r["t1_hit"]:return ["T2 cannot precede T1"]
        if bool(r["t2_hit"])!=(r["exit_reason"]=="TARGET") or bool(r["sl2_hit"])!=(r["exit_reason"]=="STOP"):return ["Exit reason inconsistent with target/stop result"]
        return []
    except (ValueError,TypeError,KeyError,OverflowError,AttributeError):return ["Malformed outcome"]

def shadow_window(obs,calendar,mode):
    if obs.get("phase")=="LIVE":return expected_window(obs,calendar,mode)
    # Post-market labels always begin AFTER actual observation. Never classify
    # a previous session's candle as a future or live observation.
    when=_stamp(obs["observed"]).tz_convert("Asia/Kolkata")
    # Preserve original label semantics for V4.9 records. New pre-open
    # observations must use today's upcoming session (not skip it).
    if obs.get("window_rule")!=WINDOW_RULE and mode=="Swing":return expected_window(obs,calendar,mode)
    d=when.date()
    if obs.get("window_rule")==WINDOW_RULE:
        first=calendar.session(d)
        if first and when<pd.Timestamp(first.start):d-=timedelta(days=1)
    days=[]
    for _ in range(60):
        d+=timedelta(days=1)
        session=calendar.session(d)
        if session:
            if mode=="Intraday":
                return pd.date_range(session.start, pd.Timestamp(session.end)-pd.Timedelta(minutes=15),freq="15min"),pd.Timestamp(session.end)
            days.append(d)
            if len(days)==10:return days,pd.Timestamp(session.end)
    return None,None

def shadow_outcome(obs,bars,now,calendar,mode,actions=()):
    """Research ranking label only: next full bar/session open to horizon close."""
    try:
        idx,end=shadow_window(obs,calendar,mode)
        if end is None or _stamp(now)<end+pd.Timedelta(minutes=2):return None
        if len(idx)==0:return {"status":"EXCLUDED","end":end.isoformat(),"reason":"NO NEXT FULL BAR"}
        if bars is None or bars.empty or not isinstance(bars.index,pd.DatetimeIndex) or bars.index.tz is None or bars.index.has_duplicates:return None
        f=bars.sort_index().copy();f.index=f.index.tz_convert("Asia/Kolkata")
        if mode=="Intraday":
            if not idx.isin(f.index).all():return None
            f=f.loc[idx]
        else:
            f=f.loc[np.isin(f.index.date,idx)]
            if list(f.index.date)!=idx:return None
        start=_stamp(obs["observed"]).tz_convert("Asia/Kolkata").date()
        if any(start<=pd.Timestamp(x).date()<=end.date() for x in actions):return {"status":"EXCLUDED","end":end.isoformat(),"reason":"CORPORATE ACTION"}
        a=f[["Open","High","Low","Close"]].to_numpy(float)
        if not np.isfinite(a).all() or (a<=0).any() or (a[:,1]<np.maximum(a[:,0],a[:,3])).any() or (a[:,2]>np.minimum(a[:,0],a[:,3])).any() or (a[:,1]<a[:,2]).any():return None
        ref=number(obs.get("reference"))
        if not ref or abs(a[0,0]/ref-1)>.35 or (np.abs(a[1:,0]/a[:-1,3]-1)>.35).any():return {"status":"EXCLUDED","end":end.isoformat(),"reason":"PRICE BASIS / GAP"}
        return {"status":"RESOLVED","end":end.isoformat(),"return_pct":round((a[-1,3]/a[0,0]-1)*100,5),"label":SHADOW_VERSION}
    except (ValueError,TypeError,KeyError,IndexError,OverflowError):return None

def validate_shadow_record(obs,result,mode,phase,grade,now,identity=None,day=None):
    """Check rather than rewrite historical forward-research evidence."""
    reasons=[]
    try:
        ev=obs.get("evidence") or {}
        when=_stamp(obs.get("observed"))
        if obs.get("mode")!=mode or obs.get("phase")!=phase or obs.get("grade")!=grade or ev.get("capture_version")!=SHADOW_VERSION:reasons.append("Incompatible research cohort")
        if (identity is not None and obs.get("identity")!=identity) or (day is not None and obs.get("day")!=day) or not obs.get("company") or str(when.tz_convert("Asia/Kolkata").date())!=obs.get("day") or when>_stamp(now):reasons.append("Observation identity/date mismatch")
        if not (str(obs.get("identity","")).startswith(("NSE:","BSE:")) and _finite(obs.get("reference"),1e-9,1e12)):reasons.append("Invalid listing/reference")
        features=obs.get("features",[]);coverage=obs.get("coverage",[])
        if (len(features)!=4 or len(coverage)!=4 or not _finite(features[0],0,10) or number(coverage[0])!=1
            or any(x is not None and not _finite(x,0,10) for x in features)
            or not all(_finite(x,0,1) for x in coverage)
            or any(x is None and number(c)!=0 for x,c in zip(features,coverage))):reasons.append("Missing or invalid factors/coverage")
        v50=obs.get("profile")=="V5 FIXED / NOT OPTIMIZED" and ev.get("score_model")=="V5_ABSOLUTE"
        if not v50 and grade=="FULL" and (any(x is None for x in features) or number(coverage[2])!=1 or number(coverage[3])!=1):reasons.append("Inconsistent full research grade")
        scores=[number(obs.get(k)) for k in ("rank_score","common_score","data_coverage")]
        if any(x is None or not 0<=x<=100 for x in scores) or scores[2]<=0:reasons.append("Inconsistent earned score")
        elif v50:
            weights=(75,10,10,5) if mode=="Intraday" else (60,25,10,5)
            tc=number(ev.get("technical_coverage"))
            if tc is None or not 70<=tc<=100 or len(features)!=4 or len(coverage)!=4:reasons.append("Invalid V5 coverage")
            else:
                expected=sum(w*(number(f) or 0)/10*(1 if i==0 else (number(c) or 0)) for i,(w,f,c) in enumerate(zip(weights,features,coverage)))
                expected_cov=(weights[0]*tc+sum(w*(number(c) or 0)*100 for w,c in zip(weights[1:],coverage[1:])))/100
                if abs(scores[0]-expected)>.02 or abs(scores[0]-scores[1])>.02 or abs(scores[2]-expected_cov)>.11:reasons.append("Inconsistent V5 absolute score")
        elif abs(scores[0]-scores[1]*scores[2]/100)>.15:reasons.append("Inconsistent earned score")
        if _stamp(ev.get("candle"))>when or _stamp(ev.get("research_scored_at"))>when:reasons.append("Future technical/research evidence")
        if obs.get("window_rule")==WINDOW_RULE and phase=="LIVE":
            for k in ("exchange_tick","last_trade","receive_time"):
                try:
                    if not within_window((when-_stamp(ev.get(k))).total_seconds()):reasons.append("Stale research "+k)
                except Exception:reasons.append("Missing research "+k)
        if result is not None:
            if not when<_stamp(result.get("end"))<=_stamp(now):reasons.append("Invalid outcome date")
            if result.get("status")=="RESOLVED":
                if result.get("label")!=SHADOW_VERSION or not _finite(result.get("return_pct"),-100,1e6):reasons.append("Invalid research result")
            elif result.get("status")!="EXCLUDED" or not result.get("reason"):reasons.append("Invalid research outcome status")
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError):reasons.append("Malformed research observation")
    return sorted(set(reasons))

class AuditedCalibration(AdaptiveCalibration):
    def __init__(self,cache,key):
        super().__init__(cache,key)
        self.legacy_scope=scope(key+"|v44-point-in-time")
        self.signal_scope=scope(key+"|v44")
        self.shadow_scopes={(phase,grade):scope(key+"|"+SHADOW_VERSION+"|"+phase+"|"+grade) for phase in PHASES for grade in GRADES}
        self._shadow_seen={};self._audit_days={}

    def captured_today(self,mode,day,confirmed=False):
        key=(mode,str(day),confirmed)
        if key not in self._captured:
            with self._db() as db:
                raw=db.execute("SELECT observation FROM v44_calibration WHERE scope=? AND mode=? AND day=?",(self.confirmed_scope if confirmed else self.scope,mode,str(day))).fetchall()
            seen=set()
            for (o,) in raw:
                try:seen.add(json.loads(o)["company"])
                except (ValueError,TypeError,KeyError):pass
            self._captured={k:v for k,v in self._captured.items() if k[1]==str(day)}
            self._captured[key]=seen
        return self._captured[key]

    def observation_scopes(self):
        return (self.scope,self.confirmed_scope,*self.shadow_scopes.values())

    def _rows(self,mode,now,confirmed=False):
        with self._db() as db:
            raw=db.execute("SELECT identity,day,observation,outcome FROM v44_calibration WHERE scope=? AND mode=? AND day>=?",(self.confirmed_scope if confirmed else self.scope,mode,str(now.date()-timedelta(days=730)))).fetchall()
        unique={}
        for identity,day,o,v in raw:
            try:
                a=json.loads(o);r=json.loads(v) if v else None
                if validate_observation(a,mode,now,identity,day,confirmed) or validate_result(a,r,now):continue
                a={**a,**(r or {"status":"PENDING"})}
                key=(a["day"],a["company"])
                if key not in unique or _stamp(a["observed"])<_stamp(unique[key]["observed"]):unique[key]=a
            except (ValueError,TypeError,KeyError,AttributeError):continue
        return list(unique.values())

    def capture_research(self,run,frame,now):
        """First genuine observation/company/day/grade/phase; even if no buy setup.
        NO results backfilled from saved reports or replays. Only current snapshots.
        """
        if frame.empty or not hasattr(run.open,"session"):return 0
        phase="POST MARKET" if getattr(run,"is_post",False) else "LIVE"
        if phase=="LIVE" and not run.open(now):return 0
        status,_,ticks,subs=run.manager.snapshot()
        if phase=="LIVE" and status!="CONNECTED":return 0
        subs=set(subs)
        with run.lock:plans=dict(run.plans)
        grouped={}
        for grade in GRADES:
            cohort=self.shadow_scopes[(phase,grade)];key=(cohort,run.mode,str(now.date()))
            if key not in self._shadow_seen:
                with self._db() as db:
                    raw=db.execute("SELECT observation FROM v44_calibration WHERE scope=? AND mode=? AND day=?",key).fetchall()
                seen=set()
                for (o,) in raw:
                    try:seen.add(json.loads(o)["company"])
                    except (ValueError,TypeError,KeyError):pass
                self._shadow_seen[key]=seen
            grouped[grade]=[cohort,key,self._shadow_seen[key],[]]
        self._shadow_seen={k:v for k,v in self._shadow_seen.items() if k[2]==str(now.date())}
        from mp_v43_stable import expected_bar,today_session
        from mp_v4_session import session_for
        session=run.session if phase=="POST MARKET" else session_for(run.open,now)
        if session is None:return 0
        expected=expected_bar(today_session(run.open,now),now,15) if phase=="LIVE" and run.mode=="Intraday" else None
        for row in frame.to_dict("records"):
            token=number(row.get("Token"))
            if token is None or pd.isna(row.get("Rank")):continue
            token=int(token);plan=plans.get(token);item=run.items.get(token)
            if not plan or not item:continue
            _,tech,frozen=plan
            try:
                candle=_stamp(tech.get("Candle time"))
                if phase=="LIVE":
                    if token not in subs or row.get("Feed Status")!="LIVE" or not evaluate_tick(ticks.get(token,{}),now)["trade_fresh"]:continue
                    if run.mode=="Intraday" and candle!=expected:continue
                    if run.mode=="Swing" and candle.date()!=session.day:continue
                else:
                    if row.get("Feed Status")!="HISTORICAL" or candle.date()!=session.day:continue
                row_candle=_stamp(row.get("Last Candle Time"))
                scored=_stamp(row.get("Research scored at"))
                frozen_at=_stamp(frozen.get("Research scored at"))
                if row_candle!=candle or not frozen_at<=scored<=_stamp(now):continue
                if row.get("Analysis Status")=="COMPLETE" and scored!=frozen_at:continue
                if phase=="LIVE" and not all(within_window((_stamp(now)-_stamp(row.get(k))).total_seconds()) for k in ("Last Tick Time","Last Trade Time","Receive Time")):continue
            except (ValueError,TypeError,AttributeError):continue
            ref=number(row.get("LTP"));rank_score=number(row.get("Rank Score /100"))
            if not ref or ref<=0 or rank_score is None:continue
            grade="FULL" if row.get("Analysis Status")=="COMPLETE" else "PARTIAL"
            cohort,key,seen,records=grouped[grade]
            company=company_id(item)
            if company in seen:continue
            features=[number(row.get(k+" /10")) for k in FACTORS]
            cov=[1.,(number(row.get("Fundamental Coverage %")) or 0)/100,(number(row.get("Sector Coverage %")) or 0)/100 if features[2] is not None else 0.,1. if features[3] is not None else 0.]
            if getattr(run,"simple_research",False):
                # Technical score is already absolute earned points; news uses
                # confidence coverage. Store exact observed V5 inputs separately.
                cov[3]=(number(row.get("News Confidence %")) or 0)/100
            if features[0] is None or any(x is not None and not 0<=x<=10 for x in features):continue
            record={"identity":item["Exchange"]+":"+item["Symbol"],"company":company,"day":str(now.date()),"observed":now.isoformat(),"mode":run.mode,
                    "phase":phase,"grade":grade,"reference":ref,"features":features,"coverage":cov,"rank_score":rank_score,
                    "common_score":number(row.get("Common Score /100")),"data_coverage":number(row.get("Data Coverage %")),
                    "missing":str(row.get("Missing Parameters","")),"research_review":str(row.get("Research Review","")),
                    "profile":str(row.get("Calibration Profile","BASELINE")),"window_rule":WINDOW_RULE,
                    "evidence":{"capture_version":SHADOW_VERSION,"source":str(row.get("Data Source")),"candle":candle.isoformat(),"research_scored_at":str(row.get("Research scored at")),
                                **({"exchange_tick":str(row.get("Last Tick Time")),"last_trade":str(row.get("Last Trade Time")),"receive_time":str(row.get("Receive Time"))} if phase=="LIVE" else {}),
                                **({"score_model":"V5_ABSOLUTE","technical_coverage":number(row.get("Technical Coverage %"))} if getattr(run,"simple_research",False) else {})}}
            if validate_shadow_record(record,None,run.mode,phase,grade,now):continue
            records.append(record);seen.add(company)
        n=0
        for cohort,key,seen,records in grouped.values():
            if not records:continue
            try:
                with self._db() as db:
                    db.executemany("INSERT INTO v44_calibration VALUES(?,?,?,?,?,NULL) ON CONFLICT DO NOTHING",
                        [(cohort,run.mode,r["identity"],r["day"],json.dumps(r,allow_nan=False)) for r in records])
                n+=len(records)
            except Exception:
                for r in records:seen.discard(r["company"])
                raise
        return n

    def resolve(self,mode,identity,bars,now,calendar,action="",actions=()):
        count=super().resolve(mode,identity,bars,now,calendar,action,actions)
        if "REVIEW" in str(action) or not hasattr(calendar,"session") or calendar(now):return count
        with self._db() as db:
            scopes=tuple(self.shadow_scopes.values())
            records=db.execute("SELECT scope,day,observation FROM v44_calibration WHERE scope IN (?,?,?,?) AND mode=? AND identity=? AND outcome IS NULL",(*scopes,mode,identity)).fetchall()
            for cohort,day,raw in records:
                try:
                    result=shadow_outcome(json.loads(raw),bars,now,calendar,mode,actions)
                    if result:
                        db.execute("UPDATE v44_calibration SET outcome=? WHERE scope=? AND mode=? AND identity=? AND day=? AND outcome IS NULL",(json.dumps(result,allow_nan=False),cohort,mode,identity,day));count+=1
                except (ValueError,TypeError,KeyError):continue
        return count

    def audit_history(self,mode,now):
        """One daily audit; only actually compatible V48 evidence may be migrated.
        V44/V45 fixed-horizon labels and post-market signals remain separate."""
        counts=Counter();reasons=Counter();shadow_groups={};invalid_signatures=[]
        with self._db() as db:
            raw=db.execute("SELECT scope,identity,day,observation,outcome FROM v44_calibration WHERE scope IN (?,?,?) AND mode=?",(self.legacy_scope,self.scope,self.confirmed_scope,mode)).fetchall()
            seen=set()
            legacy=[]
            for cohort,identity,day,o,v in raw:
                try:a=json.loads(o);r=json.loads(v) if v else None
                except (ValueError,TypeError):a={};r={}
                bad=validate_observation(a,mode,now,identity,day,cohort==self.confirmed_scope)
                if cohort==self.legacy_scope:
                    counts["legacy"]+=1
                    if bad:counts["legacy_excluded"]+=1;reasons.update(bad)
                    else:legacy.append((identity,day,a))
                    continue
                bad+=validate_result(a,r,now)
                if bad:
                    counts["invalid_current"]+=1;reasons.update(bad)
                    invalid_signatures.append(hashlib.sha256((str(cohort)+"|"+str(identity)+"|"+str(day)+"|"+str(sorted(bad))).encode()).hexdigest())
                else:
                    counts["valid_current"]+=1
                    if cohort==self.scope:seen.add((day,a["company"]))
            for identity,day,a in legacy:
                k=(day,a["company"])
                if k in seen:counts["duplicate_legacy"]+=1;continue
                # Do not carry a potentially incompatible old label across.
                a={**a,"evidence":{**a["evidence"],"migration":"Original compatible live evidence; outcome re-resolution required"}}
                db.execute("INSERT INTO v44_calibration VALUES(?,?,?,?,?,NULL) ON CONFLICT DO NOTHING",(self.scope,mode,identity,day,json.dumps(a,allow_nan=False)))
                seen.add(k);counts["migrated"]+=1
            signals=db.execute("SELECT phase,result FROM v41_signals WHERE scope=? AND mode=?",(self.signal_scope,mode)).fetchall()
            for phase,result in signals:
                counts["old_signals"]+=1
                if phase=="POST MARKET":counts["old_post_market_signals"]+=1
                if result:
                    try:counts["old_signal_"+str(json.loads(result).get("status","UNKNOWN")).lower().replace(" ","_")]+=1
                    except (ValueError,TypeError):counts["old_signal_malformed"]+=1
            for (phase,grade),cohort in self.shadow_scopes.items():
                rows=db.execute("SELECT identity,day,observation,outcome FROM v44_calibration WHERE scope=? AND mode=?",(cohort,mode)).fetchall()
                n=len(rows);resolved=0;valid=0;invalid=0;excluded=0;days=set();returns=[]
                for identity,day,o,v in rows:
                    try:
                        a=json.loads(o);r=json.loads(v) if v else None
                        bad=validate_shadow_record(a,r,mode,phase,grade,now,identity,day)
                    except (ValueError,TypeError,AttributeError):bad=["Malformed research JSON"]
                    if bad:
                        invalid+=1;reasons.update(bad);continue
                    valid+=1
                    if r and r.get("status")=="RESOLVED":
                        resolved+=1;returns.append(float(r["return_pct"]));days.add(day)
                    elif r and r.get("status")=="EXCLUDED":excluded+=1
                counts["shadow"]+=n;counts["shadow_resolved"]+=resolved;counts["shadow_invalid"]+=invalid
                # Small coincident samples are not reliable accuracy estimates.
                enough=resolved>=30 and len(days)>=10
                shadow_groups[phase+" "+grade]={"observed":n,"valid":valid,"invalid":invalid,"resolved":resolved,"excluded":excluded,"resolved_days":len(days),
                    "pending":valid-resolved-excluded,"mean_forward_return_pct":round(float(np.mean(returns)),3) if enough else None,
                    "positive_forward_pct":round(100*sum(x>0 for x in returns)/resolved,2) if enough else None}
            signature=hashlib.sha256("|".join(sorted(invalid_signatures)).encode()).hexdigest()
            audit={**counts,"rules":RULES,"checked":now.isoformat(),"exclusion_reasons":dict(reasons),"shadow_groups":shadow_groups,"invalid_signature":signature}
            db.execute(UPSERT,(AUDIT_KIND,self.scope+":"+mode,json.dumps(audit,allow_nan=False),now.isoformat()))
        return audit

    def review(self,run,now,warmed):
        # After market close, valid Zerodha price history is sufficient to
        # review prior outcomes. An external news/fundamental outage must not
        # freeze the durable observation archive.
        post=getattr(run,"is_post",False) and not run.open(now)
        if post and not warmed:
            with run.lock:
                warmed=bool(run.history) and all(t in run.history or t in run.history_errors for t in run.tokens)
        if post and warmed and getattr(self,"_early_audit_day",None)!=now.date():
            for mode in ("Intraday","Swing"):
                if self._audit_days.get(mode)!=now.date():
                    audit=self.audit_history(mode,now)
                    state=self.status(mode);state["history_audit"]=audit
                    self.cache.put(KIND,self.scope+":"+mode,json.dumps(state,allow_nan=False))
                    # update() performs the audit once again before first fitting
                    # if needed to reset a compromised incumbent.
                    self._audit_days[mode]=None
                    self._early_audit_day=now.date()
        return super().review(run,now,warmed)

    def update(self,mode,now):
        if self._audit_days.get(mode)!=now.date():
            audit=self.audit_history(mode,now);self._audit_days[mode]=now.date()
            prior=self.status(mode)
            # If historical data integrity is questionable, don't continue an
            # unverified incumbent. Keep all raw evidence and prior audit intact.
            if audit.get("invalid_current",0) and (prior.get("quality_audit_rules")!=RULES or prior.get("quality_audit_signature")!=audit.get("invalid_signature")):
                self.cache.put("calibration_pre_v49",self.scope+":"+mode,json.dumps(prior,allow_nan=False))
                prior={k:v for k,v in prior.items() if k not in ("candidate","effective_after","holdout_label_end","holdout_end","checked_day")}
                prior["incumbent"]=default_profile(mode)
                self.cache.put(KIND,self.scope+":"+mode,json.dumps(prior,allow_nan=False))
        else:
            val=self.cache.get(AUDIT_KIND,self.scope+":"+mode);audit=json.loads(val[0]) if val else {}
        state=super().update(mode,now)
        state["history_audit"]=audit;state["quality_audit_rules"]=RULES;state["quality_audit_signature"]=audit.get("invalid_signature")
        self.cache.put(KIND,self.scope+":"+mode,json.dumps(state,allow_nan=False))
        return state

    def monitor(self,mode,now):
        return super().monitor(mode,now)
