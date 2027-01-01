"""Read-only aggregate audit of user-exported MarketPilot CSVs and optional
private SQLite backup. Never include raw database, keys or rows in release."""
import argparse,collections,json,sqlite3
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from mp_v49_history import validate_shadow_record,validate_observation,validate_result

def report(path):
    f=pd.read_csv(path,low_memory=False)
    def counts(col):return {str(k):int(v) for k,v in f[col].fillna("UNAVAILABLE").value_counts().items()} if col in f else {}
    rank=f["Rank"].notna();fresh=f["Feed Status"].eq("LIVE")
    return {"report_time":str(f["Report IST"].dropna().iloc[0]),"mode":str(f.Mode.dropna().iloc[0]),"rows":len(f),
            "mapped":int(f["Mapping Status"].eq("MAPPED").sum()),"fresh_trades":int(fresh.sum()),"technical_ready":int(f["Technical /10"].notna().sum()),
            "ranked":int(rank.sum()),"ranked_without_fresh_trade":int((rank&~fresh).sum()),"fresh_ranked":int((rank&fresh).sum()),
            "mapping_errors":f.loc[f["Mapping Status"].ne("MAPPED"),"Constituent"].astype(str).tolist(),
            "fundamental_status":counts("Fundamental Status"),"news_status":counts("News Status"),"sector_status":counts("Sector Status"),
            "rec":counts("Recommendation"),"analysis_status":counts("Analysis Status"),"max_trade_age_s":float(f["Trade Age (s)"].max()),
            "missing_original_filing_update":int(f["Provider update time"].isna().sum()) if "Provider update time" in f else None,
            "news_alert_rows":int(f["News Alert"].notna().sum()) if "News Alert" in f else 0,
            "corporate_risk":counts("Current Event Risk"),"levels":counts("Level Status")}

def database(path,now):
    db=sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro",uri=True)
    groups=collections.Counter();errors=collections.Counter();bad=0
    for mode,identity,day,raw,result in db.execute("select mode,identity,day,observation,outcome from v44_calibration"):
        try:
            a=json.loads(raw);o=json.loads(result) if result else None
            phase=a.get("phase","UNKNOWN");grade=a.get("grade","LEGACY")
            status=(o or {}).get("status","PENDING")
            groups[(mode,phase,grade,status)]+=1
            issues=validate_shadow_record(a,o,mode,phase,grade,now,identity,day) if grade!="LEGACY" else validate_observation(a,mode,now,identity,day,False) or validate_result(a,o,now)
            if issues:bad+=1;errors.update(issues)
        except Exception:bad+=1;errors.update(["Malformed record"])
    signals=collections.Counter()
    for mode,phase,result in db.execute("select mode,phase,result from v41_signals"):
        try:status=(json.loads(result) if result else {}).get("status","PENDING")
        except Exception:status="MALFORMED"
        signals[(mode,phase,status)]+=1
    journal=db.execute("select count(*) from v44_news_journal").fetchone()[0]
    db.close()
    return {"observations":sum(groups.values()),"invalid":bad,"invalid_reasons":dict(errors),
            "research_cohorts":[{"mode":m,"phase":p,"grade":g,"status":s,"count":n} for (m,p,g,s),n in sorted(groups.items())],
            "signal_rows":[{"mode":m,"phase":p,"status":s,"count":n} for (m,p,s),n in sorted(signals.items())],"archived_news_rows":journal}

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("reports",nargs="+");parser.add_argument("--backup");parser.add_argument("--as-of")
    args=parser.parse_args();now=datetime.fromisoformat(args.as_of) if args.as_of else datetime.now(ZoneInfo("Asia/Kolkata"))
    out={"audit_as_of":now.isoformat(),"reports":[report(p) for p in args.reports]}
    if args.backup:out["backup_aggregate"]=database(args.backup,now)
    print(json.dumps(out,ensure_ascii=False,indent=2))
