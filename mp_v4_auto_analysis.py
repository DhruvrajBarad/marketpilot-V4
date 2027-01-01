"""Single automatic live analysis pipeline. Independent of Streamlit's render thread."""
from __future__ import annotations

from datetime import datetime, timedelta
from threading import Event, RLock, Thread
from zoneinfo import ZoneInfo
import time
import os
import numpy as np
import pandas as pd
from mp_v4_freshness import evaluate_tick, candle_matches_fresh_trade, timestamp, within_window, age_seconds
from mp_v4_market import resolve_instrument
from kite_live import fetch_historical_candles
import mp_v4_analysis_core as core
from mp_v41_research import TECH_FIELDS, liquidity, momentum, regime, news_assessment, number
from mp_v41_filings import company_id, rows_for, financial_record, event_assessment, adjusted_history
from mp_v41_signal_validation import SignalArchive, MIN_SAMPLE
from mp_v42_exchange import ExchangeSources
from mp_v47_research import medium_term, evidence_review
from mp_v47_cache import warm_intraday, read as read_factor, save as save_factor, event_allows, prefetch_fundamental, decode_factor, key as factor_key

IST = ZoneInfo("Asia/Kolkata")
OHLCV = ["Open","High","Low","Close","Volume"]
PARTS = ("fundamental","news","sector")
TTL = {"fundamental":86400,"news":1800,"sector":3600}
RETRY = 300
PENDING_FUND = {"Available":False,"Score":None,"Coverage":0}
PENDING_NEWS = {"Available":False,"Score":None,"Confidence":0,"Label":"PENDING"}
PENDING_SECTOR = {"Available":False,"Score":None,"Sector":"Unknown"}

def clock():
    return datetime.now(IST)

def normal_open(now):
    return now.weekday()<5 and (9,15)<=(now.hour,now.minute)<(15,30)

def clean_history(raw):
    if raw is None or raw.empty or not set(OHLCV).issubset(raw.columns):
        return pd.DataFrame(columns=OHLCV)
    f=raw[OHLCV].apply(pd.to_numeric,errors="coerce").copy()
    ix=pd.DatetimeIndex(f.index)
    f.index=ix.tz_localize(IST) if ix.tz is None else ix.tz_convert(IST)
    f=f.loc[~f.index.duplicated(keep="last")].sort_index()
    return f.loc[np.isfinite(f).all(axis=1)&(f[OHLCV[:4]]>0).all(axis=1)&(f.Volume>=0)
                 &(f.High>=f[["Open","Low","Close"]].max(axis=1))&(f.Low<=f[["Open","High","Close"]].min(axis=1))]

def make_daily(tick, now):
    ohlc=tick.get("ohlc") or {}
    try:
        o,h,l,c,v=(float(ohlc["open"]),float(ohlc["high"]),float(ohlc["low"]),
                   float(tick["last_price"]),float(tick["volume_traded"]))
        if not np.isfinite([o,h,l,c,v]).all() or min(o,h,l,c)<=0 or v<0 or h<max(o,l) or l>o:
            return pd.DataFrame(columns=OHLCV)
    except (KeyError,TypeError,ValueError):
        return pd.DataFrame(columns=OHLCV)
    return pd.DataFrame([[o,max(h,c),min(l,c),c,v]],columns=OHLCV,index=[pd.Timestamp(now).normalize()])

def merge_intraday(hist,live,now):
    """Use completed historical 15m bars; current 15m is built only from actual WS trades."""
    if live.empty: return live
    live=clean_history(live)
    prior=hist.loc[hist.index+pd.Timedelta(minutes=15)<=pd.Timestamp(now)]
    bars=live.resample("15min",label="left",closed="left").agg(
        {"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"}).dropna(subset=OHLCV)
    # Completed history wins for overlap; live bars fill later periods.
    return pd.concat([bars,prior]).sort_index(kind="stable").loc[lambda x:~x.index.duplicated(keep="last")].tail(400)

def research_at(research,now):
    values={}; states={}
    for part,default in zip(PARTS,(PENDING_FUND,PENDING_NEWS,PENDING_SECTOR)):
        entry=research.get(part)
        # Invalid/future-dated cached entries never contribute to a score.
        try:
            value=entry.get("value") if entry else None
            expires=entry.get("expires") if entry else None
            retrieved=entry.get("retrieved") if entry else None
            expired=bool(entry and expires is not None and now>=expires)
            valid=bool(isinstance(value,dict) and expires is not None and now<expires and (retrieved is None or retrieved<=now))
            score=number(value.get("Score")) if valid else None
            coverage=number(value.get("Coverage")) if valid else None
            ready=bool(valid and value.get("Available") and score is not None and 0<=score<=10 and (part!="fundamental" or coverage is not None and 0<coverage<=100)
                       and (part!="sector" or "Coverage" not in value or coverage is not None and 0<coverage<=100))
        except (TypeError,ValueError,AttributeError):
            ready=False;expired=False;value=None
        values[part]=value if ready else default
        states[part]="READY" if ready else "REFRESH PENDING" if expired else "UNAVAILABLE" if entry else "PENDING"
    return values,states

def score_row(tech,research,now,holding=False):
    vals,states=research_at(research,now)
    f,n,s=(vals[p] for p in PARTS)
    if technical_mode:=tech.get("Mode"):
        if technical_mode=="Swing" and s.get("Score Swing") is not None:s={**s,"Score":s["Score Swing"]}
    v3=core.integrated_score_v3(tech,f,n,s)
    v4=core.master_score_v4(tech,f,n,s,holding,policy=tech.get("_calibration_profile"))
    full=all(states[p]=="READY" for p in PARTS) and v4["Coverage"]>=70 and v3["Coverage"]>=80 and f.get("Financial Model")!="UNKNOWN" and ((number(s.get("Coverage")) or 0) if s.get("Coverage") is not None else 100)>=100
    technical=number(tech.get("Score"))
    rankable=technical is not None and 0<=technical<=10 and v4["Earned Points"] is not None
    full=full and rankable and not n.get("Targeted Check Pending") and not n.get("Targeted Source Unavailable")
    missing=[p.title()+": "+state for p,state in states.items() if state!="READY"]
    if not rankable:missing.insert(0,"Technical: INVALID / UNAVAILABLE")
    raw_f=(research.get("fundamental") or {}).get("value") or {}
    # Disclose which criteria were missing even for cached V4.8 research.
    fund_missing=raw_f.get("Missing Parameters")
    invalid=raw_f.get("Invalid Parameters",[])
    if fund_missing is None and raw_f.get("Metrics"):
        from mp_v41_fundamental import missing_from_metrics
        fund_missing,invalid=missing_from_metrics(raw_f["Metrics"],raw_f.get("Financial Model"))
    if states["fundamental"]!="READY" and not raw_f.get("Metrics"):missing.append("Fundamental: metrics not yet retrieved")
    if raw_f.get("Financial Model")=="UNKNOWN":missing.append("Official industry classification unavailable; generic criteria only")
    if fund_missing:missing.append("Fundamental metrics: "+", ".join(fund_missing))
    if invalid:missing.append("Invalid metrics: "+", ".join(invalid))
    technical_missing=[k for k in ("RSI","ADX","ATR","RVOL","EMA20","EMA50") if number(tech.get(k)) is None]
    if technical_missing:missing.append("Technical indicators: "+", ".join(technical_missing))
    raw_n=(research.get("news") or {}).get("value") or {}
    if raw_n.get("Targeted Check Pending"):missing.append("News: targeted check pending (archive and broad-feed evidence only)")
    if raw_n.get("Targeted Source Unavailable"):missing.append("News: targeted source unavailable; cached/broad evidence only")
    if states["news"]!="READY" and raw_n.get("Method"):missing.append("News reason: "+str(raw_n["Method"]))
    if states["news"]=="READY" and not n.get("Latest Publication"):missing.append("News publication timestamp")
    if states["sector"]=="READY" and s.get("Coverage")==50:missing.append("Sector benchmark unavailable; broad-market relative-strength proxy (50% factor coverage)")
    if states["fundamental"]=="READY" and not f.get("Provider Updated Time"):missing.append("Fundamental provider update timestamp")
    action=v4["Action"]
    liquid=tech.get("Liquidity Status","UNAVAILABLE")
    event=n.get("Event Risk","UNAVAILABLE")
    corporate=tech.get("Corporate Action Status","UNAVAILABLE")
    # Explain evidence separately from the score; no calibrated probability.
    confidence=round(.55*v4["Coverage"]+.20*(f.get("Coverage") or 0)+.15*(n.get("Confidence") or 0)+
                     (5 if f.get("Filing Published") and (f.get("Filing Facts Count") or 0)>=3 else 0)+(5 if liquid in {"OK","HISTORICAL TURNOVER OK / DEPTH NOT LIVE"} else 0),1)
    hard_risk=liquid in {"LOW TURNOVER","WIDE SPREAD"} or "MATERIAL RISK" in event or "CORPORATE ACTION REVIEW" in event or "REVIEW" in corporate or tech.get("Level Status") in {"LEVELS UNAVAILABLE","WIDE RISK DISTANCE"}
    if hard_risk and action in {"STRONG BUY","BUY WATCH"}:action="HOLD"
    quality_review=evidence_review(tech,f,n,now)
    confirmation="REVIEW"
    if not full:confirmation="DATA INCOMPLETE"
    elif hard_risk:confirmation="RISK FILTER"
    elif action in {"STRONG BUY","BUY WATCH"} and tech.get("Timeframe Confirmation")=="ALIGNED" and tech.get("Signal")=="BUY SETUP" and (liquid=="OK" or tech.get("_stable_research") and liquid=="HISTORICAL TURNOVER OK / DEPTH NOT LIVE") and event!="UNAVAILABLE" and "UPCOMING" not in event and confidence>=70 and f.get("Filing Published") and (f.get("Filing Facts Count") or 0)>=3 and tech.get("Market Regime") not in {"BEARISH","HIGH VOLATILITY"} and tech.get("Level Status")!="RESISTANCE BEFORE T1":
        confirmation="CONFIRMED"
    if confirmation=="CONFIRMED" and quality_review:confirmation="EVIDENCE REVIEW"
    if action=="STRONG BUY" and confirmation!="CONFIRMED":action="BUY WATCH"
    # Post-market recommendations are always research/watchlists, not live confirmations.
    fm=f.get("Metrics") or {}
    return {"Technical /10":tech.get("Score"),"V3 Integrated /100":v3["Score"],"V3 Coverage %":v3["Coverage"],
            "V3 Signal":v3["Signal"],"Fundamental /10":f.get("Score"),"Fundamental Coverage %":f.get("Coverage"),
            "News /10":n.get("Score"),"News Sentiment":n.get("Label"),"News Confidence %":n.get("Confidence"),"News Coverage Method":raw_n.get("News Coverage Method","UNAVAILABLE"),
            "Sector /10":s.get("Score"),"Sector Coverage %":s.get("Coverage",100 if s.get("Available") else 0),"Sector":s.get("Sector"),"AI Consistency /10":v4["AI"]["Score"],
            "Common Score /100":v4["Score"],"Data Coverage %":v4["Coverage"],
            "Rank Score /100":v4["Earned Points"] if rankable else None,"Rank Status":"FULL" if full else "PARTIAL / RESEARCH ONLY" if rankable else "UNRANKED",
            "Missing Parameters":"; ".join(missing) or "None reported","Fundamental missing metrics":", ".join(fund_missing or []),"Fundamental invalid metrics":", ".join(invalid or []),
            "Points breakdown":" · ".join(f"{k} {v:.2f}" for k,v in v4["Points"].items()),"_partial_rankable":rankable,
            "Recommendation":action if full else "HOLD – DATA INCOMPLETE" if holding else "AVOID – DATA INCOMPLETE",
            "Research Status":"READY" if full else "PARTIAL / PENDING",
            "Fundamental Status":states["fundamental"],"News Status":states["news"],"Sector Status":states["sector"],
            "Fundamental source":f.get("Data Source","Unavailable"),
            "Fundamental retrieved":f.get("Retrieved UTC"),"Reporting period":f.get("Statement Period"),
            "Provider update time":f.get("Provider Updated Time"),"News method":n.get("Method"),
            "News latest publication":n.get("Latest Publication"),"FinBERT Headlines":n.get("FinBERT Headlines"),"Eligible News Headlines":n.get("Eligible News Headlines"),"News sources":n.get("Sources"),
            "Sector method":s.get("Method"),"Data Confidence /100":confidence,"Trade Confirmation":confirmation,
            "Research Review":quality_review or "NO ADDITIONAL FLAG", "Statement Basis":f.get("Statement Basis"),
            "Earnings Quality":f.get("Earnings Quality"),"Annual EPS Growth Variability %":f.get("Annual EPS Growth Variability %"),
            "Event Risk":event,"Event Evidence":n.get("Event Evidence"),"Filing Published":f.get("Filing Published"),"Filing URL":f.get("Filing URL"),
            "Filing Evidence":f.get("Filing Evidence"),"Filing Facts Count":f.get("Filing Facts Count"),"Financial Model":f.get("Financial Model"),"Classification Source":(f.get("Profile") or {}).get("classification_source") or "Provider / filing" if (f.get("Profile") or {}).get("sector") else "UNAVAILABLE","Profit Margin Basis":f.get("Profit Margin Basis"),"Free Cash Flow Basis":f.get("Free Cash Flow Basis"),
            "Recovered financial metrics":"; ".join(f"{k}: {v}" for k,v in (f.get("Recovered Financial Metrics") or {}).items()),"Piotroski F-Score":fm.get("Piotroski F-Score"),"EPS TTM":fm.get("EPS TTM"),"Book Value Per Share":fm.get("Book Value Per Share"),
            "Institutional Holding %":fm.get("Institutional Holding %"),"Promoter Holding %":fm.get("Promoter Holding %"),"Pledged %":fm.get("Pledged %"),
            "ROE":fm.get("ROE"),"ROCE":fm.get("ROCE"),"Revenue YoY":fm.get("Revenue YoY"),"Profit YoY":fm.get("Profit YoY"),
            "Revenue QoQ":fm.get("Revenue QoQ"),"Profit QoQ":fm.get("Profit QoQ"),
            "GNPA %":fm.get("GNPA %"),"NNPA %":fm.get("NNPA %"),"NIM %":fm.get("NIM %"),"Capital Adequacy %":fm.get("Capital Adequacy %"),
            "AI notes":"; ".join(v4["AI"]["Notes"]),
            "Calibration Profile":(tech.get("_calibration_profile") or {}).get("id","BASELINE"),"Calibration Weightage":", ".join(f"{k} {v}%" for k,v in (tech.get("_calibration_profile") or {}).get("weights",{}).items()),"Research scored at":now.isoformat(timespec="seconds"),"_rankable":full}

class AutoAnalysisRun:
    """History warm-up, technical scoring, and bounded external research have separate workers."""
    def __init__(self,manager,api_key,access,subscribed,master,mode,calendar=normal_open,aliases=None,
                 now_fn=clock,history_fn=fetch_historical_candles,cache=None):
        self.manager=manager; self.api_key=api_key; self.access=access; self.mode=mode
        self.open=calendar; self.now=now_fn; self.history_fn=history_fn; self.cache=cache
        self.master=master.copy(); self.aliases=aliases or {}
        self.items={int(r["instrument_token"]):{"Exchange":str(r["exchange"]),"Symbol":str(r["tradingsymbol"]),
                      "Name":str(r.get("name") or r["tradingsymbol"]),"Exchange Code":str(r.get("exchange_token") or ""),"ISIN":str(r.get("isin") or ""),"Official Sector":str(r.get("official_sector") or "") if pd.notna(r.get("official_sector")) else "",
                      "Official Name":str(r.get("official_company_name") or "") if pd.notna(r.get("official_company_name")) else "",
                      "Classification Source":str(r.get("classification_source") or "") if pd.notna(r.get("classification_source")) else "",
                      "Instrument Series":str(r.get("instrument_series") or "EQ"),"Intraday Eligible":bool(r.get("intraday_eligible",True))}
                    for r in subscribed.to_dict("records")}
        for item in self.items.values():
            if not item["ISIN"] or item["ISIN"].lower()=="nan":
                identities,_=rows_for("company_identity",item,self.now())
                ids={str(r.get("isin","")).upper() for r in identities if r.get("isin")}
                if len(ids)==1:item["ISIN"]=next(iter(ids))
        # Share verified industry metadata across listings only by exact ISIN.
        by_isin={i["ISIN"]:i for i in self.items.values() if i.get("ISIN") and i["ISIN"].lower()!="nan" and i.get("Official Sector")}
        for item in self.items.values():
            source=by_isin.get(item.get("ISIN"))
            if source and not item.get("Official Sector"):
                for k in ("Official Sector","Official Name","Classification Source"):item[k]=source.get(k,"")
        self.tokens=list(self.items)
        self.signal_archive=SignalArchive(self.cache,self.api_key) if self.cache else None
        self.stats_cache=({},{});self.stats_time=None;self.breadth_cache={};self.breadth_time=None
        self.benchmarks={};self.regimes={};self.company_cache={};self.company_claimed=set()
        self.lock=RLock(); self.index_lock=RLock(); self.prefetch_lock=RLock(); self.prefetched_fundamentals=None; self.prefetch_attempted=False; self.cache_primed=False; self.stop_event=Event(); self.threads=[]
        self.exchange_sources=ExchangeSources(cache,self.items,self.stop_event) if cache is not None else None
        self.replay_stats={};self.replay_claimed=set();self.replay_action_seen=set();self.validation_claimed=set()
        self.history={}; self.history_retry={}; self.history_errors={}; self.index_history={}; self.index_tokens={}
        self.tech={}; self.tech_errors={}; self.research={}; self.research_claimed=set(); self.research_part_claimed=set(); self.news_targeted=set(); self.research_errors={}
        self.rows={}; self.archive={}; self.broad={}; self.broad_day=None; self._running_since=self.now()
    def start(self):
        for name,fn in (("history",self._history_loop),("technical",self._technical_loop),
                        ("fundamental",lambda:self._research_loop(only_part="fundamental")),("news",lambda:self._research_loop(only_part="news")),("sector",lambda:self._research_loop(only_part="sector")),("sources",self._source_loop),("validation",self._validation_loop)):
            t=Thread(target=fn,name="MarketPilot-"+name,daemon=True); self.threads.append(t); t.start()
    def _source_loop(self):
        if self.exchange_sources is None:return
        self.exchange_sources.load()
        while not self.stop_event.is_set():
            active,now,_=self._active()
            if active and self.exchange_sources.refresh(now):
                if hasattr(self,"urgent_alerts"):
                    # Regular filings/news still refresh on normal per-symbol TTL.
                    # Do not expire an entire universe after any successful bulk request.
                    self.stop_event.wait(300);continue
                with self.lock:
                    # Invalidate earlier fundamental and news research when new official evidence arrives.
                    for token,parts in self.research.items():
                        for part in ("fundamental","news"):
                            if part in parts:parts[part]={**parts[part],"expires":now}
                    self.company_cache.clear()
                    self.replay_claimed.clear()
            self.stop_event.wait(300)
    def core_warmup_complete(self):
        """Attempted coverage, not a claim every source is available."""
        with self.lock:
            return all((t in self.history or t in self.history_errors)
                       and all(p in self.research.get(t,{}) for p in PARTS)
                       and (getattr(self,"simple_research",False) or not (self.research.get(t,{}).get("news",{}).get("value") or {}).get("Targeted Check Pending")) for t in self.tokens)
    def _resolve_archived(self,token,h,now):
        """Validation is auxiliary: never delay publication of a warmed stock."""
        item=self.items[token]
        frame=h.get("daily") if self.mode=="Swing" else h.get("intraday")
        if frame is None or frame.empty:return
        action=h.get("factors",{}).get("Corporate Action Status","UNVERIFIED PRICE BASIS")
        identity=item["Exchange"]+":"+item["Symbol"]
        if self.signal_archive:
            try:self.signal_archive.evaluate(identity,self.mode,frame,now,action)
            except Exception:pass
        if getattr(self,"calibration",None) and not hasattr(self.calibration,"review"):
            try:self.calibration.resolve(self.mode,identity,frame,now,self.open,action)
            except Exception:pass
    def _validation_loop(self):
        if self.cache is None:return
        from mp_v42_replay import replay_metrics,load_or_replay
        last_calibration_check=None
        while not self.stop_event.is_set():
            active,now,_=self._active()
            if not active:
                self.stop_event.wait(2);continue
            # Actual live observations are collected even during warm-up; the
            # expensive fitting/replay work waits for the core report.
            cal=getattr(self,"calibration",None)
            if cal and not hasattr(cal,"review") and not getattr(self,"is_post",False) and (cal.last_capture is None or (now-cal.last_capture).total_seconds()>=60):
                cal.last_capture=now
                try:
                    from mp_v44_calibration import capture_run
                    capture_run(self,now)
                except Exception:pass
            warmed=self.core_warmup_complete()
            post=bool(getattr(self,"is_post",False))
            if cal and hasattr(cal,"review"):
                try:
                    cal.review(self,now,warmed);self.calibration_review_error=None
                except Exception as exc:self.calibration_review_error=type(exc).__name__
            if warmed and self.signal_archive and (self.stats_time is None or (now-self.stats_time).total_seconds()>=300):
                try:self.stats_cache=self.signal_archive.metrics(self.mode)
                except Exception:pass
                self.stats_time=now
            # Resolve actual archived observations after history is published.
            # One symbol per iteration, paced to yield CPU/DB capacity.
            with self.lock:
                token=next((t for t in self.history if t not in self.validation_claimed),None)
                if token is not None:
                    self.validation_claimed.add(token);h=self.history[token].copy()
            if token is not None:
                self._resolve_archived(token,h,now)
                self.stop_event.wait(.15 if warmed else .5)
                continue
            # Historical simulations are secondary; default only after close,
            # after the report's initial complete attempted coverage.
            if not warmed or not (post or os.getenv("MP_REPLAY_DURING_MARKET","0")=="1"):
                self.stop_event.wait(3);continue
            if cal and not hasattr(cal,"review") and (last_calibration_check is None or last_calibration_check!=now.date()):
                last_calibration_check=now.date()
                try:self.calibration_state=cal.update(self.mode,now)
                except Exception:pass
            with self.lock:
                candidate=next((t for t in self.history if t not in self.replay_claimed),None)
                if candidate is not None:
                    self.replay_claimed.add(candidate);h=self.history[candidate].copy()
            if candidate is None:
                self.stop_event.wait(3);continue
            item=self.items[candidate];frame=h["daily"] if self.mode=="Swing" else h["intraday"]
            try:result=load_or_replay(self.cache,self.api_key,item,self.mode,frame,now,self.exchange_sources)
            except Exception:result=replay_metrics([],reason="REPLAY UNAVAILABLE")
            with self.lock:self.replay_stats[candidate]=result
            self.stop_event.wait(.25)
    def stop(self):
        self.stop_event.set()
    def _active(self):
        status,_,ticks,tokens=self.manager.snapshot()
        now=self.now()
        return bool(not self.stop_event.is_set() and status=="CONNECTED" and self.open(now) and tokens),now,ticks
    def _fetch(self,token,days,interval):
        if self.stop_event.is_set(): raise RuntimeError("Analysis stopped")
        return clean_history(self.history_fn(self.api_key,self.access,int(token),days=days,interval=interval))
    def _daily(self,token,now):
        # Use only finalized prior-session daily candles from the persistent cache.
        session=self.open.completed(now) if hasattr(self.open,"completed") else None
        ckey=None
        if self.cache and session and session.day<now.date():
            item=self.items.get(token,{})
            identity=[int(token),item.get("Exchange","INDEX"),item.get("Symbol","INDEX")]
            ckey=self.cache.history_key(self.api_key,identity,"day",session)
            cached=self.cache.read_history(ckey)
            if cached is not None:
                cached=clean_history(cached)
                cached=cached.loc[cached.index.date<=session.day]
                if len(cached)>=60 and cached.index[-1].date()==session.day:return cached
        from mp_v47_cache import extend_daily
        f=extend_daily(self,token,identity,session,now) if ckey else None
        if f is None:f=self._fetch(token,420,"day")
        if f.empty:return f
        f=f.loc[f.index.date<now.date()]
        if ckey and len(f)>=60 and f.index[-1].date()==session.day:self.cache.save_history(ckey,f)
        return f
    def _index_token(self,ticker):
        # Master/aliases are immutable for this run: resolve each benchmark
        # once rather than scanning the entire Kite instrument master per stock.
        with self.index_lock:
            if ticker not in self.index_tokens:
                self.index_tokens[ticker]=resolve_instrument(self.master,ticker,self.aliases)[0]
            return self.index_tokens[ticker]

    def _read_index(self,ticker,period="6mo",interval="1d"):
        token=self._index_token(ticker)
        if token is None: return pd.DataFrame()
        now=self.now(); key=(token,now.date())
        # Shared benchmark requests are coalesced; failures are also cached briefly.
        with self.index_lock:
            cached=self.index_history.get(key)
            if cached is not None and now<cached[1]: return cached[0]
            try: f=self._daily(token,now)
            except Exception: f=pd.DataFrame()
            self.index_history[key]=(f,now+timedelta(seconds=3600 if not f.empty else RETRY))
            return f
    def _broad_for_day(self,now):
        if self.broad_day==now.date(): return
        with self.lock: self.broad={}
        for ex,ticker in (("NSE","^NSEI"),("BSE","^BSESN")):
            try:
                f=self._read_index("NIFTY 500" if ex=="NSE" else "BSE 500")
                if f.empty:f=self._read_index(ticker)
                self.benchmarks[ex]=f;self.regimes[ex]=regime(f)
                c=f.Close
                if len(c)<55: continue
                trend="BULLISH" if c.iloc[-1]>c.ewm(span=20,adjust=False).mean().iloc[-1]>c.ewm(span=50,adjust=False).mean().iloc[-1] else "NOT BULLISH"
                with self.lock: self.broad[ex]=trend
            except Exception:
                with self.lock: self.broad[ex]="UNKNOWN"
        self.broad_day=now.date()
    def _history_loop(self):
        cursor=0;warmed_since_repair=0;simple_round=0;fresh_bucket=None;fresh_pool=set()
        while not self.stop_event.is_set():
            active,now,ticks=self._active()
            if not active:
                self.stop_event.wait(1); continue
            if not getattr(self,"stable_research",False) and not any(evaluate_tick(ticks.get(t),now)["trade_fresh"] for t in self.tokens):
                self.stop_event.wait(1); continue
            self._broad_for_day(now)
            if getattr(self,"stable_research",False) and self.mode=="Intraday" and warmed_since_repair>=12:
                self._catch_up(now,priority_only=True);warmed_since_repair=0
            found=False
            sequence=self.tokens
            # First warm the freshest tradable listings where possible.
            # Every eighth request retains round-robin fairness for quiet stocks.
            if getattr(self,"simple_research",False) and ticks and simple_round%8!=7:
                bucket=int(now.timestamp())//5
                if bucket!=fresh_bucket:
                    fresh_bucket=bucket;fresh_pool={t for t in self.tokens if evaluate_tick(ticks.get(t),now)["trade_fresh"]}
                with self.lock:
                    pending=[t for t in self.tokens if not (self.history.get(t) and self.history[t]["day"]==now.date() and (self.mode=="Swing" or len(self.history[t].get("intraday",()))>=60)) and not (self.history_retry.get(t) and now<self.history_retry[t])]
                fresh=[t for t in pending if t in fresh_pool]
                if fresh:sequence=fresh
            simple_round+=1
            for _ in sequence:
                if self.stop_event.is_set(): return
                token=sequence[cursor%len(sequence)]; cursor+=1
                with self.lock:
                    old=self.history.get(token); retry=self.history_retry.get(token)
                if old and old["day"]==now.date() and (self.mode=="Swing" or len(old["intraday"])>=60): continue
                if retry and now<retry: continue
                # Once the live universe has a fresh trade, warm every mapped
                # constituent; a quiet stock is not forgotten, but never ranked
                # before its own fresh live trade.
                found=True
                try:
                    daily=old["daily"] if old and old["day"]==now.date() else self._daily(token,now)
                    if len(daily)<60: raise ValueError("Daily warm-up requires 60 completed candles")
                    intraday=pd.DataFrame();five=pd.DataFrame()
                    if self.mode=="Intraday":
                        requested_at=self.now()
                        intraday=warm_intraday(self,token,requested_at,"15minute",45 if getattr(self,"simple_research",False) else 90 if self.cache is not None else 14)
                        if len(intraday)<60: raise ValueError("Intraday warm-up requires 60 completed candles")
                        if not getattr(self,"stable_research",False):
                            try:
                                five=warm_intraday(self,token,requested_at,"5minute",7)
                            except Exception:five=pd.DataFrame()
                    item=self.items[token]
                    if old and old["day"]==now.date() and old.get("factors"):
                        action=old["factors"].get("Corporate Action Status","UNVERIFIED PRICE BASIS")
                    else:daily,action=adjusted_history(daily,item,now,self.exchange_sources)
                    intraday,_=adjusted_history(intraday,item,now,self.exchange_sources)
                    five,_=adjusted_history(five,item,now,self.exchange_sources)
                    # Price-based factors cached once per warm-up.
                    factors={**momentum(daily,self.benchmarks.get(item["Exchange"])),
                             **(medium_term(daily,self.benchmarks.get(item["Exchange"])) if self.mode=="Swing" else {}),
                             **liquidity({},daily,post=True),"Corporate Action Status":action}
                    if self.stop_event.is_set(): return
                    with self.lock:
                        self.history[token]={"day":now.date(),"daily":daily,"intraday":intraday,"five":five,"factors":factors}
                        self.history_errors.pop(token,None); self.history_retry.pop(token,None)
                    warmed_since_repair+=1
                    if getattr(self,"simple_research",False):
                        try:self._technical_one(token)
                        except Exception as exc:
                            with self.lock:self.tech_errors[token]=f"{type(exc).__name__}: {exc}"[:150]
                except Exception as exc:
                    with self.lock:
                        self.history_errors[token]=f"{type(exc).__name__}: {exc}"[:150]
                        self.history_retry[token]=self.now()+timedelta(seconds=RETRY)
                break
            if not found:
                repaired=getattr(self,"stable_research",False) and self.mode=="Intraday" and self._catch_up(now)
                self.stop_event.wait(.1 if repaired else 2)
    def _publish(self,token,now):
        tech=self.tech.get(token)
        if tech and tech.get("Score") is not None:
            row=score_row(tech,self.research.get(token,{}),now)
            self.rows[token]=row
            if self.mode=="Swing" and row["_rankable"] and within_window(age_seconds(now,tech.get("Score trade time"))):
                tick=self.manager.tick_snapshot(token)
                if self.manager.snapshot()[0]=="CONNECTED" and evaluate_tick(tick,now,self.open(now))["trade_fresh"]:
                    item=self.items[token]
                    self.archive[token]={"ticker":item["Symbol"]+(".NS" if item["Exchange"]=="NSE" else ".BO"),
                        "available_at":row["Research scored at"],"common_score":row["Common Score /100"],
                        "coverage":row["Data Coverage %"],"source":"MarketPilot V4 Automatic Master · Swing"}
    def _technical_loop(self):
        while not self.stop_event.is_set():
            active,now,ticks=self._active()
            if not active:
                self.stop_event.wait(1); continue
            # All warmed subscribed instruments in round-robin, independent of external research.
            for token in self.tokens:
                if self.stop_event.is_set(): return
                try: self._technical_one(token)
                except Exception as exc:
                    with self.lock: self.tech_errors[token]=f"{type(exc).__name__}: {exc}"[:150]
            if getattr(self,"stable_research",False) and self.mode=="Intraday":
                try:self._refresh_sectors(self.now())
                except Exception:pass
            self.stop_event.wait(1)
    def _technical_one(self,token):
        now=self.now()
        if not self.open(now): return
        tick=self.manager.tick_snapshot(token)
        if not evaluate_tick(tick,now)["trade_fresh"]: return
        with self.lock:
            h=self.history.get(token); old=self.tech.get(token); broad=self.broad.get(self.items[token]["Exchange"],"UNKNOWN")
        if not h or h["day"]!=now.date() or (self.mode=="Intraday" and len(h["intraday"])<60): return
        if self.mode=="Swing":
            ohlc=tick.get("ohlc") or {}
            # Fast path: quote heartbeats (or identically priced trades without changed
            # session OHLCV) do not construct frames or rerun indicators.
            input_key=(now.date(),ohlc.get("open"),ohlc.get("high"),ohlc.get("low"),
                       tick.get("last_price"),tick.get("volume_traded"),broad)
            if old and old.get("_input_key")==input_key:
                with self.lock:
                    old["Score trade time"]=timestamp(tick["last_trade_time"])
                    self.tech_errors.pop(token,None)
                return
            live=make_daily(tick,now)
            if live.empty:
                with self.lock: self.tech_errors[token]="NO_CANDLE: fresh daily OHLC/volume unavailable"
                return
            raw=pd.concat([h["daily"],live]); candle=live.index[-1]; live_stamp=timestamp(tick["last_trade_time"])
        else:
            input_key=None
            tick,live=self.manager.tick_and_candles(token); now=self.now()
            if live.empty or not candle_matches_fresh_trade(live.index[-1],tick,now,self.open(now)):
                with self.lock: self.tech_errors[token]="NO_CANDLE: current trade minute unavailable"
                return
            raw=merge_intraday(h["intraday"],live,now); candle=raw.index[-1]; live_stamp=timestamp(tick["last_trade_time"])
        # Signature includes bar contents and broad confirmation; quote heartbeats alone don't recalculate.
        row=raw.iloc[-1]
        signature=(str(candle),*(float(row[c]) for c in OHLCV),broad)
        if self.mode=="Intraday":
            signature+=(str(live.index[-1]),float(live.iloc[-1]["Volume"]),)
        if old and old.get("_signature")==signature:
            # Same price/candle evidence and same calculation, but a new validated trade can refresh its age.
            with self.lock:
                old["Score trade time"]=live_stamp
                self.tech_errors.pop(token,None)
            return
        item=self.items[token]
        five=h.get("five")
        if self.mode=="Intraday" and not live.empty:
            from mp_v41_research import resample
            f=resample(live,"5min")
            five=pd.concat([five,f]) if five is not None and not five.empty else f
            five=five.sort_index().loc[lambda x:~x.index.duplicated(keep="first")]
        tech,err=core.analyze_stock(item["Symbol"],item["Exchange"],"1y" if self.mode=="Swing" else "14d",
                       "1d" if self.mode=="Swing" else "15m",self.mode,broad,raw_override=raw,
                       daily_override=h["daily"],now_fn=self.now,open_fn=self.open,include_chart=False,five_override=five)
        # Re-validate the actual analyzed input after calculation.
        finish=self.now()
        if self.stop_event.is_set() or not evaluate_tick(tick,finish,self.open(finish))["trade_fresh"]: return
        with self.lock:
            if tech is None:
                self.tech_errors[token]=str(err)[:150]; return
            tech.pop("Chart",None)
            tech.update(h.get("factors",{}))
            tech.update(liquidity(tick,None,traded_value=tech.get("Average Traded Value")))
            tech["Market Regime"]=self.regimes.get(item["Exchange"],"UNKNOWN")
            tech.update({"_signature":signature,"_input_key":input_key,"Score trade time":live_stamp,"Candle time":candle,
                         "Analyzed At IST":finish.isoformat(timespec="seconds")})
            self.tech[token]=tech; self.tech_errors.pop(token,None)
            self._publish(token,finish)
    def _due_part(self,token,now):
        entries=self.research.get(token,{})
        for part in PARTS:
            if part not in entries: return part
        due=[p for p in PARTS if now>=entries[p]["expires"]]
        return min(due,key=lambda p:entries[p]["expires"]) if due else None
    def _install_research_entry(self,token,part,entry,now):
        """Caller holds run lock. Re-evaluate sector when better identity
        metadata arrives, including cross-list/company-cache reuse."""
        entries=self.research.setdefault(token,{})
        if part=="fundamental":
            item=self.items[token]
            prior=(entries.get("fundamental",{}).get("value",{}).get("Profile") or {}).get("sector") or item.get("Official Sector")
            current=(entry["value"].get("Profile") or {}).get("sector") or item.get("Official Sector")
            if current and current!=prior and "sector" in entries:
                entries["sector"]={**entries["sector"],"expires":now}
        entries[part]=entry

    def _cached_fundamental_valid(self,entry,item,event,now):
        if not entry or not event_allows(entry,event,"fundamental",now):return False
        try:
            local,_=rows_for("financial_filings",item,now)
            automatic=self.exchange_sources.matching("financial_filings",item,now) if self.exchange_sources else []
            cutoff=pd.Timestamp(entry["value"].get("Filing Published") or entry["retrieved"])
            if cutoff.tzinfo is None:cutoff=cutoff.tz_localize(IST)
            return not any(pd.Timestamp(r["published_at"])>cutoff for r in local+automatic)
        except Exception:return False

    def _prime_cached_fundamentals(self,now):
        """Hydrate actual reusable values for the whole universe before slow
        per-symbol requests. Runs once via existing worker, not Streamlit.
        No per-stock provider requests; release the run lock between companies."""
        if self.cache_primed:return
        with self.prefetch_lock:
            if self.cache_primed:return
            if not self.prefetch_attempted:
                self.prefetched_fundamentals=prefetch_fundamental(self.cache,self.api_key)
                self.prefetch_attempted=True
            payloads=self.prefetched_fundamentals
            if payloads:
                from mp_v41_fundamental import upgrade_cached_fundamental
                for token,item in self.items.items():
                    if self.stop_event.is_set():break
                    payload=payloads.get(factor_key(self.api_key,company_id(item),"fundamental",self.mode))
                    if not payload:continue
                    stamp=self.now()
                    cached=decode_factor(payload,"fundamental",self.mode,stamp)
                    if not cached:continue
                    meta={"sector":item.get("Official Sector"),"shortName":item.get("Official Name"),"classification_source":item.get("Classification Source")}
                    cached={**cached,"value":upgrade_cached_fundamental(cached["value"],meta)}
                    if not cached["value"].get("Available"):continue
                    with self.lock:
                        event=dict(getattr(self,"urgent_alerts",{}).get(token,{}))
                    if not self._cached_fundamental_valid(cached,item,event,stamp):continue
                    with self.lock:
                        # A new material event while checking filings supersedes it.
                        if "fundamental" in self.research.get(token,{}) or not event_allows(cached,getattr(self,"urgent_alerts",{}).get(token),"fundamental",self.now()):continue
                        self._install_research_entry(token,"fundamental",cached,stamp)
                        self._publish(token,stamp)
            self.cache_primed=True

    def _select_research(self,now,ticks,prefer_sector=False,only_part=None):
        # The production workers own independent factors. A slow source never
        # claims an entire listing or blocks a different factor.
        if only_part:
            return self._select_lane(now,only_part)
        with self.lock:
            candidates=[]
            # Reserve one of the two workers for ordinary universe coverage
            # when urgent headlines arrive in batches. Entry risk is blocked
            # immediately for every affected symbol, even while queued.
            alerts=getattr(self,"urgent_alerts",{})
            urgent_inflight=any(t in self.research_claimed and e.get("pending")
                                and now<pd.Timestamp(e["until"]) for t,e in alerts.items())
            if not urgent_inflight:
                for token,event in alerts.items():
                    identity=(company_id(self.items[token]),"news")
                    if event.get("pending") and now<pd.Timestamp(event["until"]) and now>=getattr(self,"urgent_news_retry",{}).get(token,now) and token not in self.research_claimed and identity not in self.company_claimed:
                        self.research_claimed.add(token);self.company_claimed.add(identity);return token,"news"
            for position,token in enumerate(self.tokens):
                if token in self.research_claimed: continue
                entries=self.research.get(token,{})
                sector=entries.get("sector")
                sector_due=(not sector or now>=sector["expires"])
                # Reserve existing capacity for fast Zerodha/sector scoring.
                # Unavailable news or fundamentals must not block sector work.
                part="sector" if prefer_sector and token in self.history and sector_due else self._due_part(token,now)
                if part:
                    if part=="news":
                        if now<getattr(self,"urgent_news_retry",{}).get(token,now):continue
                        if urgent_inflight and alerts.get(token,{}).get("pending") and now<pd.Timestamp(alerts[token]["until"]):continue
                    identity=(company_id(self.items[token]),part)
                    if part!="sector" and identity in self.company_claimed:continue
                    cached=self.company_cache.get(identity)
                    if part!="sector" and cached and now<cached["expires"] and event_allows(cached,alerts.get(token),part,now):
                        self._install_research_entry(token,part,cached,now)
                        self._publish(token,now)
                        continue
                    # Fundamentals/news may be prepared even for quiet constituents.
                    # Sector calculations need the instrument's Zerodha daily history
                    # (or an attempted history fetch that failed).
                    if part=="sector" and token not in self.history and token not in self.history_errors:
                        continue
                    e=self.research.get(token,{}).get(part)
                    candidates.append((0 if prefer_sector and part=="sector" else 1,bool(e), e["expires"] if e else self._running_since,
                                       position,token,part))
            if not candidates: return None
            _,_,_,_,token,part=min(candidates)
            self.research_claimed.add(token)
            if part!="sector":self.company_claimed.add((company_id(self.items[token]),part))
            return token,part
    def _select_lane(self,now,part):
        with self.lock:
            candidates=[]
            alerts=getattr(self,"urgent_alerts",{})
            for pos,token in enumerate(self.tokens):
                item=self.items[token];identity=(company_id(item),part)
                if (token,part) in self.research_part_claimed or part!="sector" and identity in self.company_claimed:continue
                if part=="sector" and token not in self.history and token not in self.history_errors:continue
                entry=self.research.get(token,{}).get(part)
                alert=alerts.get(token,{})
                urgent=part=="news" and alert.get("pending") and now<pd.Timestamp(alert["until"])
                if urgent and now<getattr(self,"urgent_news_retry",{}).get(token,now):continue
                simple=getattr(self,"simple_research",False)
                buy_candidate=self.rows.get(token,{}).get("Recommendation") in {"BUY WATCH","STRONG BUY"}
                target_due=part=="news" and entry is not None and (identity not in self.news_targeted or bool(entry.get("value",{}).get("Targeted Check Pending"))) and (not simple or buy_candidate)
                if not urgent and not target_due and entry and now<entry["expires"]:continue
                cached=self.company_cache.get(identity)
                if part=="news" and cached and any(pd.Timestamp(h["Published UTC"])>pd.Timestamp(cached["retrieved"]) for h in getattr(self,"bulk_headlines",{}).get(token,[]) if h.get("Published UTC")):
                    cached=None
                if part!="sector" and not urgent and cached and now<cached["expires"] and event_allows(cached,alert,part,now) and (not target_due or not cached.get("value",{}).get("Targeted Check Pending") and identity in self.news_targeted):
                    self._install_research_entry(token,part,cached,now);self._publish(token,now)
                    continue
                # Sweep the universe's local news evidence before doing per-stock
                # HTTP lookups; urgent events always outrank either pass.
                priority=0 if urgent else 1 if simple and buy_candidate and (entry is None or target_due) else 2 if simple and entry is None else 1 if entry is None else 2 if target_due else 3
                candidate=bool(self.tech.get(token,{}).get("Signal")=="BUY SETUP")
                candidates.append((priority,not candidate if priority==2 else False,entry["expires"] if priority==3 and entry else self._running_since,pos,token))
            if not candidates:return None
            token=min(candidates)[-1]
            self.research_part_claimed.add((token,part));self.research_claimed.add(token)
            if part!="sector":self.company_claimed.add((company_id(self.items[token]),part))
            return token,part

    def _research_ready(self,active,now,ticks):
        return active and any(evaluate_tick(ticks.get(t),now)["trade_fresh"] for t in self.tokens)
    def _research_loop(self,prefer_sector=False,only_part=None):
        while not self.stop_event.is_set():
            active,now,ticks=self._active()
            if not self._research_ready(active,now,ticks):
                self.stop_event.wait(2); continue
            try:
                if only_part in (None,"fundamental"):self._prime_cached_fundamentals(now)
                if only_part=="news" and hasattr(self,"_prime_news_journal"):self._prime_news_journal(now)
            except Exception:
                # The existing per-item cache/provider path is still available.
                if only_part in (None,"fundamental"):self.cache_primed=True
            now=self.now()
            chosen=self._select_research(now,ticks,prefer_sector=prefer_sector,only_part=only_part)
            if chosen is None:
                self.stop_event.wait(2); continue
            token,part=chosen
            with self.lock:
                claimed_event=dict(getattr(self,"urgent_alerts",{}).get(token,{}))
                claimed_id=claimed_event.get("id")
                first=part not in self.research.get(token,{})
            item=self.items[token]; symbol=item["Symbol"]; exchange=item["Exchange"]
            ticker=symbol+(".NS" if exchange=="NSE" else ".BO")
            simple=getattr(self,"simple_research",False)
            if simple and exchange=="NSE":
                from mp_v51_identity import symbol_root
                ticker=symbol_root(symbol)+".NS"
            local_news=bool(part=="news" and only_part=="news" and not claimed_event.get("pending") and ((self.rows.get(token,{}).get("Recommendation") not in {"BUY WATCH","STRONG BUY"}) if simple else first and (company_id(item),part) not in self.news_targeted))
            cached=None
            if first and part=="fundamental":
                # Both research workers share a single bounded cache retrieval.
                with self.prefetch_lock:
                    if not self.prefetch_attempted:
                        self.prefetched_fundamentals=prefetch_fundamental(self.cache,self.api_key)
                        self.prefetch_attempted=True
                    payload=self.prefetched_fundamentals.get(factor_key(self.api_key,company_id(item),part,self.mode)) if self.prefetched_fundamentals is not None else None
                cached=decode_factor(payload,part,self.mode,now) if payload else read_factor(self.cache,self.api_key,company_id(item),part,self.mode,now) if self.prefetched_fundamentals is None else None
            if cached and part=="fundamental":
                from mp_v41_fundamental import upgrade_cached_fundamental
                cached={**cached,"value":upgrade_cached_fundamental(cached["value"],{"sector":item.get("Official Sector"),"shortName":item.get("Official Name"),"classification_source":item.get("Classification Source")})}
            if cached and not self._cached_fundamental_valid(cached,item,claimed_event,now):cached=None
            try:
                if cached:value=cached["value"]
                elif part=="fundamental":
                    official,_=financial_record(item,now,self.exchange_sources)
                    meta={"sector":item.get("Official Sector"),"shortName":item.get("Official Name"),"classification_source":item.get("Classification Source")}
                    value=core.fundamental_assessment_v3(ticker,official,classification=meta) if item.get("Official Sector") else core.fundamental_assessment_v3(ticker,official) if official else core.fundamental_assessment_v3(ticker)
                elif part=="news":
                    with self.lock:
                        f=self.research.get(token,{}).get("fundamental",{}).get("value",{})
                    company=(item.get("Official Name") or item.get("Name") or symbol) if simple else (f.get("Profile") or {}).get("shortName") or item["Name"] or symbol
                    # Local journal + broad-feed sweep is immediate, and does
                    # not replace the bounded per-company targeted research.
                    targeted=[] if local_news else core.fetch_comprehensive_news(symbol,company,limit=24,query_limit=1 if only_part=="news" else 2)
                    targeted_unavailable=not local_news and getattr(targeted,"succeeded",1 if targeted else 0)==0
                    with self.lock:headlines=list(getattr(self,"bulk_headlines",{}).get(token,[]))+targeted
                    if self.exchange_sources and not local_news:
                        action_rows=self.exchange_sources.bse_actions(item,now)
                        if action_rows and token not in self.replay_action_seen:
                            with self.lock:
                                self.replay_action_seen.add(token);self.replay_claimed.discard(token)
                    event,events=event_assessment(item,now,self.exchange_sources)
                    value=news_assessment(headlines,now,company,symbol,events,mode=self.mode,allow_model=not local_news and (not simple or os.getenv("MP_SIMPLE_FINBERT","0")=="1"),**({"strict_identity":True,"identity_names":(item.get("Official Name"),item.get("Name"))} if simple else {}))
                    value.update(event)
                    if simple:value["Identity Policy"]="STRICT_V51"
                    if simple:
                        from mp_v51_identity import identity_match
                        headlines=[h for h in headlines if identity_match(h.get("title"),company,symbol,(item.get("Official Name"),item.get("Name")))]
                    value["Sources"]="; ".join(sorted({str(x.get("source","")) for x in headlines if x.get("source")}))
                    value["Headlines"]=headlines
                    value["Targeted Check Pending"]=local_news
                    value["Targeted Source Unavailable"]=targeted_unavailable
                    value["News Coverage Method"]="JOURNAL + BULK / TARGETED PENDING" if local_news else "TARGETED SOURCE UNAVAILABLE / LOCAL EVIDENCE" if targeted_unavailable else "JOURNAL + BULK + TARGETED RSS RESPONSE"
                else:
                    with self.lock: f=self.research.get(token,{}).get("fundamental",{}).get("value",{})
                    sector=(f.get("Profile") or {}).get("sector") or item.get("Official Sector","")
                    def provider(t,p,i):
                        if t==ticker:
                            with self.lock: daily=self.history.get(token,{}).get("daily")
                            return daily if daily is not None else pd.DataFrame()
                        return self._read_index(t,p,i)
                    value=core.sector_assessment_for_stock(ticker,sector,exchange,history_provider=provider)
                available=bool(value.get("Available") and value.get("Score") is not None)
            except Exception as exc:
                value={"Available":False,"Score":None,"Coverage":0}
                available=False
                if local_news:value["Targeted Check Pending"]=True
                elif part=="news":value["Targeted Source Unavailable"]=True
                with self.lock: self.research_errors[(token,part)]=type(exc).__name__
            done=self.now()
            if not cached and part=="fundamental" and not value.get("Retrieved UTC"):value["Retrieved UTC"]=done.isoformat()
            with self.lock:
                self.research_part_claimed.discard((token,part))
                if not any(t==token for t,p in self.research_part_claimed):self.research_claimed.discard(token)
                if part=="news" and not local_news:self.news_targeted.add((company_id(item),part))
                self.company_claimed.discard((company_id(item),part))
                if self.stop_event.is_set(): return
                saved=cached or {"value":value,"expires":done+timedelta(seconds=(getattr(self,"news_ttl",TTL[part]) if part=="news" else TTL[part]) if (available or simple and part=="news" and not value.get("Targeted Source Unavailable")) and not value.get("Targeted Source Unavailable") else (900 if simple else RETRY)),"retrieved":done}
                newer=getattr(self,"urgent_alerts",{}).get(token,{})
                superseded=bool(newer.get("id")!=claimed_id and newer and not event_allows({**saved,"retrieved":now},newer,part,done))
                if superseded:saved={**saved,"expires":done}
                self._install_research_entry(token,part,saved,done)
                if part!="sector":self.company_cache[(company_id(item),part)]=saved
                self._publish(token,done)
            if not cached and not superseded and available and part=="fundamental":
                save_factor(self.cache,self.api_key,company_id(item),part,self.mode,saved)
            # Save only actually successful target-RSS evidence, not local-only
            # or failed requests. Absolute retrieval TTL is preserved on restart.
            if part=="news" and not local_news and not superseded and available and not value.get("Targeted Source Unavailable") and value.get("News Coverage Method")=="JOURNAL + BULK + TARGETED RSS RESPONSE":
                save_factor(self.cache,self.api_key+("|v51-news" if simple else ""),company_id(item),part,self.mode,saved)
            if part=="news" and hasattr(self,"_urgent_news_done") and not local_news:
                try:self._urgent_news_done(token,claimed_id,done,{**value,"Available":False} if value.get("Targeted Source Unavailable") else value)
                except Exception:pass
    def score_archive(self):
        """Latest previously valid Swing scores, explicitly for historical use only."""
        with self.lock:
            return pd.DataFrame(list(self.archive.values()))
    def detail(self,token):
        with self.lock:
            tech=dict(self.tech.get(int(token),{}))
            research=dict(self.research.get(int(token),{}))
        vals,states=research_at(research,self.now())
        return tech,vals,states
    def enrich_report(self,frame):
        if frame.empty:return frame
        now=self.now()
        for col in ("LTP","EPS TTM","Book Value Per Share"):
            if col not in frame:frame[col]=np.nan
        price=pd.to_numeric(frame.LTP,errors="coerce")
        for source,name in (("EPS TTM","Zerodha P/E"),("Book Value Per Share","Zerodha P/B")):
            denom=pd.to_numeric(frame[source],errors="coerce")
            frame[name]=(price/denom.where(denom>0)).where(frame["Feed Status"].isin(["LIVE","HISTORICAL"]))
            if "Sector" in frame:
                peers=frame.loc[frame[name].notna() & frame.Sector.fillna("").ne("")].drop_duplicates(["Exchange","Symbol"])
                stats=peers.groupby("Sector")[name].agg(["median","count"])
                med=frame.Sector.map(stats["median"]);count=frame.Sector.map(stats["count"])
                frame["Sector median "+name]=med.where(count>=5)
                frame["Relative "+name]=frame[name]/med.where((count>=5)&(med>0))
        # Breadth from observed current valid listing prices vs prior completed close.
        if self.breadth_time is None or (now-self.breadth_time).total_seconds()>=60:
            values={}
            for row in frame.to_dict("records"):
                t=row["Token"];p=number(row.get("LTP"))
                if p is None or row.get("Feed Status") not in {"LIVE","HISTORICAL"}:continue
                h=self.history.get(t,{}).get("daily")
                if h is None or len(h)<2:continue
                prev=number(h.Close.iloc[-2] if getattr(self,"is_post",False) else h.Close.iloc[-1])
                if prev and prev>0:values.setdefault(row["Exchange"],[]).append(p>prev)
            self.breadth_cache={ex:(100*sum(v)/len(v),100*len(v)/max(1,sum(it["Exchange"]==ex for it in self.items.values()))) for ex,v in values.items()}
            self.breadth_time=now
        frame["Market Breadth %"]=frame.Exchange.map({ex:round(v[0],1) for ex,v in self.breadth_cache.items()})
        frame["Breadth Coverage %"]=frame.Exchange.map({ex:round(v[1],1) for ex,v in self.breadth_cache.items()})
        breadth_risk=frame["Breadth Coverage %"].ge(50)&frame["Market Breadth %"].lt(35)
        valuation_risk=pd.Series(False,index=frame.index)
        if {"Relative Zerodha P/E","Relative Zerodha P/B"}.issubset(frame.columns):
            valuation_risk=frame["Relative Zerodha P/E"].gt(2)&frame["Relative Zerodha P/B"].gt(2)
        frame["Valuation Review"]=np.where(valuation_risk,"ABOVE PEER RANGE","NO EXTREME FLAG / INCOMPLETE")
        caution=breadth_risk|valuation_risk
        if "Trade Confirmation" in frame:
            frame.loc[caution&frame["Trade Confirmation"].eq("CONFIRMED"),"Trade Confirmation"]="REVIEW"
            frame.loc[caution&frame["Recommendation"].eq("STRONG BUY"),"Recommendation"]="BUY WATCH"
        stats=self.stats_cache[0]
        # No percentages until real forward-resolved sample is sufficient.
        from mp_v41_signal_validation import metrics
        defaults=metrics([])
        identity=frame.Exchange+":"+frame.Symbol
        for col,value in defaults.items():frame[col]=identity.map({key:m.get(col) for key,m in stats.items()}).fillna(value) if value is not None else identity.map({key:m.get(col) for key,m in stats.items()})
        from mp_v42_replay import replay_metrics
        with self.lock:replay=dict(self.replay_stats)
        for col,default in replay_metrics([],reason="PENDING").items():
            frame[col]=frame.Token.map({key:m.get(col) for key,m in replay.items()})
            if default is not None:frame[col]=frame[col].fillna(default)
        return frame
    def report(self,holdings=()):
        """Return all subscribed rows; rank only fresh, fully covered analysis."""
        status,_,ticks,subscribed=self.manager.snapshot()
        now=self.now(); market_open=self.open(now) and not self.stop_event.is_set() and status=="CONNECTED"
        subscribed=set(subscribed)
        holdings=set(holdings)
        with self.lock:
            techs={t:dict(x) for t,x in self.tech.items()}
            scores={t:dict(x) for t,x in self.rows.items()}
            research={t:dict(x) for t,x in self.research.items()}
            history=set(t for t,h in self.history.items() if h["day"]==now.date() and (self.mode=="Swing" or len(h["intraday"])>=60))
            errors=dict(self.history_errors); tech_errors=dict(self.tech_errors)
        output=[]
        for t,item in self.items.items():
            tick=ticks.get(t) or {}; q=evaluate_tick(tick,now,market_open and t in subscribed)
            tech=techs.get(t); research_entry=research.get(t,{})
            _,research_states=research_at(research_entry,now)
            base={"Token":t,"Exchange":item["Exchange"],"Symbol":item["Symbol"],"Mode":self.mode,
                  "LTP":tick.get("last_price"),"Last Tick Time":timestamp(tick.get("exchange_timestamp")),
                  "Receive Time":timestamp(tick.get("received_at")),"Last Trade Time":timestamp(tick.get("last_trade_time")),
                  "Tick Age (s)":q["exchange_age"],"Trade Age (s)":q["trade_age"],"Receive Age (s)":q["receive_age"],
                  "Data Source":"Zerodha","Feed Status":q["status"] if status=="CONNECTED" else "DISCONNECTED",
                  "Last Candle Time":tech.get("Candle time") if tech else None,
                  "Analysis trade age (s)":age_seconds(now,tech.get("Score trade time")) if tech else None,
                  "Candle start age (s)":age_seconds(now,tech.get("Candle time")) if tech else None,
                  "Analyzed At IST":tech.get("Analyzed At IST") if tech else None,
                  "History Status":"READY" if t in history else "RETRY" if t in errors else "PENDING",
                  "Research attempted components":sum(p in research_entry for p in PARTS),
                  "Fundamental Status":research_states["fundamental"],"News Status":research_states["news"],
                  "Sector Status":research_states["sector"],
                  "Analysis Status":"WAITING FOR FRESH TICK","Recommendation":"DATA INCOMPLETE","_rankable":False}
            if q["trade_fresh"] and t in subscribed:
                if t not in history: base["Analysis Status"]="WARM-UP PENDING" if t not in errors else "HISTORY RETRY: "+errors[t]
                elif t in tech_errors: base["Analysis Status"]=tech_errors[t]
                elif not tech: base["Analysis Status"]="SCANNING"
                elif not within_window(base["Analysis trade age (s)"]): base["Analysis Status"]="SCORE UPDATING / STALE"
                else:
                    # Re-evaluate expiration and optional holdings at report time. Cached scores
                    # never leak through a stale tick or stale scored input.
                    vals,states=research_at(research_entry,now)
                    qualified=item["Exchange"]+":"+item["Symbol"]
                    holding=qualified in holdings
                    tech.update(liquidity(tick,None,traded_value=tech.get("Average Traded Value")))
                    cached=score_row(tech,research_entry,now,holding)
                    base.update(cached)
                    for name in ("Price","Signal","RSI","ADX","EMA20","EMA50","Volume Ratio","ATR","Entry","Stop Loss","Stop Loss 1","Stop Loss 2","Target 1","Target 2","Risk Reward","Market Trend","Daily Confirmation"):
                        base[name]=tech.get(name)
                    base.update({k:tech.get(k) for k in TECH_FIELDS if k not in {"Event Risk","Event Evidence"}})
                    base["Analysis Status"]="COMPLETE" if base["_rankable"] else "TECHNICAL READY / RESEARCH PENDING"
            output.append(base)
        frame=pd.DataFrame(output)
        if frame.empty: return frame
        for c in ("Common Score /100","Technical /10","V3 Integrated /100","Data Coverage %"):
            if c not in frame: frame[c]=np.nan
        frame=frame.sort_values(["_rankable","Common Score /100","Technical /10","Exchange","Symbol"],
                    ascending=[False,False,False,True,True],na_position="last").reset_index(drop=True)
        frame.insert(0,"Rank",pd.Series(pd.NA,index=frame.index,dtype="Int64"))
        valid=frame["_rankable"].fillna(False)&frame["Common Score /100"].notna()
        frame.loc[valid,"Rank"]=range(1,int(valid.sum())+1)
        return self.enrich_report(frame.drop(columns=["_rankable"]))

class AutoAnalysisController:
    def __init__(self,simple=False):
        self.lock=RLock(); self.run=None;self.simple=simple
    def start(self,manager,key,access,subscribed,master,mode,calendar=normal_open,aliases=None,post=False,cache=None,now_fn=clock):
        with self.lock:
            old=self.run
            if old: old.stop()
            if self.simple:
                from mp_v50_simple import SimplePostRun,SimpleLiveRun
                cls=SimplePostRun if post else SimpleLiveRun
                new=cls(manager,key,access,subscribed,master,mode,calendar,aliases,now_fn=now_fn,cache=cache)
            elif post:
                from mp_v43_stable import StablePostRun
                new=StablePostRun(manager,key,access,subscribed,master,mode,calendar,aliases,now_fn=now_fn,cache=cache)
            else:
                from mp_v43_stable import SwingResearchRun, IntradayResearchRun
                cls=SwingResearchRun if mode=="Swing" else IntradayResearchRun
                new=cls(manager,key,access,subscribed,master,mode,calendar,aliases,now_fn=now_fn,cache=cache)
            # Research is mode-independent; preserve valid caches on Swing/Intraday switches
            # only for the same authenticated session and subscribed tokens.
            if old and old.access==access and old.api_key==key:
                with old.lock:
                    if type(new)==type(old) and new.mode==old.mode and not post:
                        new.history={t:h for t,h in old.history.items() if t in new.items and old.items.get(t)==new.items[t]}
                    elif self.simple and not post and not getattr(old,"is_post",False):
                        for t,h in old.history.items():
                            if t not in new.items or old.items.get(t)!=new.items[t] or h.get("day")!=new.now().date():continue
                            daily=h.get("daily")
                            if daily is None or daily.empty:continue
                            new.history[t]={**h,"intraday":h.get("intraday",pd.DataFrame()),"five":h.get("five",pd.DataFrame())}
                    new.research={t:{p:e for p,e in v.items() if p=="fundamental" or p=="news" and new.mode==old.mode or p=="sector" and type(new)==type(old) and new.mode==old.mode and not post}
                                  for t,v in old.research.items() if t in new.items and old.items.get(t)==new.items.get(t)}
                    new.archive={t:dict(v) for t,v in old.archive.items() if t in new.items and old.items.get(t)==new.items[t]}
                    # In-flight real news must survive a user mode switch even
                    # if a durable archive write has not completed yet.
                    if hasattr(old,"urgent_alerts") and hasattr(new,"urgent_alerts"):
                        new.urgent_seen={**new.urgent_seen,**old.urgent_seen}
                        new.bulk_headlines={t:list(v) for t,v in old.bulk_headlines.items() if t in new.items and old.items.get(t)==new.items[t]}
                        for t,e in old.urgent_alerts.items():
                            if t not in new.items or old.items.get(t)!=new.items[t] or pd.Timestamp(e["until"])<=pd.Timestamp(new.now()):continue
                            current=new.urgent_alerts.get(t)
                            if current and pd.Timestamp(current["published"])>pd.Timestamp(e["published"]):continue
                            new.urgent_alerts[t]={**e,"pending":True,"mode_results":{}}
                        new.urgent_revision=len(new.urgent_alerts)
            self.run=new
            self.run.start()
    def stop(self):
        with self.lock:
            if self.run: self.run.stop()
            self.run=None
    def current(self):
        with self.lock: return self.run
