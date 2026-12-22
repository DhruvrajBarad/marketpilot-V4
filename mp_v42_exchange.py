"""Best-effort automatic public exchange evidence. No bypassing access controls.
Source pages use undocumented public JSON/RSS contracts; fail closed on schema/access changes.
Network is in the source worker; evidence caches contain public data only.
"""
from __future__ import annotations
from datetime import timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit, urljoin
import io,json,os,re,time,xml.etree.ElementTree as ET
import pandas as pd
from mp_v41_filings import official_url, parse_xbrl, METRIC_KEYS
from mp_v41_research import number

NSE="https://www.nseindia.com"
NSE_MASTER="https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
NSE_FILINGS=NSE+"/api/integrated-filing-results"
NSE_ACTIONS=NSE+"/api/corporates-corporateActions"
NSE_NEWS=NSE+"/api/corporate-announcements"
BSE="https://api.bseindia.com/BseIndiaAPI/api"
BSE_MASTER=BSE+"/ListofScripData_new/w"
BSE_NEWS=BSE+"/AnnSubCategoryGetData/w"
BSE_RSS="https://www.bseindia.com/Data/XML/FinancialResultsFeed.aspx"
IST="Asia/Kolkata"
MAX_BYTES=8_000_000
def pick(row,*keys):
    norm={re.sub(r"[^a-z0-9]","",str(k).lower()):v for k,v in row.items()}
    for k in keys:
        v=norm.get(re.sub(r"[^a-z0-9]","",k.lower()))
        if v is not None and str(v).strip() not in ("","-","None","nan","NaT"):return str(v).strip()
    return ""
def stamp(value,now):
    # Only true date+time fields, never date-only or retrieval timestamp.
    try:
        if not re.search(r"\d{1,2}:\d{2}",str(value)):return None
        t=pd.Timestamp(value)
        if t.tzinfo is None:t=t.tz_localize(IST)
        return t.isoformat() if t<=pd.Timestamp(now) else None
    except (ValueError,TypeError,OverflowError):return None
def day(value):
    try:
        t=pd.Timestamp(value)
        if pd.isna(t):return None
        return t.date().isoformat()
    except (ValueError,TypeError,OverflowError):return None
def isin(value):
    v=str(value or "").strip().upper()
    return v if re.fullmatch(r"IN[A-Z0-9]{9}[0-9]",v) else ""
def code(value):
    v=str(value or "").strip()
    if re.fullmatch(r"\d{6}\.0",v):v=v[:-2]
    return v if re.fullmatch(r"\d{6}",v) else ""
def category(text):
    s=str(text).lower()
    for pattern,tag in [(r"\b(?:split|sub.division)\b","SPLIT"),(r"\bbonus\b","BONUS"),(r"\brights\b","RIGHTS"),(r"\bdemerger\b","DEMERGER"),(r"\bdividend\b","DIVIDEND"),(r"\b(?:financial results|quarterly results|integrated filing.financial)\b","RESULTS"),(r"\bboard meeting\b","BOARD MEETING"),(r"\bauditor.{0,25}resign","AUDITOR RESIGNATION"),(r"\b(?:default|fraud|penalty|suspension)\b","RISK KEYWORD REVIEW")]:
        if re.search(pattern,s):return tag
    return "ANNOUNCEMENT"
def normalize_financial(row,now):
    sym=pick(row,"symbol").upper()
    period=day(pick(row,"qe_Date","period_ended","periodEnd"))
    # A revised result becomes available at revision, not original publication.
    published=stamp(pick(row,"revised_Date","broadcast_Date","broadcast_dttm"),now)
    url=pick(row,"xbrl","xbrlFile")
    if not (sym and period and published and official_url(url) and urlsplit(url).path.lower().endswith(".xml")):return None
    if period>published[:10]:return None
    basis=pick(row,"consolidated","consNoncons").lower()
    standalone=bool(re.search(r"stand.?alone|non.?consolidated",basis))
    return {"exchange":"NSE","symbol":sym,"isin":isin(pick(row,"isin","isin_code")),
            "company_name":pick(row,"cmName","companyName"),"period":period,"basis":"QUARTERLY",
            "published_at":published,"source_url":url,"xbrl_url":url,"source_state":"AUTO NSE FILING INDEX",
            "consolidation":"STANDALONE" if standalone else "CONSOLIDATED" if "consolidated" in basis else "UNSPECIFIED"}
def normalize_event(row,now,exchange,action=False):
    sym=pick(row,"symbol").upper() if exchange=="NSE" else code(pick(row,"SCRIP_CD","scripcode","scrip_code"))
    subject=pick(row,"subject","purpose","desc","NEWS_SUB","HEADLINE","NEWSSUB")
    if not sym or not subject:return None
    ex=day(pick(row,"exDate","ex_date","Ex_date"))
    when=ex or day(pick(row,"recordDate","meetingDate"))
    published=stamp(pick(row,"an_dt","broadcast_Date","NEWS_DT","DT_TM","announcementDate","disseminationDateTime"),now)
    # Some corporate-action tables have ex-date only. Retain the event as observed
    # today, but do not forge original publication time or use as historical knowledge.
    if not published and not action:return None
    if not when and not published:return None
    attachment=pick(row,"attchmntFile","attachmentName","attachment")
    source=(NSE_ACTIONS if action else NSE_NEWS) if exchange=="NSE" else (BSE+"/CorporateAction/w" if action else BSE_NEWS)
    if official_url(attachment):source=attachment
    return {"exchange":exchange,"symbol":sym,"isin":isin(pick(row,"isin","isin_code")),
            "published_at":published or pd.Timestamp(now).isoformat(),"publication_known":bool(published),
            "event_date":when or published[:10],"event_date_basis":"EX-DATE" if ex else "RECORD/MEETING DATE" if when else "ANNOUNCEMENT DATE ONLY","source_url":source,"subject":subject[:500],
            "category":category(subject),"price_basis":"UNKNOWN","source_state":"AUTO EXCHANGE ACTION" if action else "AUTO EXCHANGE ANNOUNCEMENT"}
def parse_xml(raw):
    if b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():raise ValueError("External XML declarations prohibited")
    return ET.fromstring(raw)
def xml_headers(raw):
    root=parse_xml(raw);local=lambda e:e.tag.rsplit("}",1)[-1].lower()
    def distinct(names):
        vals={str(e.text or "").strip() for e in root.iter() if local(e) in names and e.text and str(e.text).strip() not in ("-","NA","N/A")}
        return next(iter(vals)) if len(vals)==1 else ""
    entity=distinct({"identifier"})
    sym=distinct({"symbol","nsesymbol","nsecode","nsecuritiesexchangeindialimitedsymbol","tradingsymbol"})
    bse=distinct({"bsecode","bsescripcode","scripcode","bselimitedscripcode"})
    ident=distinct({"isin","isinnumber","isinofsecurity"})
    company=distinct({"nameofcompany","nameofthecompany","nameoflistedentity","companyname"})
    period=day(distinct({"dateofendofreportingperiod","enddateofreportingperiod","reportingperiodenddate","quarterended","dateofendofperiod"}))
    if not period:
        dates=[day(e.text) for e in root.iter() if local(e)=="enddate"]
        period=max((d for d in dates if d),default=None)
    return entity,sym.upper(),code(bse),isin(ident),company,period
def parse_auto_facts(raw,meta):
    """Single entity; exchange listing association + matching embedded identifiers if present.
    No guessed INR scaling, dimensioned contexts, mixed or conflicting facts.
    """
    entity,sym,bse,ident,name,end=xml_headers(raw)
    if not entity or (end and meta.get("period") and end!=meta["period"]):return {}
    if meta["exchange"]=="NSE" and sym and sym!=meta["symbol"]:return {}
    if meta["exchange"]=="BSE" and bse!=meta["symbol"]:return {}
    if ident and meta.get("isin") and ident!=meta["isin"]:return {}
    if not (meta.get("period") or end):return {}
    facts=parse_xbrl(raw,meta.get("period") or end,entity,"QUARTERLY")
    # Annual facts from the same instance available only when exact annual duration matches.
    # Keep separate from quarterly results; no cross-duration mixing.
    if not facts:return {}
    return {**meta,**facts,"entity_id":entity,"period":meta.get("period") or end,
            "company_name":meta.get("company_name") or name,"isin":meta.get("isin") or ident,
            "source_state":"AUTO "+meta["exchange"]+" XBRL FACTS","facts_count":len(facts)}

class ExchangeSources:
    def __init__(self,cache,items,stop=None,fetch=None):
        self.cache=cache;self.items=items;self.stop=stop;self.fetch_override=fetch
        self.lock=RLock();self.io_lock=RLock();self.next_request=0.;self.blocked={};self.identity={};self.filings={};self.events={}
        self.state={};self.revision=0;self.loaded=False;self.per_bse_actions={}
    def _stopped(self):return bool(self.stop and self.stop.is_set())
    def _fetch(self,url,params=None,kind="json"):
        if not official_url(url):raise ValueError("Non-exchange URL refused")
        host=urlsplit(url).hostname
        if self.fetch_override:return self.fetch_override(url,params,kind)
        # Serialize public calls and stop for the host on access denial / rate limit.
        with self.io_lock:
            if self._stopped():raise RuntimeError("Stopped")
            if time.monotonic()<self.blocked.get(host,0):raise RuntimeError("Exchange access temporarily unavailable")
            time.sleep(max(0,self.next_request-time.monotonic()))
            self.next_request=time.monotonic()+.65
            import requests
            for attempt in range(3):
                if not official_url(url):raise ValueError("Redirect outside exchange refused")
                with requests.get(url,params=params,headers={"User-Agent":"MarketPilot/4.4 personal research","Accept":"application/json, text/xml, text/csv, */*"},timeout=(5,12),allow_redirects=False,stream=True) as r:
                    if r.status_code in (301,302,303,307,308):
                        url=urljoin(url,r.headers.get("Location",""));params=None
                        continue
                    if r.status_code in (401,403,429):
                        self.blocked[urlsplit(url).hostname]=time.monotonic()+3600
                        self.blocked[host]=time.monotonic()+3600
                    if r.status_code!=200:raise RuntimeError("Exchange response "+str(r.status_code))
                    raw=bytearray()
                    for chunk in r.iter_content(65536):
                        raw.extend(chunk)
                        if len(raw)>MAX_BYTES:raise ValueError("Exchange response too large")
                    break
            else:raise RuntimeError("Exchange redirect limit reached")
            return json.loads(raw) if kind=="json" else bytes(raw)
    def _cacheget(self,key):
        found=self.cache.get("exchange_v42",key) if self.cache else None
        try:return (json.loads(found[0]),pd.Timestamp(found[1])) if found else (None,None)
        except Exception:return None,None
    def _cacheput(self,key,value):
        if self.cache:
            self.cache.put("exchange_v42",key,json.dumps(value,ensure_ascii=True))
    def load(self):
        with self.lock:
            if self.loaded:return
            for key in ("identity","filings","events","state"):
                v,_=self._cacheget(key)
                if isinstance(v,dict):setattr(self,key,v)
            self.loaded=True
    def item_keys(self,item):
        keys=[item["Exchange"]+":"+item["Symbol"]]
        if item["Exchange"]=="BSE" and code(item.get("Exchange Code")):keys.append("BSE:"+code(item["Exchange Code"]))
        ident=isin(item.get("ISIN"))
        for k in list(keys):ident=ident or self.identity.get(k,"")
        if ident:keys.append(ident)
        return keys
    def _index(self,rows):
        out={}
        for r in rows:
            key=r["exchange"]+":"+r["symbol"]
            ident=isin(r.get("isin")) or self.identity.get(key,"")
            for k in [key]+([ident] if ident else []):out.setdefault(k,[]).append(r)
        return out
    def _merge(self,key,rows,now):
        with self.lock:
            old=getattr(self,key);merged={}
            for group in [*old.values(),rows]:
                for row in group:
                    d=day(row.get("period") or row.get("event_date"))
                    if not d or (pd.Timestamp(now).date()-pd.Timestamp(d).date()).days>550:continue
                    unique=(row["exchange"],row["symbol"],row.get("period"),row.get("event_date"),row.get("published_at") if row.get("publication_known",True) else "OBSERVED",row.get("source_url"),row.get("subject",""))
                    if unique not in merged or row.get("publication_known",True):merged[unique]=row
            index=self._index(list(merged.values()));setattr(self,key,index)
            self._cacheput(key,index)
    def _status(self,key,status,now):
        with self.lock:
            self.state[key]={"status":status,"checked":pd.Timestamp(now).isoformat()}
            self._cacheput("state",self.state)
    def _due(self,key,now,hours):
        last=self.state.get(key,{}).get("checked")
        return not last or pd.Timestamp(now)-pd.Timestamp(last)>=pd.Timedelta(hours=hours)
    def sync_identity(self):
        result={}
        try:
            frame=pd.read_csv(io.BytesIO(self._fetch(NSE_MASTER,kind="bytes")),dtype=str).fillna("")
            for row in frame.to_dict("records"):
                sym=pick(row,"SYMBOL");ident=isin(pick(row,"ISIN NUMBER","ISIN"))
                if sym and ident:result["NSE:"+sym.upper()]=ident
        except Exception:pass
        try:
            data=self._fetch(BSE_MASTER,{"Group":"","Scripcode":"","segment":"Equity","status":"Active","scripName":""})
            rows=data if isinstance(data,list) else data.get("Table",[])
            for row in rows:
                ident=isin(pick(row,"ISIN_NUMBER","ISIN","ISIN No")); sc=code(pick(row,"SCRIP_CD","Scripcode","Security Code"))
                sym=pick(row,"scrip_id","Security Id")
                if ident and sc:result["BSE:"+sc]=ident
                if ident and sym:result["BSE:"+sym.upper()]=ident
        except Exception:pass
        with self.lock:
            self.identity.update(result);self._cacheput("identity",self.identity)
        return len(result)
    def nse_filings(self,now):
        # Bulk quarterly listing, no per-company metadata calls; use bounded pages.
        rows=[];page=1;seen=set();complete=False
        # 550-day cold start, recent 21 days after a complete bootstrap.
        prior=self.state.get("NSE filings",{}).get("status","")
        initial="COMPLETE" not in prior and "INCREMENTAL" not in prior
        start=now-timedelta(days=550 if initial else 21)
        while page<=160 and not self._stopped():
            payload=self._fetch(NSE_FILINGS,{"index":"equities","period_ended":"all","type":"Integrated Filing- Financials","from_date":start.strftime("%d-%m-%Y"),"to_date":now.strftime("%d-%m-%Y"),"page":page,"size":100})
            if not isinstance(payload,dict) or not isinstance(payload.get("data"),list):raise ValueError("Unexpected NSE filing format")
            group=payload["data"];total=int(payload.get("totalCount",-1))
            marker=json.dumps(group[:1],sort_keys=True)
            if marker in seen and group:raise ValueError("Repeated NSE page")
            seen.add(marker)
            for r in group:
                n=normalize_financial(r,now)
                if n:rows.append(n)
            if not group or total>=0 and (page-1)*int(payload.get("size",100))+len(group)>=total:
                complete=True;break
            page+=1
        return rows,("COMPLETE" if initial else "INCREMENTAL") if complete else "PARTIAL PAGE LIMIT"
    def nse_events(self,now):
        rows=[]
        # Action lists do not always contain announcement timestamps: retain observed-at label.
        for url,action,days in ((NSE_ACTIONS,True,450),(NSE_NEWS,False,30)):
            data=self._fetch(url,{"index":"equities","from_date":(now-timedelta(days=days)).strftime("%d-%m-%Y"),"to_date":(now+timedelta(days=7 if action else 0)).strftime("%d-%m-%Y")})
            if not isinstance(data,list):raise ValueError("Unexpected NSE event format")
            rows.extend(r for row in data if (r:=normalize_event(row,now,"NSE",action)))
        return rows
    def bse_rss(self,now):
        raw=self._fetch(BSE_RSS,kind="bytes");root=parse_xml(raw);out=[]
        # RSS is a latest snapshot, not historical archive.
        for e in root.findall(".//item")[:100]:
            if self._stopped():break
            title=e.findtext("title") or "";url=(e.findtext("link") or "").strip()
            if not official_url(url) or "IFIndas" not in url:continue
            pub=stamp(e.findtext("pubDate"),now)
            if not pub:continue
            xml=re.sub(r"\.html(?=$|\?)",".xml",url,flags=re.I)
            if not urlsplit(xml).path.lower().endswith(".xml"):continue
            # Only linked exchange XML; validate code in actual document.
            try:
                cached,_=self._cacheget("xbrl:"+xml)
                if cached and cached.get("facts_count"):
                    out.append(cached);continue
                blob=self._fetch(xml,kind="bytes")
                entity,sym,sc,ident,company,period=xml_headers(blob)
                if not sc or not period or period>pub[:10]:continue
                item={"exchange":"BSE","symbol":sc,"isin":ident,"period":period,"basis":"QUARTERLY",
                      "published_at":pub,"source_url":xml,"xbrl_url":xml,"company_name":company or title}
                facts=parse_auto_facts(blob,item)
                if facts:out.append(facts);self._cacheput("xbrl:"+xml,facts)
            except Exception:continue
        return out
    def bse_actions(self,item,now):
        sc=code(item.get("Exchange Code")) or code(item.get("Symbol"))
        if item["Exchange"]!="BSE" or not sc:return []
        key="bse-actions:"+sc
        cached,saved=self._cacheget(key)
        if saved is not None and pd.Timestamp(now)-saved<pd.Timedelta(hours=6):
            with self.lock:self.per_bse_actions[sc]=cached or []
            return cached or []
        try:
            payload=self._fetch(BSE+"/CorporateAction/w",{"scripcode":sc})
            group=payload if isinstance(payload,list) else payload.get("Table",[])
            if not isinstance(group,list):raise ValueError("Unexpected BSE action format")
            out=[]
            for row in group:
                event=normalize_event({**row,"SCRIP_CD":sc},now,"BSE",True)
                if event:out.append(event)
            self._cacheput(key,out)
            with self.lock:self.per_bse_actions[sc]=out
            return out
        except Exception:
            # Retain last successful cache without claiming fresh data.
            self._cacheput(key,cached or [])
            with self.lock:self.per_bse_actions[sc]=cached or []
            return cached or []
    def bse_events(self,now):
        rows=[]
        # Public results/announcements table, recent time windows and bounded paging.
        for offset in (0,7):
            fromday=(now-timedelta(days=offset+6)).strftime("%Y%m%d");today=(now-timedelta(days=offset)).strftime("%Y%m%d")
            for page in range(1,21):
                if self._stopped():return rows
                data=self._fetch(BSE_NEWS,{"pageno":page,"strCat":"All","strPrevDate":fromday,"strScrip":"","strSearch":"P","strToDate":today,"strType":"C","subcategory":"-1"})
                if not isinstance(data,dict) or not isinstance(data.get("Table"),list):raise ValueError("Unexpected BSE announcements format")
                group=data["Table"]
                rows.extend(r for row in group if (r:=normalize_event(row,now,"BSE")))
                total=number((data.get("Table1") or [{}])[0].get("ROWCNT"))
                if not group or total is not None and page*len(group)>=total:break
        return rows
    def refresh(self,now):
        self.load()
        if os.getenv("MP_AUTO_EXCHANGE","1")=="0":return False
        updated=False
        tasks=[("Identity",24,lambda:(self.sync_identity(),"IDENTITY REFRESH"),None),
               ("NSE filings",6,lambda:self.nse_filings(now),"filings"),
               ("NSE events",1,lambda:(self.nse_events(now),"RECENT WINDOW"),"events"),
               ("BSE RSS",6,lambda:(self.bse_rss(now),"LATEST RSS ONLY"),"filings"),
               ("BSE announcements",1,lambda:(self.bse_events(now),"RECENT BOUNDED WINDOW"),"events")]
        for label,hours,fn,key in tasks:
            if self._stopped():break
            if not self._due(label,now,hours):continue
            try:
                rows,state=fn()
                if key:self._merge(key,rows,now)
                self._status(label,state+" / "+str(len(rows) if key else rows),now);updated=True
            except Exception as exc:
                self._status(label,"UNAVAILABLE / cached evidence only ("+type(exc).__name__+")",now)
        if updated:
            with self.lock:self.revision+=1
        return updated
    def matching(self,kind,item,now):
        # Cached public exchange rows only; no I/O in technical loop.
        self.load()
        with self.lock:
            index=self.filings if kind=="financial_filings" else self.events
            seen={}
            for k in self.item_keys(item):
                for r in index.get(k,[]):
                    if pd.Timestamp(r["published_at"])<=pd.Timestamp(now):
                        seen[(r.get("source_url"),r.get("period"),r.get("event_date"),r.get("subject"),r.get("published_at"))]=r
            rows=list(seen.values())
            if kind!="financial_filings" and item["Exchange"]=="BSE":
                sc=code(item.get("Exchange Code")) or code(item.get("Symbol"))
                rows+=[r for r in self.per_bse_actions.get(sc,[]) if pd.Timestamp(r["published_at"])<=pd.Timestamp(now)]
        return rows
    def facts(self,row):
        if row.get("facts_count"):return row
        url=row.get("xbrl_url")
        if not url:return {}
        value,saved=self._cacheget("xbrl:"+url)
        if value and isinstance(value,dict):return {**row,**{k:v for k,v in value.items() if k in METRIC_KEYS or k in {"facts_count","entity_id","source_state"}}}
        if saved is not None and pd.Timestamp.now(tz="UTC")-saved<pd.Timedelta(hours=1):return {}
        try:
            result=parse_auto_facts(self._fetch(url,kind="bytes"),row)
            self._cacheput("xbrl:"+url,result)
            return result
        except Exception:
            self._cacheput("xbrl:"+url,{})
            return {}
