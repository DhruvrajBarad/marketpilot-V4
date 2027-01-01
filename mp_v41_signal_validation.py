"""Forward-only archived signal validation. No trades, no reconstructed historical V4 scores."""
from __future__ import annotations
import json, sqlite3, math
from datetime import timedelta
import pandas as pd
import numpy as np
from mp_v41_research import number
from mp_v4_disk_cache import scope
from mp_v4_freshness import age_seconds,within_window

MIN_SAMPLE=20
def simulate(signal,bars,asof):
    """Evaluate both targets vs alternative stops using future completed OHLC bars.
    Next bar open only, same session for live Intraday and next session for post.
    Stop wins if target & stop occur within one bar. No fees/taxes, no portfolio claims.
    """
    if bars is None or bars.empty:return None
    try:
        observed=pd.Timestamp(signal["observed"]); now=pd.Timestamp(asof)
        e,t1,t2,s1,s2,atr=[float(signal[k]) for k in ("entry","t1","t2","s1","s2","atr")]
        if not 0<s2<s1<e<t1<t2 or atr<=0:return {"status":"INVALID"}
        intr=signal["mode"]=="Intraday";post=signal["phase"]=="POST MARKET"
        f=bars.sort_index()
        if intr:
            future=f.loc[(f.index>observed)&(f.index+pd.Timedelta(minutes=15)<=now)]
            if post:future=future.loc[future.index.date>observed.date()]
            else:future=future.loc[future.index.date==observed.date()]
            if future.empty:
                return {"status":"NO ENTRY"} if now.date()>observed.date() and not post else None
            day=future.index[0].date()
            if not post:
                expected=observed.floor("15min")+pd.Timedelta(minutes=15)
                if future.index[0]!=expected:return {"status":"MISSING NEXT BAR"}
            elif future.index[0].hour!=9 or future.index[0].minute!=15:return {"status":"UNVERIFIED NEXT SESSION OPEN"}
            if not post and day!=observed.date():return {"status":"NO ENTRY"}
            future=future.loc[future.index.date==day]
        else:
            future=f.loc[(f.index.date>observed.date())&(f.index.date<=now.date())]
            if future.empty:return None
            future=future.iloc[:10]
        opening=number(future.Open.iloc[0])
        if opening is None or not s1<opening<t1 or abs(opening-e)>.25*atr+.01:
            return {"status":"NO ENTRY"}
        # Obvious split/gap errors are not performance observations.
        if (future.Open.pct_change().abs()>0.35).any():return {"status":"ACTION/GAP REVIEW"}
        finished=(now.date()>future.index[-1].date()) if intr else len(future)>=10
        if intr and future.index[-1].hour==15 and future.index[-1].minute>=15:finished=True
        def outcome(target,stop):
            for held,bar in enumerate(future.itertuples(),1):
                o,h,l=float(bar.Open),float(bar.High),float(bar.Low)
                if o<=stop:return "STOP",o,held
                if o>=target:return "TARGET",o,held
                if l<=stop:return "STOP",stop,held
                if h>=target:return "TARGET",target,held
            return ("TIME",float(future.Close.iloc[-1]),len(future)) if finished else (None,None,None)
        a,p,_=outcome(t1,s2);b,q,held=outcome(t2,s2);c,r,_=outcome(t1,s1)
        if not all((a,b,c)):return None
        return {"status":"RESOLVED","t1_hit":int(a=="TARGET"),"t2_hit":int(b=="TARGET"),
                "sl2_hit":int(b=="STOP"),"sl1_hit":int(c=="STOP"),
                "return_pct":round((q/opening-1)*100,3),"holding_bars":held,"fill_price":opening,
                "evaluated":now.isoformat()}
    except (ValueError,TypeError,KeyError,IndexError,OverflowError):return {"status":"INVALID"}

class SignalArchive:
    def __init__(self,cache,key):
        self.cache=cache; self.scope=scope(key)
    def _db(self):return self.cache._db()
    def record(self,frame,now):
        if frame is None or frame.empty:return
        rows=[]
        for row in frame.to_dict("records"):
            if row.get("Recommendation") not in {"STRONG BUY","BUY WATCH"} or pd.isna(row.get("Rank")):continue
            if row.get("Feed Status") not in {"LIVE","HISTORICAL"}:continue
            if row.get("Research Engine")=="V5 SIMPLE" and (row.get("Recommendation")!="STRONG BUY" or row.get("Feed Status")!="LIVE"):continue
            if row.get("Research Engine") in {"V4.3 COMPLETED RESEARCH","V4.4 COMPLETED RESEARCH","V5 SIMPLE"} and row.get("Feed Status")=="LIVE" and row.get("Entry Status")!="LIVE ENTRY CONFIRMED":continue
            if row.get("Trade Confirmation") not in {"CONFIRMED","REVIEW"}:continue
            values={k:number(row.get(field)) for k,field in (("entry","Entry"),("t1","Target 1"),("t2","Target 2"),("s1","Stop Loss 1"),("s2","Stop Loss 2"),("atr","ATR"))}
            if any(v is None for v in values.values()) or not 0<values["s2"]<values["s1"]<values["entry"]<values["t1"]<values["t2"]:continue
            phase="LIVE" if row["Feed Status"]=="LIVE" else "POST MARKET"
            if phase=="LIVE" and not all(within_window(age_seconds(now,row.get(c))) for c in ("Last Tick Time","Last Trade Time","Receive Time")):continue
            if phase=="POST MARKET" and not row.get("Trading Date"):continue
            ident=row["Exchange"]+":"+row["Symbol"]; day=str(row.get("Trading Date") or now.date())
            signal={**values,"mode":row["Mode"],"phase":phase,"observed":now.isoformat(),"recommendation":row["Recommendation"],"score":number(row.get("Common Score /100"))}
            # One first observed signal per listing/mode/session/phase. No later overwrite.
            rows.append((self.scope,ident,row["Mode"],day,phase,now.isoformat(),json.dumps(signal),None))
        if not rows:return
        try:
            db=self._db()
            with db:db.executemany("INSERT INTO v41_signals VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",rows)
            db.close()
        except (sqlite3.Error,OSError):pass
    def evaluate(self,identity,mode,bars,now,corporate_action_status=""):
        if "REVIEW" in corporate_action_status or "FACTOR ADJUSTMENT" in corporate_action_status:return
        try:
            db=self._db()
            with db:
                rows=db.execute("SELECT day,phase,payload FROM v41_signals WHERE scope=? AND identity=? AND mode=? AND result IS NULL",(self.scope,identity,mode)).fetchall()
                for day,phase,payload in rows:
                    signal=json.loads(payload)
                    # If the starting history has rolled past the required window, never guess an outcome.
                    if bars.empty or pd.Timestamp(bars.index[0]).date()>pd.Timestamp(signal["observed"]).date()+timedelta(days=3):
                        result={"status":"HISTORY WINDOW MISSING"}
                    else:result=simulate(signal,bars,now)
                    if result:db.execute("UPDATE v41_signals SET result=? WHERE scope=? AND identity=? AND mode=? AND day=? AND phase=?",(json.dumps(result),self.scope,identity,mode,day,phase))
            db.close()
        except (sqlite3.Error,OSError,ValueError):pass
    def resolved_records(self,mode):
        try:
            db=self._db()
            with db:rows=db.execute("SELECT identity,observed,payload,result FROM v41_signals WHERE scope=? AND mode=? AND result IS NOT NULL ORDER BY observed",(self.scope,mode)).fetchall()
            db.close()
        except (sqlite3.Error,OSError):return []
        out=[]
        for ident,stamp,payload,result in rows:
            r=json.loads(result)
            if r.get("status")=="RESOLVED":out.append({**r,"identity":ident,"observed":stamp,"recommendation":json.loads(payload).get("recommendation")})
        return out
    def metrics(self,mode):
        try:
            db=self._db()
            with db:rows=db.execute("SELECT identity,observed,payload,result FROM v41_signals WHERE scope=? AND mode=? ORDER BY observed",(self.scope,mode)).fetchall()
            db.close()
        except (sqlite3.Error,OSError):return {},{}
        per={};all_results=[]
        for ident,stamp,payload,result in rows:
            if not result:continue
            r=json.loads(result)
            if r.get("status")=="RESOLVED":
                record={**r,"observed":stamp,"recommendation":json.loads(payload).get("recommendation")}
                per.setdefault(ident,[]).append(record);all_results.append(record)
        return {ident:metrics(records) for ident,records in per.items()},metrics(all_results)

def metrics(records):
    n=len(records)
    out={"Historical Sample Size":n,"Historical T1 Hit %":None,"Historical T2 Hit %":None,"Historical SL2 Hit %":None,
         "Historical SL1 Hit %":None,"Historical Profit Factor":None,"Historical Avg Holding Bars":None,"Historical Drawdown %":None,"Validation Status":"INSUFFICIENT SAMPLE"}
    if n<MIN_SAMPLE:return out
    df=pd.DataFrame(records).sort_values("observed")
    ret=df["return_pct"];gains=ret.clip(lower=0).sum();loss=-ret.clip(upper=0).sum()
    # Sequential, equal-notional synthetic outcomes, not portfolio returns.
    curve=pd.Series(np.r_[1.,np.cumprod(1+ret.to_numpy()/100)])
    draw=(curve/curve.cummax()-1).min()*100
    out.update({"Historical T1 Hit %":round(df.t1_hit.mean()*100,1),"Historical T2 Hit %":round(df.t2_hit.mean()*100,1),
        "Historical SL2 Hit %":round(df.sl2_hit.mean()*100,1),"Historical SL1 Hit %":round(df.sl1_hit.mean()*100,1),
        "Historical Profit Factor":round(gains/loss,2) if loss>0 else None,"Historical Avg Holding Bars":round(df.holding_bars.mean(),1),
        "Historical Drawdown %":round(float(draw),2),"Validation Status":"OBSERVED FORWARD SIGNALS (GROSS)"})
    return out
def walk_forward(records,min_train=40,min_test=20):
    """Chronological expanding-window validation; no parameter optimization or look-ahead.
    Group by date to avoid placing simultaneous signals in both sets."""
    df=pd.DataFrame(records)
    if df.empty or "observed" not in df:return []
    df=df.sort_values("observed")
    days=pd.to_datetime(df.observed,utc=True).dt.date
    dates=list(dict.fromkeys(days))
    out=[]
    for i in range(1,len(dates)):
        train=df.loc[days<dates[i]];test=df.loc[days==dates[i]]
        if len(train)<min_train or len(test)<min_test:continue
        # Outcomes must have been known before the held-out date begins.
        if "evaluated" not in train:continue
        t=pd.to_datetime(train.evaluated,utc=True,errors="coerce").dt.date
        train=train.loc[t<dates[i]]
        if len(train)<min_train:continue
        out.append({"test_date":str(dates[i]),"train_n":len(train),"test":metrics(test.to_dict("records"))})
    return out
