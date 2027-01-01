"""Recalculate V4 on the most recent completed Zerodha cash-market session."""
from datetime import timedelta
from threading import Thread
import pandas as pd
import numpy as np
from mp_v4_auto_analysis import AutoAnalysisRun, clean_history, research_at, score_row, PARTS, RETRY
from mp_v4_session import session_for
from mp_v4_market import resolve_instrument
import mp_v4_analysis_core as core
from mp_v41_research import TECH_FIELDS, momentum, liquidity
from mp_v41_filings import adjusted_history
from mp_v47_research import medium_term

def completed_bars(raw,session,interval):
    f=clean_history(raw)
    if f.empty: return f
    if interval=="day":
        return f.loc[f.index.date<=session.day]
    end=pd.Timestamp(session.end)
    minutes=5 if interval=="5minute" else 15
    # All prior dates are already over. Today's bars must belong to the session
    # and close by the session end; a shortened final bar is not assumed complete.
    return f.loc[(f.index.date<session.day)|((f.index>=pd.Timestamp(session.start))&
                 (f.index+pd.Timedelta(minutes=minutes)<=end))]

def complete_session(frame,session,interval):
    if len(frame)<60 or frame.index[-1].date()!=session.day: return False
    if interval=="day": return True
    minutes=5 if interval=="5minute" else 15
    n=(session.end-session.start)//timedelta(minutes=minutes)
    return n>0 and frame.index[-1]==pd.Timestamp(session.start+(n-1)*timedelta(minutes=minutes))

class PostMarketRun(AutoAnalysisRun):
    is_post=True
    def __init__(self,*args,cache=None,**kwargs):
        super().__init__(*args,cache=cache,**kwargs)
        self.session=session_for(self.open,self.now())
        self.revision=0
    def start(self):
        for name,fn in (("post-history",self._history_loop),("post-fundamental",lambda:self._research_loop(only_part="fundamental")),("post-news",lambda:self._research_loop(only_part="news")),("post-sector",lambda:self._research_loop(only_part="sector")),("sources",self._source_loop),("validation",self._validation_loop)):
            t=Thread(target=fn,name="MarketPilot-"+name,daemon=True);self.threads.append(t);t.start()
    def _active(self):
        now=self.now()
        session=session_for(self.open,now)
        return bool(not self.stop_event.is_set() and not self.open(now) and self.session and session==self.session),now,{}
    def _research_ready(self,active,now,ticks):
        return active
    def _publish(self,token,now):
        if token in self.tech:
            self.rows[token]=score_row(self.tech[token],self.research.get(token,{}),now)
            self.revision+=1
    def _session_complete(self,f,interval):
        if not complete_session(f,self.session,interval):return False
        if not getattr(self,"stable_research",False) or interval=="day":return True
        step=5 if interval=="5minute" else 15
        return pd.date_range(self.session.start,self.session.end-timedelta(minutes=step),freq=f"{step}min").isin(f.index).all()
    def _completed(self,token,interval):
        days=420 if interval=="day" else 7 if interval=="5minute" else (90 if self.cache is not None else 14)
        ckey=None
        if self.cache:
            identity=[int(token),self.items.get(token,{}).get("Exchange","INDEX"),self.items.get(token,{}).get("Symbol","INDEX")]
            ckey=self.cache.history_key(self.api_key,identity,"15minute-v42-90d" if interval=="15minute" else interval,self.session)
            raw=self.cache.read_history(ckey)
            if raw is not None:
                f=completed_bars(raw,self.session,interval)
                if self._session_complete(f,interval): return f
        from mp_v47_cache import extend_daily
        delta=extend_daily(self,token,identity,self.session,self.now()) if ckey and interval=="day" else None
        f=completed_bars(delta if delta is not None else self._fetch(token,days,interval),self.session,interval)
        if not self._session_complete(f,interval):
            raise ValueError(f"{interval}: latest completed session candle unavailable ({self.session.day})")
        if ckey and self.now()>=self.session.end+timedelta(minutes=2): self.cache.save_history(ckey,f)
        return f
    def _read_index(self,ticker,period="6mo",interval="1d"):
        token=self._index_token(ticker)
        if token is None: return pd.DataFrame()
        with self.index_lock:
            cached=self.index_history.get(token)
            if cached is not None and self.now()<cached[1]: return cached[0]
            try: f=self._completed(token,"day")
            except Exception: f=pd.DataFrame()
            self.index_history[token]=(f,self.now()+timedelta(seconds=3600 if not f.empty else RETRY))
            return f
    def _history_loop(self):
        cursor=0
        while not self.stop_event.is_set():
            active,now,_=self._active()
            if not active: self.stop_event.wait(2);continue
            if now<self.session.end+timedelta(minutes=2):
                self.stop_event.wait(10);continue
            self._broad_for_day(now)
            found=False
            for _ in self.tokens:
                if self.stop_event.is_set() or not self._active()[0]: return
                token=self.tokens[cursor%len(self.tokens)];cursor+=1
                with self.lock:
                    retry=self.history_retry.get(token); done=token in self.tech
                if done or retry and now<retry: continue
                found=True
                try: self._post_one(token)
                except Exception as exc:
                    with self.lock:
                        self.history_errors[token]=f"{type(exc).__name__}: {exc}"[:150]
                        self.history_retry[token]=self.now()+timedelta(seconds=RETRY)
                break
            if not found: self.stop_event.wait(10)
    def _post_one(self,token):
        daily=self._completed(token,"day")
        raw=daily if self.mode=="Swing" else self._completed(token,"15minute")
        item=self.items[token]
        five=pd.DataFrame()
        if self.mode=="Intraday":
            try:five=self._completed(token,"5minute")
            except Exception:pass
        daily,action=adjusted_history(daily,item,self.now(),self.exchange_sources)
        raw=daily if self.mode=="Swing" else adjusted_history(raw,item,self.now(),self.exchange_sources)[0]
        five,_=adjusted_history(five,item,self.now(),self.exchange_sources)
        factors={**momentum(daily,self.benchmarks.get(item["Exchange"])),
                 **(medium_term(daily,self.benchmarks.get(item["Exchange"])) if self.mode=="Swing" else {}),**liquidity({},daily,post=True),
                 "Corporate Action Status":action,"Market Regime":self.regimes.get(item["Exchange"],"UNKNOWN")}
        tech,err=core.analyze_stock(item["Symbol"],item["Exchange"],"1y" if self.mode=="Swing" else "14d",
            "1d" if self.mode=="Swing" else "15m",self.mode,self.broad.get(item["Exchange"],"UNKNOWN"),
            raw_override=raw,daily_override=daily,now_fn=self.now,open_fn=lambda now:False,include_chart=False,five_override=five,stable_research=getattr(self,"stable_research",False))
        if not tech: raise ValueError(err or "Technical indicators unavailable")
        if not self._active()[0]: return
        tech.pop("Chart",None)
        tech.update(factors)
        if getattr(self,"stable_research",False):
            from mp_v43_stable import long_factors
            tech.update(long_factors(daily,tech.get("ATR")))
            if self.mode=="Intraday":tech.pop("Trailing Reference",None)
        tech.update({"Candle time":raw.index[-1],"Analyzed At IST":self.now().isoformat(timespec="seconds"),
                     "Session Close Price":float(daily.Close.iloc[-1])})
        with self.lock:
            self.history[token]={"day":self.session.day,"daily":daily,"intraday":raw if self.mode=="Intraday" else pd.DataFrame(),"factors":factors}
            self.tech[token]=tech;self.history_errors.pop(token,None);self.history_retry.pop(token,None)
            self._publish(token,self.now())
    def report(self,holdings=()):
        active,now,_=self._active()
        output=[]; holdings=set(holdings)
        with self.lock:
            techs=dict(self.tech); research={t:dict(v) for t,v in self.research.items()};errors=dict(self.history_errors)
        for token,item in self.items.items():
            tech=techs.get(token) if active else None
            entry=research.get(token,{})
            _,states=research_at(entry,now)
            row={"Token":token,"Exchange":item["Exchange"],"Symbol":item["Symbol"],"Mode":self.mode,
                 "Report Type":"POST MARKET","Trading Date":str(self.session.day) if self.session else "",
                 "Session End IST":self.session.end.isoformat() if self.session else "",
                 "Calendar Source":self.session.source if self.session else "UNAVAILABLE",
                 "Data Source":"Zerodha Historical","Feed Status":"HISTORICAL" if tech else "NO_CANDLE",
                 "LTP":tech.get("Session Close Price") if tech else None,
                 "Last Candle Time":tech.get("Candle time") if tech else None,
                 "Analyzed At IST":tech.get("Analyzed At IST") if tech else None,
                 "Analysis Status":"SESSION HISTORY PENDING" if token not in errors else errors[token],
                 "History Status":"READY" if tech else "RETRY" if token in errors else "PENDING",
                 "Research attempted components":sum(p in entry for p in PARTS),
                 "Fundamental Status":states["fundamental"],"News Status":states["news"],"Sector Status":states["sector"],
                 "Recommendation":"DATA INCOMPLETE","_rankable":False}
            if tech:
                row.update(score_row(tech,entry,now,item["Exchange"]+":"+item["Symbol"] in holdings))
                for name in ("Price","Signal","RSI","ADX","EMA20","EMA50","Volume Ratio","ATR","Entry","Stop Loss","Stop Loss 1","Stop Loss 2","Target 1","Target 2","Risk Reward","Market Trend","Daily Confirmation"):
                    row[name]=tech.get(name)
                row.update({k:tech.get(k) for k in TECH_FIELDS if k not in {"Event Risk","Event Evidence"}})
                row["Analysis Status"]="COMPLETE" if row["_rankable"] else "TECHNICAL READY / RESEARCH PENDING"
            output.append(row)
        frame=pd.DataFrame(output)
        if frame.empty:return frame
        for c in ("Common Score /100","Technical /10","V3 Integrated /100","Data Coverage %"):
            if c not in frame:frame[c]=np.nan
        frame=frame.sort_values(["_rankable","Common Score /100","Technical /10","Exchange","Symbol"],ascending=[False,False,False,True,True]).reset_index(drop=True)
        frame.insert(0,"Rank",pd.Series(pd.NA,index=frame.index,dtype="Int64"))
        valid=frame["_rankable"].fillna(False)&frame["Common Score /100"].notna()
        frame.loc[valid,"Rank"]=range(1,int(valid.sum())+1)
        return self.enrich_report(frame.drop(columns=["_rankable"]))
