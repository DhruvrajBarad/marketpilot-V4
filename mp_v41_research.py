"""V4.1 independent, evidence-aware factors. Scores are heuristics, not probabilities."""
from __future__ import annotations
from datetime import timedelta
from email.utils import parsedate_to_datetime
from functools import lru_cache
from math import isfinite
import os, re
import numpy as np
import pandas as pd

WEIGHTS={"Intraday":{"Technical":55,"Fundamental":10,"Sector":20,"News":15},
         "Swing":{"Technical":30,"Fundamental":35,"Sector":25,"News":10}}
TECH_FIELDS=("RVOL","RVOL Basis","Candle Finality","5m Trend","15m Trend","Hourly Trend","Daily Trend","Weekly Trend",
             "Timeframe Confirmation","Average Traded Value","Bid Ask Spread (bps)","Depth Imbalance","Liquidity Status",
             "ATR %","Resistance Headroom R","Level Status","Target Method","Entry Low","Entry High","Momentum 1M %","Momentum 3M %",
             "Momentum 6M %","Momentum 12M %","Risk Adjusted Momentum","Relative Momentum 6M %","Relative Momentum 12M %",
             "Market Regime","Market Breadth %","Breadth Coverage %","Corporate Action Status","Event Risk","Event Evidence")
def number(x):
    try:
        v=float(x);return v if isfinite(v) else None
    except (TypeError,ValueError,OverflowError):return None
def trend(frame,short=10,long=20):
    if frame is None or frame.empty or len(frame)<long:return "UNAVAILABLE"
    c=frame.Close
    if c.iloc[-1]>c.ewm(span=short,adjust=False).mean().iloc[-1]>c.ewm(span=long,adjust=False).mean().iloc[-1]:return "BULLISH"
    if c.iloc[-1]<c.ewm(span=short,adjust=False).mean().iloc[-1]<c.ewm(span=long,adjust=False).mean().iloc[-1]:return "BEARISH"
    return "SIDEWAYS"
def resample(frame,rule,offset=None):
    if frame is None or frame.empty:return pd.DataFrame()
    kw={"label":"left","closed":"left"}
    if offset:kw["offset"]=offset
    return frame.resample(rule,**kw).agg({"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"}).dropna()
def rvol(frame,mode,now,post=False):
    """Compare completed candles only, same IST clock slot for intraday."""
    if frame is None or len(frame)<3:return None,"INSUFFICIENT"
    last=frame.index[-1]
    forming=not post and (mode=="Swing" or last+pd.Timedelta(minutes=15)>pd.Timestamp(now))
    chosen=frame.iloc[:-1] if forming else frame
    if len(chosen)<3:return None,"INSUFFICIENT"
    ref=chosen.index[-1]; prev=chosen.iloc[:-1]
    if mode=="Intraday":
        matched=prev.loc[(prev.index.date<ref.date())&(prev.index.time==ref.time())].Volume.tail(20)
        basis="Prior completed same-clock 15m slots"
        minimum=3
    else:
        matched=prev.Volume.tail(20);basis="Prior completed daily bars";minimum=10
    avg=number(matched.mean()) if len(matched)>=minimum else None
    result=number(chosen.Volume.iloc[-1]/avg) if avg and avg>0 else None
    return (round(result,2) if result is not None else None),basis+(" (previous bar; forming bar excluded)" if forming else "")
def momentum(daily,benchmark=None):
    out={}
    if daily is None or daily.empty:return out
    c=daily.Close.astype(float)
    b=benchmark.Close.astype(float) if benchmark is not None and not benchmark.empty else None
    def ret(series,n):
        return (float(series.iloc[-1]/series.iloc[-n-1])-1)*100 if len(series)>n and series.iloc[-n-1]>0 else None
    values=[]
    for n,label in ((21,"1M"),(63,"3M"),(126,"6M"),(252,"12M")):
        r=ret(c,n);out[f"Momentum {label} %"]=round(r,2) if r is not None else None
        if n in (126,252):out[f"Relative Momentum {label} %"]=None
        if n in (126,252) and r is not None:
            if b is not None and b.index[-1]==c.index[-1]:
                # Align actual dates before computing the relative return.
                aligned=pd.concat([c.rename("s"),b.rename("b")],axis=1,join="inner").dropna()
                sr,br=(ret(aligned.s,n),ret(aligned.b,n)) if len(aligned)>n and aligned.index[-n-1]==c.index[-n-1] else (None,None)
                out[f"Relative Momentum {label} %"]=round(sr-br,2) if sr is not None and br is not None else None
            v=number(c.pct_change().tail(n).std()*np.sqrt(252)*100)
            if v and v>0:values.append(r/v)
    out["Risk Adjusted Momentum"]=round(float(np.mean(values)),3) if len(values)==2 else None
    return out
def regime(index_frame):
    if index_frame is None or len(index_frame)<55:return "UNKNOWN"
    c=index_frame.Close
    realized=number(c.pct_change().tail(20).std()*np.sqrt(252))
    if realized is not None and realized>.35:return "HIGH VOLATILITY"
    return trend(index_frame,20,50)
def liquidity(tick,daily,post=False,traded_value=None):
    traded=number(traded_value)
    if daily is not None and len(daily)>=10:
        traded=number((daily.Close*daily.Volume).tail(20).mean())
    out={"Average Traded Value":round(traded,0) if traded is not None else None,
         "Bid Ask Spread (bps)":None,"Depth Imbalance":None,"Liquidity Status":"UNAVAILABLE"}
    threshold=5_000_000 # configurable research default: INR 50 lakh/day
    if traded is not None and traded<threshold:out["Liquidity Status"]="LOW TURNOVER"
    if post:
        if out["Liquidity Status"]!="LOW TURNOVER":out["Liquidity Status"]="HISTORICAL TURNOVER OK / DEPTH NOT LIVE" if traded is not None else "UNAVAILABLE"
        return out
    depth=(tick or {}).get("depth") or {}
    try:
        bids=depth.get("buy",[])[:5];asks=depth.get("sell",[])[:5]
        b,a=number(bids[0]["price"]),number(asks[0]["price"])
        bq=sum(max(0,number(x.get("quantity")) or 0) for x in bids)
        aq=sum(max(0,number(x.get("quantity")) or 0) for x in asks)
        if not b or not a or a<b or bq<=0 or aq<=0:return out
        spread=(a-b)/((a+b)/2)*10000
        out.update({"Bid Ask Spread (bps)":round(spread,2),"Depth Imbalance":round((bq-aq)/(bq+aq),3)})
        if out["Liquidity Status"]!="LOW TURNOVER":
            out["Liquidity Status"]="WIDE SPREAD" if spread>50 else "OK" if traded is not None else "TURNOVER UNAVAILABLE"
    except (IndexError,KeyError,TypeError):pass
    return out
def enrich_technical(tech,raw,daily,mode,now,post,five=None,stable_research=False):
    rv,basis=rvol(raw,mode,now,post)
    latest=raw.index[-1]
    forming=not post and (mode=="Swing" or latest+pd.Timedelta(minutes=15)>pd.Timestamp(now))
    completed=raw.iloc[:-1] if forming else raw
    # Hourly confirmation uses completed 15m bars, only complete 4-bar buckets.
    hourly=pd.DataFrame()
    if mode=="Intraday" and not completed.empty:
        hourly=resample(completed,"1h","15min")
        counts=completed.Close.resample("1h",label="left",closed="left",offset="15min").count()
        hourly=hourly.loc[counts.reindex(hourly.index).eq(4)]
    week=daily.resample("W-FRI").agg({"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"}).dropna() if daily is not None and not daily.empty else pd.DataFrame()
    if not week.empty and (week.index[-1].date()>daily.index[-1].date() if stable_research else week.index[-1].date()>=now.date()):week=week.iloc[:-1]
    five_done=five.loc[five.index+pd.Timedelta(minutes=5)<=pd.Timestamp(now)] if five is not None and not five.empty else pd.DataFrame()
    stats={"RVOL":rv,"RVOL Basis":basis,"Candle Finality":"FORMING" if forming else "COMPLETED",
           "5m Trend":trend(five_done),"15m Trend":trend(completed) if mode=="Intraday" else "N/A",
           "Hourly Trend":trend(hourly,5,10),"Daily Trend":trend(daily,20,50),"Weekly Trend":trend(week,5,10)}
    required=["15m Trend","Hourly Trend","Daily Trend"] if mode=="Intraday" else ["Daily Trend","Weekly Trend"]
    if mode=="Intraday" and not stable_research:required.insert(0,"5m Trend")
    vals=[stats[x] for x in required]
    stats["Timeframe Confirmation"]="ALIGNED" if all(v=="BULLISH" for v in vals) else "UNAVAILABLE" if "UNAVAILABLE" in vals else "NOT ALIGNED"
    entry=number(tech.get("Entry"));atr=number(tech.get("ATR"));sl=number(tech.get("Stop Loss 2"))
    resistance=number(tech.get("Resistance"));risk=entry-sl if entry and sl else None
    stats["ATR %"]=round(atr/entry*100,2) if entry and atr else None
    if entry and atr and risk and risk>0:
        stats["Entry Low"]=round(max(sl+.01,entry-.25*atr),2)
        stats["Entry High"]=round(entry+.25*atr,2)
        head=(resistance-entry)/risk if resistance and resistance>entry else None
        stats["Resistance Headroom R"]=round(head,2) if head is not None else None
        stats["Level Status"]="WIDE RISK DISTANCE" if risk>4*atr else "RESISTANCE BEFORE T1" if head is not None and head<2 else "NO MEASURED RESISTANCE ABOVE ENTRY" if head is None else "STRUCTURE SUPPORTS T1"
    else:stats["Level Status"]="LEVELS UNAVAILABLE"
    tech.update(stats)
    # Remove artificial R:R scoring; completed comparable volume is real evidence.
    return tech

def _finbert():
    from mp_v42_finbert import load_finbert
    return load_finbert()

def news_assessment(items,now,company="",symbol="",events=(),mode="Swing",allow_model=True,strict_identity=False,identity_names=()):
    """Company relevance, time decay, event phrasing and deduplication. RSS is not fact verification."""
    seen=set();records=[];impact=[];relevant=[];model=None;attempted=False;scores=[];weights=[];inferred=0;eligible=0;contextual=0
    names=[x.lower() for x in re.findall(r"[A-Za-z0-9&]+",company) if len(x)>3 and x.lower() not in {"limited","india","company","industries","ltd"}]
    for item in items or []:
        title=str(item.get("title","")).strip();snippet=str(item.get("snippet",""))
        norm=re.sub(r"[^a-z0-9 ]"," ",title.lower().split(" - ")[0]);key=" ".join(norm.split())
        if not key or key in seen:continue
        tokens=set(key.split())
        if any(len(tokens & set(old.split()))/max(1,len(tokens | set(old.split())))>=.8 for old in seen):continue
        # Require the actual company identity in the headline or snippet.
        text=(title+" "+snippet).lower()
        if strict_identity:
            from mp_v51_identity import identity_match
            if not identity_match(title,company,symbol,identity_names):continue
        elif not any(re.search(r"\b"+re.escape(x)+r"\b",text) for x in names+[symbol.lower()] if x):continue
        try:
            stamp=pd.Timestamp(item.get("Published UTC") or parsedate_to_datetime(item.get("published","")))
            if stamp.tzinfo is None:continue
            age=(pd.Timestamp(now)-stamp).total_seconds()/3600
            if not 0<=age<=24*14:continue
        except (ValueError,TypeError,OverflowError):continue
        seen.add(key)
        from mp_v44_events import is_impact
        candidate={"subject":title,"published_at":stamp.isoformat(),"category":"HEADLINE IMPACT REVIEW","source_url":str(item.get("link") or item.get("source") or "")}
        relevant.append({"title":title,"published_at":stamp.isoformat(),"source":str(item.get("source") or ""),"link":str(item.get("link") or "")})
        if age>24*(3 if mode=="Intraday" else 14):continue
        eligible+=1
        flagged=age<=24 and is_impact(candidate)
        if flagged:impact.append(candidate)
        if not attempted:
            model=_finbert() if allow_model else None;attempted=True
        sentiment=None
        if model is not None:
            try:
                result=model(title[:500],truncation=True)[0]
                label=str(result["label"]).lower()
                confidence=number(result["score"])
                if label in {"positive","negative","neutral"} and confidence is not None and 0<=confidence<=1:
                    sentiment=(1 if label=="positive" else -1 if label=="negative" else 0)*confidence
                    inferred+=1
                    if not flagged and age<=24 and label in {"positive","negative"} and confidence>=.9:impact.append(candidate)
            except Exception:pass
        if sentiment is None:
            # Conservative research-only fallback; no inferred neutral score.
            # Skip ambiguous/conflicting phrases and negation.
            headline=title.lower()
            positive=bool(re.search(r"\b(?:raises? guidance|profit (?:rises?|jumps?|surges?)|revenue (?:rises?|jumps?|surges?)|record profit|wins? (?:major |new )?(?:order|contract)|credit rating upgrade)\b",headline))
            negative=bool(re.search(r"\b(?:cuts? guidance|profit (?:falls?|drops?|slumps?)|revenue (?:falls?|drops?|slumps?)|profit warning|credit rating downgrade|defaults? on|fraud|auditor resignation|regulatory penalty)\b",headline))
            if positive==negative or re.search(r"\b(?:not|denies|denied|may|could|rumou?r|expected|forecast|versus)\b",headline):continue
            sentiment=.4 if positive else -.4
            contextual+=1
        # Unverified headlines are deliberately capped; source count is not truth.
        weight=2**(-age/(12 if mode=="Intraday" else 48))
        records.append((title,stamp.isoformat(),sentiment))
        scores.append(sentiment*weight);weights.append(weight)
    official=[e for e in events if e.get("category","").upper() in {"FRAUD","DEFAULT","REGULATORY","AUDITOR RESIGNATION","ORDER WIN","RESULTS","GUIDANCE"}]
    for e in official:
        category=e["category"].upper()
        direction=-1 if category in {"FRAUD","DEFAULT","REGULATORY","AUDITOR RESIGNATION"} else 0
        if direction: scores.append(direction*2);weights.append(2)
    if not weights:
        return {"Available":False,"Score":None,"Confidence":0,"Label":"UNAVAILABLE",
                "Method":"No reliable directional evidence / FinBERT unavailable or inference failed" if eligible else "No relevant timestamped evidence",
                "FinBERT Headlines":inferred,"Eligible News Headlines":eligible,"Impact Headlines":impact,"Relevant Headlines":relevant}
    score=round(float(np.clip(5+4*sum(scores)/sum(weights),0,10)),1)
    confidence=min(75 if official else 55,25+min(20,len(records)*4)+(30 if official else 0))
    if contextual and not inferred:confidence=min(confidence,39)
    return {"Available":True,"Score":score,"Label":"POSITIVE" if score>=6.2 else "NEGATIVE" if score<=3.8 else "MIXED / NEUTRAL",
            "Confidence":confidence,"Method":("FinBERT ONNX INT8"+(" + contextual rules" if contextual else "")+" + event evidence") if inferred else "Contextual headline rules / research only" if contextual else "Official event evidence only / FinBERT not used",
            "FinBERT Headlines":inferred,"Eligible News Headlines":eligible,
            "Impact Headlines":impact,"Relevant Headlines":relevant,"Unique Relevant News":len(records),"Official Event Count":len(official),
            "Latest Publication":max((x[1] for x in records),default=None)}
