"""Optional source adapters. User-supplied official CSV manifests are not independently verified."""
from __future__ import annotations
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit
import io,json,os,re,time,xml.etree.ElementTree as ET
import pandas as pd
from mp_v41_research import number
ROOT=Path(__file__).resolve().parent/"data"
LOCK=RLock()
HOSTS={"nseindia.com","nseindia.in","bseindia.com"}
def official_url(url):
    try:
        p=urlsplit(str(url))
        return p.scheme=="https" and not p.username and not p.password and p.port in (None,443) and any(p.hostname==d or (p.hostname or "").endswith("."+d) for d in HOSTS)
    except ValueError:return False
def get_bytes(url,limit=8_000_000):
    if not official_url(url):raise ValueError("Official NSE/BSE HTTPS URL required")
    import requests
    with requests.get(url,timeout=(5,15),headers={"User-Agent":"MarketPilot/4.1"},stream=True,allow_redirects=False) as response:
        response.raise_for_status()
        if response.status_code!=200:raise ValueError("Official source unavailable")
        result=bytearray()
        for chunk in response.iter_content(65536):
            result.extend(chunk)
            if len(result)>limit:raise ValueError("Source too large")
    return bytes(result)
_CACHE={}
def load_dataset(kind,now,root=ROOT):
    """Refresh each bulk source at most every 15m, preserve explicit source state."""
    path=root/(kind+".csv")
    url=os.getenv("MP_"+kind.upper()+"_CSV_URL","").strip()
    key=(str(path),url)
    with LOCK:
        old=_CACHE.get(key)
        if old and time.monotonic()-old[0]<900:return old[1],old[2]
        try:
            raw=get_bytes(url) if url else path.read_bytes()
            if len(raw)>8_000_000:raise ValueError("Source too large")
            df=pd.read_csv(io.BytesIO(raw),dtype=str).fillna("")
            required={"exchange","symbol","published_at","source_url"}
            if not required.issubset(df.columns):raise ValueError("Normalized manifest columns required")
            rows=[]
            for row in df.to_dict("records"):
                if not official_url(row["source_url"]):continue
                try:
                    d=pd.Timestamp(row["published_at"])
                    if d.tzinfo is None or d>pd.Timestamp(now):continue
                except (ValueError,TypeError):continue
                row["published_at"]=d.isoformat()
                row["source_state"]="OFFICIAL URL MANIFEST" if url else "USER IMPORT / OFFICIAL URL"
                rows.append(row)
            state="CONFIGURED SOURCE" if url else "LOCAL IMPORT"
        except Exception:
            rows=[];state="SOURCE UNAVAILABLE / NOT CONFIGURED"
        # Pre-index identity: exact ISIN preferred; otherwise exchange: symbol.
        index={}
        for row in rows:
            identities={str(row["exchange"]).upper()+":"+str(row["symbol"]).strip().upper()}
            isin=str(row.get("isin","")).strip().upper()
            if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]",isin):identities.add(isin)
            for identity in identities:index.setdefault(identity,[]).append(row)
        _CACHE[key]=(time.monotonic(),index,state)
        return index,state
def company_id(item):
    isin=str(item.get("ISIN") or "").upper()
    return isin if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]",isin) else item["Exchange"]+":"+item["Symbol"]
def rows_for(kind,item,now):
    index,state=load_dataset(kind,now)
    key=company_id(item); rows=index.get(key) or index.get(item["Exchange"]+":"+item["Symbol"],[])
    return [r for r in rows if pd.Timestamp(r["published_at"])<=pd.Timestamp(now)],state

def parse_xbrl(xml,period,entity_id,basis="ANNUAL"):
    """Conservative extraction: exact entity/period, no dimensioned context or ambiguous fact.
    Only INR monetary facts with scale already expressed in base units.
    """
    if b"<!DOCTYPE" in xml.upper() or b"<!ENTITY" in xml.upper():raise ValueError("DTD prohibited")
    root=ET.fromstring(xml); local=lambda tag:tag.rsplit("}",1)[-1]
    contexts={};units={}
    end=pd.Timestamp(period).date()
    for e in root.iter():
        if local(e.tag)=="unit":
            measures=[(x.text or "").split(":")[-1].upper() for x in e.iter() if local(x.tag)=="measure"]
            units[e.get("id")]=measures
        if local(e.tag)=="context":
            fields={local(x.tag):(x.text or "") for x in e.iter()}
            if any(local(x.tag) in {"segment","scenario","explicitMember","typedMember"} for x in e.iter()):continue
            if fields.get("identifier","").strip()!=entity_id:continue
            try:
                if fields.get("instant") and pd.Timestamp(fields["instant"]).date()==end:contexts[e.get("id")]="instant"
                elif pd.Timestamp(fields.get("endDate")).date()==end:
                    duration=(end-pd.Timestamp(fields["startDate"]).date()).days+1
                    if (350<=duration<=380 and basis=="ANNUAL") or (65<=duration<=120 and basis=="QUARTERLY"):contexts[e.get("id")]="duration"
            except (ValueError,TypeError,KeyError):continue
    tags={"roe":(),"ebit":("profitbeforeinterestandtax","operatingprofit","operatingincome"),
          "revenue":("revenuefromoperations","revenue","totalrevenuefromoperations","revenuefromoperationsnet"),"net_income":("profitloss","profitlossfortheperiod","profitlossforperiod","profitlossfortheperiodfromcontinuingoperations"),
          "equity":("totalequity","equityattributabletoownersofparent"),"debt":("totalborrowings","borrowings","totaldebt"),
          "cash":("cashandcashequivalents",),"assets":("assets","totalassets"),
          "operating_cashflow":("netcashflowsfromusedinoperatingactivities","netcashfromoperatingactivities")}
    out={}
    for metric,allowed in tags.items():
        kind="instant" if metric in {"equity","debt","cash","assets"} else "duration"
        values={number(x.text) for x in root.iter() if local(x.tag).lower() in allowed and contexts.get(x.get("contextRef"))==kind and units.get(x.get("unitRef"))==["INR"] and not x.get("scale")}
        values.discard(None)
        if len(values)==1:out[metric]=values.pop()
    return out
@lru_cache(maxsize=256)
def _xbrl(url,period,entity,basis):
    try:return parse_xbrl(get_bytes(url),period,entity,basis)
    except Exception:return {}
METRIC_KEYS=("roe","roce","profit_margin","revenue_growth_yoy","profit_growth_yoy","debt_equity","current_ratio","interest_coverage","free_cash_flow","operating_cashflow","revenue","net_income","ebit","equity","debt","cash","assets","eps_ttm","book_value_per_share","promoter_pct","pledged_pct","institutional_pct","gnpa_pct","nnpa_pct","nim_pct","capital_adequacy_pct","piotroski_score")
def extract_facts(r):
    r=r.copy()
    facts={k:number(r.get(k)) for k in METRIC_KEYS}
    if not r.get("facts_count") and r.get("entity_id") and r.get("xbrl_url") and official_url(r["xbrl_url"]):
        parsed=_xbrl(r["xbrl_url"],r["period"],r["entity_id"],r["basis"].upper())
        for k,v in parsed.items():
            if facts.get(k) is None:facts[k]=v
        if parsed:r["source_state"]="XBRL FACTS FETCHED / MANIFEST TIMESTAMP"
    return {**r,**facts}
def financial_record(item,now,auto=None):
    rows,state=rows_for("financial_filings",item,now)
    if auto:
        automatic=auto.matching("financial_filings",item,now)
        automatic=sorted(automatic,key=lambda x:(x.get("period",""),x.get("published_at","")),reverse=True)
        # Prefer one consistent reporting scope; avoid combining different consolidated/standalone series.
        consolidated=[r for r in automatic if r.get("consolidation")=="CONSOLIDATED"]
        if consolidated:automatic=consolidated
        elif automatic:
            scope=automatic[0].get("consolidation","UNSPECIFIED")
            automatic=[r for r in automatic if r.get("consolidation","UNSPECIFIED")==scope]
        # Do not mix dual-exchange revisions or reporting scope in quarterly aggregation.
        if automatic:
            chosen=automatic[0]["exchange"]
            automatic=[r for r in automatic if r["exchange"]==chosen]
        by_period={}
        for r in automatic:
            by_period.setdefault(r.get("period"),r)
        # Limit XBRL downloads to the five latest quarterly periods.
        for r in list(by_period.values())[:5]:
            parsed=auto.facts(r)
            if parsed:rows.append(parsed)
        if automatic:state="AUTO EXCHANGE + LOCAL EVIDENCE"

    valid=[]
    for r in rows:
        try:
            period=pd.Timestamp(r["period"]).date()
            if period>now.date() or (now.date()-period).days>550 or period>pd.Timestamp(r["published_at"]).date():continue
            if r.get("basis","").upper() not in {"TTM","ANNUAL","QUARTERLY"}:continue
        except (KeyError,ValueError,TypeError):continue
        valid.append(r)
    if not valid:return None,state
    explicit=[r for r in valid if r["basis"].upper() in {"ANNUAL","TTM"} and (r["basis"].upper()!="TTM" or (now.date()-pd.Timestamp(r["period"]).date()).days<=240)]
    latest=max(explicit,key=lambda x:(pd.Timestamp(x["period"]),pd.Timestamp(x["published_at"])),default=None)
    q={}
    for r in sorted((x for x in valid if x["basis"].upper()=="QUARTERLY"),key=lambda x:pd.Timestamp(x["published_at"])):
        q[pd.Timestamp(r["period"]).date()]=r
    dates=sorted(q,reverse=True)
    if len(dates)>=4 and all(65<=(dates[i]-dates[i+1]).days<=120 for i in range(3)) and (now.date()-dates[0]).days<=240 and (latest is None or pd.Timestamp(latest["period"]).date()<dates[0]):
        records=[extract_facts(q[d]) for d in dates[:4]]
        r=records[0].copy();r["basis"]="TTM";r["published_at"]=max(x["published_at"] for x in records)
        for metric in ("revenue","net_income","ebit","operating_cashflow","free_cash_flow"):
            vals=[x.get(metric) for x in records]
            r[metric]=sum(vals) if all(v is not None for v in vals) else None
        # Ratios declared for a quarter are not annualized by guessing.
        r["roe"]=r["roce"]=r["profit_margin"]=r["eps_ttm"]=None
        if len(dates)>=5 and 350<=(dates[0]-dates[4]).days<=380:
            prior=extract_facts(q[dates[4]])
            for field,key in (("revenue","revenue_growth_yoy"),("net_income","profit_growth_yoy")):
                a,b=records[0].get(field),prior.get(field)
                r[key]=a/b-1 if a is not None and b is not None and b>0 else None
    elif latest:r=extract_facts(latest)
    elif dates:
        # One/recent quarters are useful for limited facts, not annual ratios.
        r=extract_facts(q[dates[0]])
        for field in ("roe","roce","eps_ttm","piotroski_score"):r[field]=None
        if len(dates)>=2 and 65<=(dates[0]-dates[1]).days<=120:
            prior=extract_facts(q[dates[1]])
            for field,key in (("revenue","revenue_growth_qoq"),("net_income","profit_growth_qoq")):
                a,b=r.get(field),prior.get(field)
                r[key]=a/b-1 if a is not None and b is not None and b>0 else None
    else:return None,state
    e,d,c=r.get("equity"),r.get("debt"),r.get("cash")
    if r.get("basis")!="QUARTERLY" and r.get("roe") is None and e and e>0 and r.get("net_income") is not None:r["roe"]=r["net_income"]/e
    if r.get("basis")!="QUARTERLY" and r.get("roce") is None and None not in (d,e,c,r.get("ebit")) and e+d-c>0:r["roce"]=r["ebit"]/(e+d-c)
    if r.get("profit_margin") is None and r.get("revenue") and r["revenue"]>0 and r.get("net_income") is not None:r["profit_margin"]=r["net_income"]/r["revenue"]
    return r,state
def event_assessment(item,now,auto=None):
    rows,state=rows_for("corporate_events",item,now)
    if auto:
        # Announcement / ex-date evidence; no assumption of completeness on empty response.
        automatic=auto.matching("corporate_events",item,now)
        if automatic:rows=rows+automatic;state="AUTO EXCHANGE + LOCAL EVIDENCE"

    actions=[];risks=[];relevant=[]
    if state.startswith("SOURCE UNAVAILABLE") or not rows:return {"Event Risk":"UNAVAILABLE","Event Evidence":state+"; no matching event records", "Corporate Action Status":"UNAVAILABLE"},[]
    for r in rows:
        cat=r.get("category","").strip().upper()
        try:
            d=pd.Timestamp(r.get("event_date") or r["published_at"]).date()
            delta=(d-now.date()).days
        except (ValueError,TypeError):continue
        if -14<=delta<=7:relevant.append(r)
        if cat in {"SPLIT","BONUS","RIGHTS","DIVIDEND","DEMERGER"}:
            actions.append(r)
            if -5<=delta<=5:risks.append("CORPORATE ACTION REVIEW")
            elif cat in {"SPLIT","BONUS","RIGHTS","DEMERGER"} and -420<=delta<0 and r.get("event_date_basis")=="EX-DATE" and r.get("price_basis")=="UNKNOWN":risks.append("HISTORICAL CORPORATE ACTION REVIEW")
        if cat in {"FRAUD","DEFAULT","REGULATORY","AUDITOR RESIGNATION","SUSPENSION","RISK KEYWORD REVIEW"} and -30<=delta<=7:risks.append("MATERIAL RISK REVIEW")
        if cat in {"RESULTS","BOARD MEETING","GUIDANCE"} and 0<=delta<=2:risks.append("UPCOMING EVENT")
    risk="; ".join(sorted(set(risks))) if risks else "NO FLAG IN AVAILABLE EVIDENCE"
    return {"Event Risk":risk,"Event Evidence":state+"; "+str(len(relevant))+" relevant records",
            "Corporate Action Status":"REVIEW" if "CORPORATE ACTION REVIEW" in risks else "NO RECENT ACTION IN SOURCE"},relevant

def adjusted_history(frame,item,now,auto=None):
    """Adjust only explicit UNADJUSTED series + documented factor; never guess broker adjustment."""
    rows,state=rows_for("corporate_events",item,now)
    if auto:
        automatic=auto.matching("corporate_events",item,now)
        # Explicit imported price-basis overrides matching auto-discovered action.
        manual={(r.get("category"),r.get("event_date")) for r in rows if r.get("price_basis") in {"ADJUSTED","UNADJUSTED"}}
        rows=rows+[r for r in automatic if (r.get("category"),r.get("event_date")) not in manual]
        if automatic:state="AUTO EXCHANGE + LOCAL EVIDENCE"
    status="UNVERIFIED PRICE BASIS" if state.startswith("SOURCE UNAVAILABLE") or not rows else "NO DOCUMENTED ACTION IN RANGE"
    if frame.empty:return frame,status
    result=frame.copy()
    result[["Open","High","Low","Close","Volume"]]=result[["Open","High","Low","Close","Volume"]].astype(float)
    maxdate=result.index[-1].date()
    seen={}
    for r in rows:
        if r.get("category","").upper() not in {"SPLIT","BONUS","RIGHTS","DEMERGER","DIVIDEND"}:continue
        if r.get("event_date_basis") and r["event_date_basis"]!="EX-DATE":continue
        try:d=pd.Timestamp(r["event_date"]).date()
        except (ValueError,TypeError,KeyError):continue
        if not result.index[0].date()<d<=maxdate:continue
        factor=number(r.get("price_factor"));basis=r.get("price_basis","").upper()
        if d in seen and seen[d]!=(factor,basis):return frame,"CONFLICTING ACTION FACTS — REVIEW"
        if d in seen:continue
        seen[d]=(factor,basis)
        if basis=="ADJUSTED":status="DOCUMENTED ADJUSTED";continue
        if basis!="UNADJUSTED" or not factor or factor<=0:
            # Old cash-dividend ex-dates do not imply a split factor. Flag basis
            # separately; recent action risk is gated by event_assessment.
            if r.get("category","").upper()=="DIVIDEND" and (now.date()-d).days>5:
                status="HISTORICAL DIVIDEND BASIS UNVERIFIED";continue
            return frame,"ACTION PRICE BASIS UNVERIFIED — REVIEW"
        prior=result.index.date<d
        result.loc[prior,["Open","High","Low","Close"]]*=factor
        if r.get("category","").upper() in {"SPLIT","BONUS"}:result.loc[prior,"Volume"]/=factor
        status="DOCUMENTED FACTOR ADJUSTMENT"
    return result,status
