"""Offline fixed technical-only baseline on completed cached Zerodha bars.
Not a reconstruction of the live V4.1 multifactor score or a portfolio P&L.
"""
from __future__ import annotations
import io,json,sqlite3
from datetime import datetime
import pandas as pd
from mp_v4_disk_cache import scope
from mp_v4_trade_report import levels
from mp_v41_signal_validation import simulate,metrics
from mp_v4_freshness import IST

def technical_records(frame,identity,mode,asof):
    if frame is None or frame.empty:return []
    f=frame.sort_index().copy()
    f=f[~f.index.duplicated(keep="last")]
    intr=mode=="Intraday"
    asof=pd.Timestamp(asof)
    f=f.loc[(f.index+pd.Timedelta(minutes=15)<=asof) if intr else (f.index.date<=asof.date())]
    if len(f)<55:return []
    c=f.Close
    tr=pd.concat([f.High-f.Low,(f.High-c.shift()).abs(),(f.Low-c.shift()).abs()],axis=1).max(axis=1)
    atr=tr.rolling(14).mean()
    fast=c.ewm(span=20,min_periods=20,adjust=False).mean()
    slow=c.ewm(span=50,min_periods=50,adjust=False).mean()
    breakout=f.High.shift().rolling(20).max()
    # Each decision only uses data through the completed signal bar.
    signal=(c>breakout)&(fast>slow)&(atr>0)
    records=[]
    seen=set()
    for i in range(50,len(f)-1):
        if not signal.iloc[i] or f.index[i].date() in seen:continue
        stamp=f.index[i]+pd.Timedelta(minutes=15) if intr else f.index[i].normalize()+pd.Timedelta(hours=15,minutes=30)
        if stamp>asof:continue
        v=levels(c.iloc[i],atr.iloc[i],None,mode)
        if not v:continue
        future=f.iloc[i+1:]
        if intr:
            future=future.loc[future.index.date==stamp.date()]
        # Reject discontinuities that might be action-affected.
        if abs(c.iloc[i]/c.iloc[i-1]-1)>.35:continue
        result=simulate({"observed":stamp.isoformat(),"mode":mode,"phase":"LIVE",
                         "entry":v["Entry"],"t1":v["Target 1"],"t2":v["Target 2"],
                         "s1":v["Stop Loss 1"],"s2":v["Stop Loss 2"],"atr":float(atr.iloc[i])},
                        future,asof)
        seen.add(stamp.date())
        if result and result.get("status")=="RESOLVED":
            records.append({**result,"identity":identity,"observed":stamp.isoformat()})
    return records

def cached_baseline(cache,key,mode):
    interval="15minute" if mode=="Intraday" else "day"
    records=[];series=0
    try:
        db=cache.history_db()
        with db:rows=db.execute("SELECT key,payload FROM objects WHERE kind='history'").fetchall()
        db.close()
    except (OSError,sqlite3.Error):rows=[]
    for k,payload in rows:
        try:
            owner,identity,kind,last=json.loads(k)
            if owner!=scope(key) or kind not in ({interval,"15minute-v42-90d"} if interval=="15minute" else {interval}):continue
            f=pd.read_json(io.StringIO(payload),orient="split",convert_dates=False)
            f.index=pd.to_datetime(f.index,utc=True).tz_convert(IST)
            if not {"Open","High","Low","Close"}.issubset(f):continue
            series+=1
            records.extend(technical_records(f,identity,mode,pd.Timestamp(last).tz_convert(IST)))
        except (ValueError,KeyError,TypeError,IndexError):continue
    return {"mode":mode,"source":"Retained completed Zerodha history, technical-only fixed 20-bar breakout / EMA20 > EMA50 / ATR14",
            "series":series,"metrics":metrics(records),
            "note":"Current universe/cache, no point-in-time fundamentals, no model fitting, no brokerage/taxes, no portfolio P&L. Historical sample subject to survivorship/adjustment risk."}
