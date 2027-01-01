"""Durable news journal and bounded archive catch-up. No arbitrary URLs or scraping bypass."""
import hashlib,json,re,sqlite3,time,xml.etree.ElementTree as ET
from urllib.parse import quote_plus,urlsplit
from email.utils import parsedate_to_datetime
from datetime import timedelta
from threading import RLock
import pandas as pd
from mp_v4_disk_cache import scope
from mp_v42_exchange import NSE_NEWS,BSE_NEWS,normalize_event
from mp_v41_research import number

def google(query):
    return "https://news.google.com/rss/search?q="+quote_plus(query)+"&hl=en-IN&gl=IN&ceid=IN:en"
FEEDS={
 "Google News – India markets":google("India stock market NSE BSE companies earnings order contract when:1d"),
 "Google News – Moneycontrol":google("site:moneycontrol.com India stocks companies markets when:1d"),
 "Google News – other financial publishers":google("India stocks markets site:livemint.com OR site:cnbctv18.com when:1d"),
 "Economic Times Markets":"https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
 "Business Standard Markets":"https://www.business-standard.com/rss/markets-106.rss",
}
# Safe static provider URLs only, redirects not followed.
HOSTS={"news.google.com","economictimes.indiatimes.com","www.business-standard.com"}
def parse_rss(raw,now,provider):
    if len(raw)>2_000_000 or b"<!DOCTYPE" in raw.upper() or b"<!ENTITY" in raw.upper():raise ValueError("Unsafe RSS")
    root=ET.fromstring(raw)
    if root.tag.rsplit("}",1)[-1].lower()!="rss":raise ValueError("RSS feed unavailable")
    rows=[]
    for item in root.findall(".//item")[:200]:
        title=(item.findtext("title") or "").strip()
        url=(item.findtext("link") or "").strip()
        try:
            pub=pd.Timestamp(parsedate_to_datetime(item.findtext("pubDate") or ""))
            if pub.tzinfo is None or pub>pd.Timestamp(now):continue
            if not title or urlsplit(url).scheme not in ("https","http"):continue
        except (ValueError,TypeError,OverflowError):continue
        source=(item.findtext("source") or provider).strip()
        desc=re.sub(r"<[^>]+>"," ",item.findtext("description") or "")
        rows.append({"title":title[:350],"link":url[:1000],"published_at":pub.isoformat(),"source":source[:120],"snippet":desc[:500],"provider":provider})
    return rows

def fetch_feed(url,now,provider):
    if urlsplit(url).scheme!="https" or urlsplit(url).hostname not in HOSTS:raise ValueError("Unsupported feed")
    import requests
    with requests.get(url,headers={"User-Agent":"MarketPilot/4.4 personal RSS research"},timeout=(4,8),allow_redirects=False,stream=True) as r:
        if r.status_code!=200:raise RuntimeError("RSS unavailable "+str(r.status_code))
        raw=bytearray()
        for chunk in r.iter_content(65536):
            raw.extend(chunk)
            if len(raw)>2_000_000:raise ValueError("RSS response too large")
        return parse_rss(bytes(raw),now,provider)

def norm(value):return " ".join(re.findall(r"[a-z0-9]+",str(value).lower()))
AMBIGUOUS={"india","indian","limited","ltd","power","energy","bank","banks","gold","idea","markets","market","stock","stocks","capital","finance","financial","global","united","national","international","industries","group","company","steel","cement","green","life","health","media"}
def build_aliases(items):
    names={}
    for t,it in items.items():
        symbol=str(it["Symbol"]).upper()
        name=norm(it.get("Name",""));name=re.sub(r"\b(?:limited|ltd|inc|plc)\b","",name).strip()
        if name and (len(name.split())>=2 or len(name)>=6 and name not in AMBIGUOUS):
            names.setdefault(("name",name),set()).add(t)
        if len(symbol)>=4 and symbol.lower() not in AMBIGUOUS and re.fullmatch(r"[A-Z0-9]+",symbol):
            names.setdefault(("symbol",symbol),set()).add(t)
    # Same ISIN cross-list can be mapped; conflicting groups left unmapped.
    out={}
    for (kind,alias),tokens in names.items():
        isins={str(items[t].get("ISIN") or "") for t in tokens}
        if len(tokens)>1 and (len(isins)!=1 or not next(iter(isins)) or next(iter(isins)).lower()=="nan"):continue
        out[(kind,alias)]=tokens
    return out

def match_headline(title,aliases):
    normalized=" "+norm(title)+" ";result=set()
    for (kind,alias),tokens in aliases.items():
        if kind=="name" and " "+alias+" " in normalized:result.update(tokens)
        elif kind=="symbol" and re.search(r"(?<![A-Za-z0-9])"+re.escape(alias)+r"(?![A-Za-z0-9])",title):result.update(tokens)
    return result

import copy
import os
from collections import OrderedDict

class NewsJournal:
    def __init__(self,cache,key,now):
        self.cache=cache;self.scope=scope(key+"|v44-news");self.start=now
        self.state={};self.lock=RLock();self.committed=OrderedDict()
        old=cache.get_strict("news_cursor_v44",self.scope) if cache else None
        try:self.state=json.loads(old[0]) if old else {}
        except Exception:pass
        self.persisted_state=copy.deepcopy(self.state)
        self.previous={k:v.get("checked") for k,v in self.state.items() if isinstance(v,dict)}
        self.force_backfill={"NSE","BSE"}
        self.market_force=True
    def _db(self):return self.cache._db()
    def save_state(self):
        with self.lock:
            if self.cache:
                if self.cache.put("news_cursor_v44",self.scope,json.dumps(self.state)):
                    self.persisted_state=copy.deepcopy(self.state)
                else:
                    # Retry from the last durable cursor; never advance an in-memory-only checkpoint.
                    self.state=copy.deepcopy(self.persisted_state)
    def record(self,provider,rows,now):
        if not self.cache or not rows:return
        result=[]
        for row in rows:
            try:
                pub=pd.Timestamp(row["published_at"])
                if pub.tzinfo is None or pub>pd.Timestamp(now):continue
                pub=pub.tz_convert("Asia/Kolkata")
                title=str(row.get("subject") or row.get("title") or "")
                # Exact event identity. Keep same story from distinct publications / companies.
                ident=hashlib.sha256((pub.isoformat()+"|"+norm(title)+"|"+str(row.get("symbol",""))+"|"+str(row.get("source",""))).encode()).hexdigest()
                prior=self.previous.get(provider)
                recovered=bool(pub<=pd.Timestamp(self.start) and prior and pub>pd.Timestamp(prior))
                label="RECOVERED SINCE LAST CHECK" if recovered else "INITIAL OR HISTORICAL" if pub<=pd.Timestamp(self.start) else "DISCOVERED WHILE RUNNING"
                payload={**row,"News time status":label,"published_at":pub.isoformat(),"detected_at":now.isoformat()}
                result.append((self.scope,provider,ident,pub.isoformat(),now.isoformat(),json.dumps(payload,ensure_ascii=True)))
            except Exception:continue
        # Finite in-memory dedup of already committed provider/story keys.
        # A failed transaction is never marked committed.
        with self.lock:
            unique={(r[1],r[2]):r for r in result if (r[1],r[2]) not in self.committed}
            if not unique:return
            with self._db() as db:
                db.executemany("INSERT INTO v44_news_journal VALUES(?,?,?,?,?,?) ON CONFLICT DO NOTHING",list(unique.values()))
                try:retention=max(0,int(os.getenv("MP_NEWS_RETENTION_DAYS","0")))
                except ValueError:retention=0
                if retention:db.execute("DELETE FROM v44_news_journal WHERE scope=? AND published<?",(self.scope,(now-timedelta(days=retention)).isoformat()))
            db.close()
            for key in unique:self.committed[key]=None
            while len(self.committed)>20000:self.committed.popitem(last=False)
    def recent_headlines(self,items,now,days=14,limit=50000):
        """One account-scoped query, not one query per symbol. Use explicit
        previously matched listings only; never reinterpret exchange filings
        as publisher news. Publication time is validated again at scoring."""
        if not self.cache:return {}
        lookup={v["Exchange"]+":"+v["Symbol"]:t for t,v in items.items()}
        since=pd.Timestamp(now).tz_convert("Asia/Kolkata")-pd.Timedelta(days=days)
        with self._db() as db:
            raw=db.execute("SELECT payload FROM v44_news_journal WHERE scope=? AND published>=? AND published<=? AND provider NOT IN (?,?) ORDER BY published DESC LIMIT ?",
                (self.scope,since.isoformat(),pd.Timestamp(now).tz_convert("Asia/Kolkata").isoformat(),"NSE official","BSE official",int(limit))).fetchall()
        result={};seen={}
        for (payload,) in raw:
            try:
                x=json.loads(payload);stamp=pd.Timestamp(x["published_at"])
                if stamp.tzinfo is None or not since<=stamp<=pd.Timestamp(now):continue
                title=str(x.get("title") or "").strip();source=str(x.get("source") or "")
                if not title or not source:continue
                for label in str(x.get("Matched Symbols") or "").split(","):
                    token=lookup.get(label.strip())
                    if token is None or len(result.get(token,[]))>=24:continue
                    key=(title,stamp.isoformat(),source)
                    if key in seen.setdefault(token,set()):continue
                    seen[token].add(key)
                    result.setdefault(token,[]).append({"title":title,"source":source,"Published UTC":stamp.isoformat(),"link":x.get("link",""),"snippet":x.get("snippet","")})
            except (ValueError,TypeError,KeyError,AttributeError):continue
        return result

    def read(self,limit=500):
        if not self.cache:return pd.DataFrame()
        with self._db() as db:
            sql="SELECT provider,payload FROM v44_news_journal WHERE scope=? ORDER BY published DESC"
            raw=db.execute(sql+(" LIMIT ?" if limit is not None else ""), (self.scope,int(limit)) if limit is not None else (self.scope,)).fetchall()
        db.close()
        result=[]
        for source,payload in raw:
            x=json.loads(payload)
            result.append({"Provider":source,"Symbol":x.get("Matched Symbols",x.get("symbol","")),"Headline":x.get("subject") or x.get("title"),"Published IST":x.get("published_at"),"Detected IST":x.get("detected_at"),"Status":x.get("News time status"),"Source":x.get("source"),"Link":x.get("link") or x.get("source_url")})
        return pd.DataFrame(result)
    def checkpoint(self,provider,now,status):
        with self.lock:
            prior=self.state.setdefault(provider,{})
            prior.update({"status":status})
            if status.startswith("OK"):prior["checked"]=now.isoformat()
            self.save_state()
    def backfill(self,source,exchange,now,notify):
        """One historical day at a time; BSE page cursor persists across restarts.
        Advance only after successful complete page sequence, never on failed source."""
        provider=exchange+" official"
        st=self.state.setdefault(provider,{})
        current=now.date()
        try:d=pd.Timestamp(st.get("day") or st.get("checked") or (now-timedelta(days=7))).date()
        except ValueError:d=current-timedelta(days=7)
        if d>current:d=current
        last=st.get("archive_checked")
        if d==current and exchange not in self.force_backfill and last and (pd.Timestamp(now)-pd.Timestamp(last)).total_seconds()<300:return
        self.force_backfill.discard(exchange)
        page=int(st.get("page",1));complete=False
        try:
            for _ in range(5):
                if source._stopped():return
                if exchange=="NSE":
                    date=d.strftime("%d-%m-%Y")
                    raw=source._fetch(NSE_NEWS,{"index":"equities","from_date":date,"to_date":date})
                    if not isinstance(raw,list):raise ValueError("Unknown archive format")
                    group=raw;complete=True
                else:
                    date=d.strftime("%Y%m%d")
                    raw=source._fetch(BSE_NEWS,{"pageno":page,"strCat":"All","strPrevDate":date,"strScrip":"","strSearch":"P","strToDate":date,"strType":"C","subcategory":"-1"})
                    if not isinstance(raw,dict) or not isinstance(raw.get("Table"),list):raise ValueError("Unknown archive format")
                    group=raw["Table"];total=number((raw.get("Table1") or [{}])[0].get("ROWCNT"))
                    complete=not group or total is not None and page*len(group)>=total
                if source._stopped():return
                rows=[r for x in group if (r:=normalize_event(x,now,exchange))];notify(rows,recovered=True)
                if source._stopped():return
                if complete:
                    st.update({"day":str(min(current,d+timedelta(days=1))),"page":1,"archive_checked":now.isoformat(),"archive_status":"WINDOW RETRIEVED / coverage not guaranteed"})
                    # Do not advance the last successful archive cursor on a failed fetch.
                    if d==current:st["checked"]=now.isoformat()
                    break
                page+=1;st.update({"day":str(d),"page":page,"archive_status":"BACKFILL PAGING"})
                if page>200:st["archive_status"]="PAGE LIMIT / INCOMPLETE WINDOW";break
            self.save_state()
        except Exception as exc:
            st.update({"day":str(d),"page":page,"archive_status":"BACKFILL UNAVAILABLE / "+type(exc).__name__})
            self.save_state()
