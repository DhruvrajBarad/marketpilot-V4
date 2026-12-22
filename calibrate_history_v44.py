"""Offline shadow evaluation of authentic, supplied point-in-time observations.
Does not activate or write an app profile. See V44_NEWS_CALIBRATION_GU.md.
"""
import argparse,json,re,hashlib,os
from pathlib import Path
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
import pandas as pd
from mp_v44_calibration import evaluate,next_result
from mp_v4_auto_analysis import clean_history
from mp_v4_session import TradingCalendar
from official_sources import parse_calendar

def observation(line,mode):
    r=json.loads(line)
    if r.get("mode")!=mode:return None
    obs=pd.Timestamp(r["observed"])
    if pd.isna(obs) or obs.tzinfo is None:raise ValueError("Timezone required")
    obs=obs.tz_convert("Asia/Kolkata")
    if not re.fullmatch(r"(NSE|BSE):[A-Za-z0-9_.&-]{1,60}",str(r["identity"])):raise ValueError("Invalid listing")
    if r.get("eligible") is not True or r.get("corporate_action_review") is not False or not str(r.get("source") or "").strip():raise ValueError("Eligibility / provenance required")
    for k in ("Technical","Fundamental","Sector","News","Risk"):
        asof=pd.Timestamp(r["feature_asof"][k])
        if pd.isna(asof) or asof.tzinfo is None or asof>obs:raise ValueError("Future / unverified feature timestamp")
    if len(r["features"])!=4 or len(r["coverage"])!=4 or not all(0<=float(x)<=10 for x in r["features"]) or not all(0<float(x)<=1 for x in r["coverage"]):raise ValueError("Invalid factors")
    if not 0<=float(r["spread"])<=10000 or not -100<=float(r["gap"])<=100 or not 0<=float(r["confidence_extra"])<=25 or float(r["reference"])<=0:raise ValueError("Invalid risk values")
    return {**r,"features":[float(x) for x in r["features"]],"coverage":[float(x) for x in r["coverage"]],"confidence_extra":float(r["confidence_extra"]),"gap":float(r["gap"]),"spread":float(r["spread"]),"reference":float(r["reference"]),"day":obs.date().isoformat(),"observed":obs.isoformat()}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode",choices=["Swing","Intraday"],required=True)
    p.add_argument("--observations",required=True);p.add_argument("--candles",required=True);p.add_argument("--calendar",required=True);p.add_argument("--out",default="historical_shadow_v44.json")
    p.add_argument("--persist-shadow",action="store_true",help="Save validated supplied observations and results to the configured V4.5 research store; never activate them.")
    a=p.parse_args();overrides=parse_calendar(Path(a.calendar).read_bytes())
    if not overrides:raise SystemExit("Explicit complete session calendar required")
    dates=sorted(overrides)
    if (dates[-1]-dates[0]).days+1!=len(dates):raise SystemExit("Calendar must include all open/closed dates in the dataset")
    cal=TradingCalendar(overrides,library=False)
    now=datetime.now(ZoneInfo("Asia/Kolkata"));records=[];excluded=0;cache={}
    with open(a.observations,encoding="utf-8") as f:
        for line in f:
            if not line.strip():continue
            try:
                r=observation(line,a.mode)
                if r is None:continue
                day=pd.Timestamp(r["day"]).date()
                if day<dates[0] or day+timedelta(days=45)>dates[-1] or pd.Timestamp(r["observed"])>=pd.Timestamp(now):raise ValueError("Outside validated calendar")
                ident=r["identity"]
                if ident not in cache:
                    raw=pd.read_csv(Path(a.candles)/(ident.replace(":","_")+".csv"))
                    stamp=pd.to_datetime(raw.pop("Datetime"),utc=True,errors="raise").dt.tz_convert("Asia/Kolkata")
                    raw.index=pd.DatetimeIndex(stamp);cache[ident]=clean_history(raw)
                outcome=next_result(r,cache[ident],now,cal,a.mode)
                if outcome and outcome.get("status")=="RESOLVED":records.append({**json.loads(line),**r,**outcome})
                else:excluded+=1
            except (KeyError,ValueError,TypeError,OSError,OverflowError):excluded+=1
    result=evaluate(records,a.mode)
    result.update({"source":"USER-SUPPLIED HISTORICAL SNAPSHOTS / NOT INDEPENDENTLY VERIFIED","activation":"DISABLED / OFFLINE SHADOW ONLY","excluded":excluded})
    Path(a.out).write_text(json.dumps(result,indent=2),encoding="utf-8")
    if a.persist_shadow:
        from dotenv import load_dotenv
        from mp_v4_disk_cache import DiskCache,scope
        from mp_v45_storage import UPSERT
        load_dotenv()
        key=os.getenv("KITE_API_KEY","")
        if not key:raise SystemExit("KITE_API_KEY is needed to scope the private import (set in private environment).")
        cache=DiskCache(os.getenv("MP_CACHE_DIR") or "data/runtime_cache",os.getenv("MP_DATABASE_URL",""))
        if os.getenv("MP_REQUIRE_DURABLE_STORAGE")=="1" and not (cache.remote or os.getenv("MP_CACHE_PERSISTENT")=="1"):raise SystemExit("Durable storage required.")
        cache.check()
        # Preserve only the fields required for research; supplied source evidence
        # remains explicitly unverified and isolated from the live collector.
        fields=("identity","company","mode","day","observed","features","coverage","confidence_extra","gap","spread","reference","feature_asof","source","end","return_pct","status")
        kept=[{k:r[k] for k in fields if k in r} for r in records]
        digest=hashlib.sha256(json.dumps(kept,sort_keys=True,allow_nan=False,default=str).encode()).hexdigest()
        owner=scope(key)+":"+a.mode;dataset=owner+":"+digest
        stamp=now.isoformat()
        result.update({"dataset_id":digest,"imported_resolved":len(kept)})
        # One transaction. Separate namespace: imported data cannot overwrite live weightage state.
        with cache._db() as db:
            for i in range(0,len(kept),250):
                db.execute(UPSERT,("pit_shadow_records_v45",dataset+":"+str(i),json.dumps(kept[i:i+250],allow_nan=False,default=str),stamp))
            db.execute(UPSERT,("pit_shadow_v45",dataset,json.dumps(result),stamp))
            db.execute(UPSERT,("pit_shadow_v45_latest",owner,json.dumps(result),stamp))
        Path(a.out).write_text(json.dumps(result,indent=2),encoding="utf-8")
    print(a.out)
if __name__=="__main__":main()
