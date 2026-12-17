from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
import pandas as pd

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def news_metadata(item, publisher_url=""):
    result = dict(item)
    try:
        stamp = parsedate_to_datetime(result.get("published",""))
        if stamp.tzinfo is None: raise ValueError("missing timezone")
        result["Published UTC"] = stamp.astimezone(timezone.utc).isoformat()
    except Exception:
        result["Published UTC"] = None
    domain = urlparse(publisher_url).hostname or ""
    result["Publisher URL"] = publisher_url
    result["Publisher Domain"] = domain
    result["Source Status"] = "Publisher identified; article not independently verified" if domain and result.get("source") else "UNVERIFIED"
    result["Retrieved UTC"] = utc_now()
    return result

def tick_ages(tick, now):
    def stamp(key):
        try:
            x = pd.Timestamp(tick.get(key))
            if pd.isna(x): return None
            return x.tz_localize("Asia/Kolkata") if x.tzinfo is None else x
        except Exception: return None
    receive, exchange, trade = [stamp(k) for k in ("received_at","exchange_timestamp","last_trade_time")]
    def age(x):
        return round((now-x).total_seconds(),3) if x is not None else None
    return {"Receive Age (s)":age(receive),"Exchange Age (s)":age(exchange),
            "Trade Age (s)":age(trade),"Feed Latency (s)":round((receive-exchange).total_seconds(),3) if receive is not None and exchange is not None else None}

def corroboration(items):
    import re
    groups = {}
    for item in items:
        title = re.sub(r"[^a-z0-9 ]", " ", item.get("title","").lower().rsplit(" - ",1)[0])
        key = " ".join(title.split())
        domain = item.get("Publisher Domain","")
        if key and domain and item.get("Published UTC"):
            groups.setdefault(key,set()).add(domain)
    result=[]
    for item in items:
        row=dict(item)
        key=" ".join(re.sub(r"[^a-z0-9 ]"," ",row.get("title","").lower().rsplit(" - ",1)[0]).split())
        count=len(groups.get(key,set()))
        row["Matching headline publishers"]=count
        row["Corroboration"]="Multiple publisher domains; content not independently verified" if count>=2 else "Not independently corroborated"
        result.append(row)
    return result
