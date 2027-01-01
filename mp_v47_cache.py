"""Restart cache for valid research and raw same-session Zerodha REST candles.
Expiry is absolute. No credentials, no fabricated data, no render-thread I/O."""
from datetime import timedelta
import json,math
import pandas as pd
from mp_v4_disk_cache import scope
from mp_v41_research import number

KIND="research_factors_v47"
def key(account,company,part,mode):
    return scope(account)+":"+scope(company)+":"+part+":"+("all" if part=="fundamental" else mode)

def encode(value):
    if isinstance(value,dict):return {str(k):encode(v) for k,v in value.items()}
    if isinstance(value,(list,tuple)):return [encode(v) for v in value]
    if isinstance(value,(bool,str,int)) or value is None:return value
    if isinstance(value,float):return value if math.isfinite(value) else None
    if hasattr(value,"isoformat"):return value.isoformat()
    if hasattr(value,"item"):return encode(value.item())
    raise TypeError("Unsupported cache value")

def decode_factor(payload,part,mode,now):
    try:
        data=json.loads(payload);value=data["value"];score=number(value.get("Score"))
        retrieved=pd.Timestamp(data["retrieved"]);expires=pd.Timestamp(data["expires"])
        n=pd.Timestamp(now)
        cap=timedelta(hours=24) if part=="fundamental" else timedelta(minutes=30 if mode=="Intraday" else 120)
        # Older valid fundamental cache had a five-minute retry deadline when
        # official filing was missing. Reuse the actual retrieved financials
        # for one day; caller still checks newer filings and material events.
        if part=="fundamental" and retrieved.tzinfo is not None and expires.tzinfo is not None and timedelta(0)<expires-retrieved<=timedelta(minutes=5) and value.get("Data Source")=="Yahoo Finance / yfinance (external research)":
            expires=retrieved+cap
        if not (value.get("Available") is True and score is not None and 0<=score<=10
                and retrieved.tzinfo is not None and expires.tzinfo is not None
                and retrieved<=n<expires<=retrieved+cap):return None
        if part=="fundamental":
            from mp_v41_fundamental import upgrade_cached_fundamental
            value=upgrade_cached_fundamental(value)
        return {"value":value,"retrieved":retrieved.to_pydatetime(),"expires":expires.to_pydatetime()}
    except (ValueError,TypeError,KeyError,AttributeError,OverflowError,OSError):return None

def read(cache,account,company,part,mode,now):
    if not cache or part not in {"fundamental","news"}:return None
    try:
        found=cache.get(KIND,key(account,company,part,mode))
        return decode_factor(found[0],part,mode,now) if found else None
    except (ValueError,TypeError,OSError):return None

def prefetch_fundamental(cache,account):
    """One account-scoped DB query rather than ~1,000 network round trips.
    Return None on failure so the caller can retry per item."""
    if not cache:return {}
    prefix=scope(account)+":"
    try:
        with cache._db() as db:
            rows=db.execute("SELECT key,payload FROM objects WHERE kind=? AND substr(key,1,?)=? AND key LIKE ?",(KIND,len(prefix),prefix,prefix+"%:fundamental:all")).fetchall()
        return dict(rows)
    except Exception:return None

def prefetch_news(cache,account,mode):
    """One scoped query. Only a valid, successfully retrieved target response
    can avoid a new targeted request on restart; caller checks new events."""
    if not cache:return {}
    prefix=scope(account)+":"
    try:
        with cache._db() as db:
            return dict(db.execute("SELECT key,payload FROM objects WHERE kind=? AND substr(key,1,?)=? AND key LIKE ?",
                (KIND,len(prefix),prefix,prefix+"%:news:"+mode)).fetchall())
    except Exception:return {}

def save(cache,account,company,part,mode,entry):
    if not cache or part not in {"fundamental","news"}:return False
    try:
        v=entry["value"];score=number(v.get("Score"))
        if not v.get("Available") or score is None or not 0<=score<=10:return False
        # A cache is not a news archive: keep only scoring/evidence fields.
        value={k:x for k,x in v.items() if k not in {"Headlines","Relevant Headlines","Impact Headlines"}}
        payload=json.dumps(encode({**entry,"value":value}),allow_nan=False,separators=(",",":"))
        if len(payload)>131072:return False
        return cache.put(KIND,key(account,company,part,mode),payload)
    except (ValueError,TypeError,OverflowError,OSError):return False

def event_allows(entry,event,part,now):
    if not event:return True
    try:
        if part=="news" and pd.Timestamp(now)>=pd.Timestamp(event["until"]):return True
        relevant=part=="news" or (part=="fundamental" and event.get("category") in {"RESULTS","GUIDANCE"})
        return not relevant or (not (part=="news" and event.get("pending")) and
                                pd.Timestamp(entry["retrieved"])>=pd.Timestamp(event["detected"]))
    except (ValueError,TypeError,KeyError):return False

def warm_intraday(run,token,now,interval,days):
    """Reuse only today’s raw REST cache. After a restart fetch just the current
    date if more completed bars are due; never cache partial or sampled WS bars."""
    from mp_v4_auto_analysis import clean_history
    from mp_v43_stable import expected_bar
    minutes=15 if interval=="15minute" else 5
    cut=pd.Timestamp(now)-pd.Timedelta(minutes=minutes,seconds=60 if getattr(run,"stable_research",False) else 0)
    if not run.cache or not hasattr(run.open,"session") or not getattr(run,"stable_research",False):
        f=run._fetch(token,days,interval)
        return f.loc[f.index<=cut] if not f.empty else f
    session=run.open.session(now.date())
    if not session:
        f=run._fetch(token,days,interval)
        return f.loc[f.index<=cut] if not f.empty else f
    item=run.items[token]
    ck=run.cache.history_key(run.api_key,[int(token),item["Exchange"],item["Symbol"]],
                             interval+"-raw-live-v47",session)
    expected=expected_bar(session,now,minutes)
    start=pd.Timestamp(session.start)
    def valid(f):
        f=clean_history(f)
        if f.empty:return f
        older=f.index.date<session.day
        today=(f.index>=start)&(f.index<=expected)&((f.index-start)%pd.Timedelta(minutes=minutes)==pd.Timedelta(0)) if expected is not None else False
        return f.loc[older|today]
    def complete(f):
        return expected is None or pd.date_range(start,expected,freq=f"{minutes}min").isin(f.index).all()
    cached=valid(run.cache.read_history(ck))
    if len(cached)<60:
        # Reuse the actual completed prior-session REST archive generated by
        # PostMarketRun, rather than downloading the same 90d/7d each morning.
        # Only exact prior session and complete exchange slot grid qualifies.
        prior=run.open.completed(now) if hasattr(run.open,"completed") else None
        if prior and prior.day<session.day:
            prior_interval="15minute-v42-90d" if interval=="15minute" else "5minute"
            prior_key=run.cache.history_key(run.api_key,[int(token),item["Exchange"],item["Symbol"]],prior_interval,prior)
            prior_live=run.cache.history_key(run.api_key,[int(token),item["Exchange"],item["Symbol"]],interval+"-raw-live-v47",prior)
            for previous_key in (prior_key,prior_live):
                previous=valid(run.cache.read_history(previous_key))
                if len(previous)>=60 and previous.index[-1].date()==prior.day:
                    grid=pd.date_range(prior.start,pd.Timestamp(prior.end)-pd.Timedelta(minutes=minutes),freq=f"{minutes}min")
                    if grid.isin(previous.index).all():
                        cached=previous;break
    if len(cached)>=60:
        if complete(cached):
            return cached
        new=valid(run._fetch(token,1,interval))
        current=new.loc[new.index.date==session.day] if not new.empty else new
        f=clean_history(pd.concat([cached,current]))
    else:f=valid(run._fetch(token,days,interval))
    # Cache only even when today's grid is incomplete: next read attempts repair.
    if len(f)>=60:run.cache.save_history(ck,f)
    return f


def extend_daily(run,token,identity,session,now,cache_interval="day"):
    """Reuse verified raw daily history within a short gap, request only missing
    dates, and require every expected new trading session. Fall back to the
    original full request when the cache or calendar evidence is insufficient."""
    from mp_v4_auto_analysis import clean_history
    if not run.cache or not hasattr(run.cache,"latest_history") or not hasattr(run.open,"session"):return None
    try:
        old=clean_history(run.cache.latest_history(run.api_key,identity,cache_interval))
        if len(old)<60:return None
        last=old.index[-1].date()
        gap=(session.day-last).days
        if not 0<gap<=10:return None
        # Fetch enough dates to cover ALL new completed sessions, including
        # holidays and weekend gaps. No current forming daily bar is retained.
        new=clean_history(run._fetch(token,max(2,(now.date()-last).days+1),"day"))
        if new.empty:return None
        new=new.loc[(new.index.date>last)&(new.index.date<=session.day)]
        expected=[last+timedelta(days=d) for d in range(1,gap+1) if run.open.session(last+timedelta(days=d))]
        if not expected or not set(expected).issubset(set(new.index.date)):return None
        joined=clean_history(pd.concat([old,new]))
        joined=joined.loc[(joined.index.date>=now.date()-timedelta(days=420))&(joined.index.date<=session.day)]
        return joined if len(joined)>=60 and joined.index[-1].date()==session.day else None
    except (ValueError,TypeError,AttributeError,IndexError):return None
