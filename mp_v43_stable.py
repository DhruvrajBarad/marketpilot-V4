"""Completed-candle research and independent quote/entry overlay for V4.3.
A research classification is never a live trade recommendation by itself.
"""
from datetime import timedelta
import numpy as np
import pandas as pd
from mp_v4_auto_analysis import AutoAnalysisRun, clean_history, score_row, research_at, PARTS, OHLCV, number
from mp_v4_postmarket import PostMarketRun
from mp_v4_session import session_for, TradingCalendar
from mp_v4_freshness import evaluate_tick, timestamp
from mp_v41_research import TECH_FIELDS, trend, liquidity
from mp_v41_signal_validation import SignalArchive
import mp_v4_analysis_core as core

from mp_v47_research import FIELDS as V47_FIELDS

ENGINE="V4.4 COMPLETED RESEARCH"
FIELDS=tuple(dict.fromkeys((*TECH_FIELDS,*V47_FIELDS,"Price","Signal","RSI","ADX","EMA20","EMA50","EMA200","Volume Ratio","ATR","Entry","Stop Loss","Stop Loss 1","Stop Loss 2","Target 1","Target 2","Risk Reward","Market Trend","Daily Confirmation","Long Trend","52W High","52W Low","52W High Distance %","Trailing Reference","Previous Close","Session Return %","Sector Relative Session %","Sector Peer Coverage")))
def today_session(calendar,now):
    return calendar.session(now.date()) if hasattr(calendar,"session") else TradingCalendar(library=False).session(now.date())

def expected_bar(session,now,minutes):
    if not session:return None
    # Wait for the allowed 60-second late tick window before finalizing any WS bar.
    end=min(pd.Timestamp(now)-pd.Timedelta(seconds=60),pd.Timestamp(session.end))
    start=pd.Timestamp(session.start)
    n=(end-start)//pd.Timedelta(minutes=minutes)
    return start+(n-1)*pd.Timedelta(minutes=minutes) if n>=1 else None

def finalized_bars(hist,live,session,now,minutes,*,validated_history=False):
    """Historical bars already validated at fetch. WS bars require full contiguous
    minute coverage, an observed preceding minute, and later-minute evidence.
    Missing buckets are never synthesized. WS candles remain sampled OHLCV."""
    hist=hist if validated_history and hist is not None else clean_history(hist);live=clean_history(live)
    end=expected_bar(session,now,minutes)
    if not session or end is None:
        return hist.loc[hist.index.date<now.date()] if not hist.empty else hist
    start=pd.Timestamp(session.start)
    if not hist.empty:
        hist=hist.loc[(hist.index.date<session.day)|((hist.index>=start)&(hist.index<=end)&((hist.index-start)%pd.Timedelta(minutes=minutes)==pd.Timedelta(0)))]
    if live.empty:return hist
    if not hist.empty and hist.index[-1]==end and pd.date_range(start,end,freq=f"{minutes}min").isin(hist.index).all():return hist.tail(2500)
    live=live.loc[(live.index.date==session.day)&(live.index.second==0)&(live.index.microsecond==0)]
    if live.empty:return hist
    # Only finalize bars with the entire minute sequence plus both boundaries;
    # the first subscription minute or an interrupted interval cannot qualify.
    # Vectorized aggregation: one pass over available session minutes, not
    # one DataFrame allocation per bucket per listing.
    delta=pd.Timedelta(minutes=minutes)
    offsets=(live.index-start)//delta
    starts=pd.DatetimeIndex(start+offsets*delta)
    groups=live.groupby(starts,sort=True)
    ws=groups.agg({"Open":"first","High":"max","Low":"min","Close":"last","Volume":"sum"})
    counts=groups.size()
    valid=(counts.eq(minutes).to_numpy() & (ws.index>=start) & (ws.index<=end)
           & (ws.index-pd.Timedelta(minutes=1)).isin(live.index)
           & (ws.index+delta).isin(live.index))
    ws=ws.loc[valid]

    if ws.empty:return hist
    if hist.empty:return ws.tail(2500)
    return pd.concat([ws,hist]).sort_index(kind="stable").loc[lambda f:~f.index.duplicated(keep="last")].tail(2500)

def long_factors(daily,atr):
    if daily.empty:return {}
    c=daily.Close; p=float(c.iloc[-1]); out={"Previous Close":p,"Long Trend":"UNAVAILABLE"}
    if len(daily)>=200:
        ema=float(c.ewm(span=200,adjust=False).mean().iloc[-1]); e50=float(c.ewm(span=50,adjust=False).mean().iloc[-1])
        out.update({"EMA200":round(ema,2),"Long Trend":"BULLISH" if p>e50>ema else "NOT BULLISH"})
    if len(daily)>=252:
        hi=float(daily.High.tail(252).max());lo=float(daily.Low.tail(252).min())
        out.update({"52W High":round(hi,2),"52W Low":round(lo,2),"52W High Distance %":round(100*(p/hi-1),2)})
    if number(atr) and len(daily)>=10:
        out["Trailing Reference"]=round(float(daily.High.tail(10).max())-3*float(atr),2)
    return out

def event_block(event):
    return any(s in str(event).upper() for s in ("MATERIAL RISK","CORPORATE ACTION REVIEW","UPCOMING"))

def overlay(row,tech,tick,q,now,post,entry5,ready,latest,latched):
    """Return live observations without changing research score/levels/action."""
    p=number(tick.get("last_price")) if q["trade_fresh"] and not post else None
    row["LTP"]=number(tech.get("Session Close Price")) if post else p
    row["LTP Type"]="LAST CLOSE" if post else "LIVE" if p is not None else "UNAVAILABLE"
    row["Research Price"]=tech.get("Price")
    row["Setup Status"]=("RESEARCH REFRESH PENDING" if not ready else "LATEST CANDLE PENDING / PREVIOUS RESEARCH" if not latest else "COMPLETED RESEARCH") if row.get("_rankable") else "PARTIAL RESEARCH / NO CONFIRMED ENTRY" if row.get("_partial_rankable") else "RESEARCH PENDING"
    row["Entry Status"]="POST MARKET WATCHLIST" if post else "WAITING FOR FRESH TICK"
    row["Risk Alert"]=latched or ""
    if row.get("Recommendation") not in {"STRONG BUY","BUY WATCH"}:
        row["Entry Status"]="NO BUY SETUP";return latched
    if post:return latched
    if not p or p<=0:
        if event_block(row.get("Current Event Risk")):row["Risk Alert"]=latched or "MATERIAL / UPCOMING EVENT — review"
        return latched
    live_liquid=liquidity(tick,None,traded_value=tech.get("Average Traded Value"))
    row.update(live_liquid)
    sl=number(tech.get("Stop Loss 1"));t1=number(tech.get("Target 1"))
    if not latched and sl and p<=sl:latched="STOP REGION TOUCHED — setup invalidated"
    if not latched and t1 and p>=t1:latched="TARGET REGION TOUCHED — do not chase"
    risk=latched
    policy=tech.get("_calibration_profile") or {"gap":2.,"spread":50.}
    prev=number(tech.get("Previous Close"));opening=number((tick.get("ohlc") or {}).get("open"))
    if prev and opening:
        gap=100*(opening/prev-1);row["Opening Gap %"]=round(gap,2)
        if abs(gap)>=policy["gap"]:risk=risk or f"OPENING GAP ≥{policy['gap']:g}% — review"
    if event_block(row.get("Current Event Risk")):risk=risk or "MATERIAL / UPCOMING EVENT — review"
    if live_liquid.get("Liquidity Status") in {"LOW TURNOVER","WIDE SPREAD"}:risk=risk or live_liquid["Liquidity Status"]
    spread=number(live_liquid.get("Bid Ask Spread (bps)"))
    if spread is not None and spread>policy["spread"]:risk=risk or f"SPREAD >{policy['spread']:g} bps — review"
    row["Risk Alert"]=risk or ""
    if risk:row["Entry Status"]="RISK REVIEW / BLOCKED"
    elif not ready or row.get("Current Event Risk")=="UNAVAILABLE":row["Entry Status"]="RESEARCH REFRESH PENDING"
    elif not latest:row["Entry Status"]="COMPLETED CANDLE PENDING"
    elif row.get("Recommendation")!="STRONG BUY":row["Entry Status"]="WATCH — RESEARCH NOT CONFIRMED"
    elif live_liquid.get("Liquidity Status")!="OK":row["Entry Status"]="LIQUIDITY NOT CONFIRMED"
    elif row.get("Mode")=="Intraday" and entry5!="BULLISH":row["Entry Status"]="WAITING FOR 5m CONFIRMATION"
    elif not (number(tech.get("Entry Low")) is not None and number(tech.get("Entry High")) is not None and tech["Entry Low"]<=p<=tech["Entry High"]):
        row["Entry Status"]="PRICE OUTSIDE ENTRY ZONE"
    else:row["Entry Status"]="LIVE ENTRY CONFIRMED"
    return latched

from mp_v44_events import EventMixin
from mp_v44_calibration import default_profile
from mp_v49_history import AuditedCalibration

class StableMixin(EventMixin):
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        self.stable_research=True;self.plans={};self.expiry_rows={};self.latches={};self.entry5={};self.revision=0
        self.news_ttl=1800 if self.mode=="Intraday" else 7200
        if self.cache:self.signal_archive=SignalArchive(self.cache,self.api_key+("|v50-simple" if getattr(self,"simple_research",False) else "|v44"))
        self.calibration=AuditedCalibration(self.cache,self.api_key) if self.cache and not getattr(self,"simple_research",False) else None
        self.calibration_profile=self.calibration.profile(self.mode,self.now()) if self.calibration else default_profile(self.mode)
        self.calibration_state=self.calibration.status(self.mode) if self.calibration else {"status":"NO DURABLE CACHE"}
        self._init_events()
    def start(self):
        super().start()
        self._start_events()
    def _publish(self,token,now):
        tech=self.tech.get(token)
        if not tech:return
        tech=dict(tech);tech["_stable_research"]=True;tech["_calibration_profile"]=self.calibration_profile
        if self.mode=="Swing":
            if tech.get("Long Trend")!="BULLISH" or number(tech.get("Relative Momentum 6M %")) is None or number(tech.get("Relative Momentum 6M %"))<=0:
                tech["Signal"]="WATCH"
        research=self.research.get(token,{})
        if self.mode=="Intraday" and tech.get("_sector_adjustment") is not None and "sector" in research:
            e=research["sector"];v=e["value"];base=number(v.get("Score"))
            if base is not None:research={**research,"sector":{**e,"value":{**v,"Score":round(.6*base+.4*tech["_sector_adjustment"],2),"Method":str(v.get("Method",""))+" + completed-session peer strength"}}}
        vals,states=research_at(research,now)
        # Only candle changes or meaningful research evidence can reissue a setup.
        f,n,s=(vals[p] for p in PARTS)
        raw_news=(research.get("news",{}).get("value") or {})
        key=(str(tech.get("Candle time")),f.get("Filing Published"),f.get("Statement Period"),f.get("Score"),f.get("Coverage"),f.get("Filing Facts Count"),f.get("Equity Evidence"),f.get("Statement Basis"),f.get("Earnings Quality"),n.get("Confidence"),tech.get("Medium Term Evidence"),
             raw_news.get("Targeted Check Pending"),raw_news.get("Targeted Source Unavailable"),raw_news.get("News Coverage Method"),n.get("Event Risk"),n.get("Event Evidence"),n.get("Latest Publication"),n.get("Label"),n.get("Score") if token in self.urgent_alerts else None,(self.urgent_alerts.get(token,{}).get("id"),self.urgent_alerts.get(token,{}).get("pending")),s.get("Score Swing") if self.mode=="Swing" else s.get("Score"),s.get("Coverage"),s.get("Sector"),s.get("Method"),f.get("Financial Model"),f.get("Missing Parameters"),f.get("Invalid Parameters"),tech.get("Sector Relative Session %"),tuple(states.values()),self.calibration_profile.get("id"))
        old=self.plans.get(token)
        if old and old[0]==key:return
        row=score_row(tech,research,now)
        if not row["_partial_rankable"]:
            if not old:self.rows[token]=row
            return
        if old and old[0][0]!=key[0]:self.latches.pop(token,None)
        self.plans[token]=(key,tech,row);self.expiry_rows.pop(token,None);self.rows[token]=row;self.revision+=1
    def enrich_report(self,frame):
        # Keep ranking/recommendation frozen. Dynamic breadth/valuation remain diagnostics only.
        if frame.empty:return frame
        saved=frame[["Recommendation","Trade Confirmation"]].copy()
        frame=super().enrich_report(frame)
        frame[["Recommendation","Trade Confirmation"]]=saved
        frame["Calibration Status"]=(self.calibration_state or {}).get("status","COLLECTING OBSERVATIONS")
        caution=(frame["Breadth Coverage %"].ge(50)&frame["Market Breadth %"].lt(35))|frame["Valuation Review"].eq("ABOVE PEER RANGE")
        blocked=caution & frame["Entry Status"].eq("LIVE ENTRY CONFIRMED")
        frame.loc[blocked,"Entry Status"]="RISK REVIEW / BLOCKED"
        frame.loc[blocked,"Risk Alert"]="BREADTH / VALUATION REVIEW"
        if self.mode=="Swing":
            with self.lock:
                replay=dict(self.replay_stats)
            for days in (5,10,20):
                for metric in ("Sample Size","T1 Hit %","T2 Hit %","SL1 Hit %","SL2 Hit %","Status"):
                    col=f"Swing {days}D {metric}"
                    frame[col]=frame.Token.map({k:v.get(col) for k,v in replay.items()})
        return frame
    def report(self,holdings=()):
        now=self.now();post=bool(getattr(self,"is_post",False))
        status,_,ticks,sub=self.manager.snapshot();sub=set(sub);holdings=set(holdings)
        live_open=not post and self.open(now) and status=="CONNECTED" and not self.stop_event.is_set()
        session=self.session if post else session_for(self.open,now)
        current_session=today_session(self.open,now) if not post else None
        expected=expected_bar(current_session,now,15) if self.mode=="Intraday" else None
        expected5=expected_bar(current_session,now,5) if self.mode=="Intraday" else None
        with self.lock:
            plans=dict(self.plans);techs=dict(self.tech);research={t:dict(v) for t,v in self.research.items()}
            alerts={t:dict(e) for t,e in self.urgent_alerts.items()}
            partial=dict(self.rows);entry5=dict(self.entry5);errors=dict(self.history_errors);latches=dict(self.latches);history=set(self.history);technical_errors=dict(self.tech_errors)
            if getattr(self,"simple_research",False) and self.mode=="Intraday" and not post:
                history={t for t,h in self.history.items() if len(h.get("intraday",()))>=60}
        output=[]
        for t,item in self.items.items():
            tick=ticks.get(t) or {};q=evaluate_tick(tick,now,live_open and t in sub)
            re=research.get(t,{});vals,states=research_at(re,now)
            plan=plans.get(t);tech=plan[1] if plan else techs.get(t,{})
            current_risk=(re.get("news",{}).get("value") or {}).get("Event Risk","UNAVAILABLE")
            simple=getattr(self,"simple_research",False)
            if simple:
                from mp_v50_simple import valid_raw
                current_risk=valid_raw(re.get("news"),now).get("Event Risk","UNAVAILABLE")
            row={"Token":t,"Exchange":item["Exchange"],"Symbol":item["Symbol"],"Mode":self.mode,"Research Engine":"V5 SIMPLE" if simple else ENGINE,
                 "Data Source":"Zerodha Historical" if post else "Zerodha Historical + WebSocket","Feed Status":"HISTORICAL" if post and tech else "NO_CANDLE" if post else q["status"] if live_open else "DISCONNECTED",
                 "Report Type":"POST MARKET" if post else "LIVE","Trading Date":str(session.day) if post and session else now.date().isoformat(),
                 "Session End IST":session.end.isoformat() if post and session else "",
                 "LTP":None,"Last received LTP":None if post else tick.get("last_price"),"Last Tick Time":timestamp(tick.get("exchange_timestamp")),"Last Trade Time":timestamp(tick.get("last_trade_time")),
                 "Receive Time":timestamp(tick.get("received_at")),"Tick Age (s)":q["exchange_age"],"Trade Age (s)":q["trade_age"],"Receive Age (s)":q["receive_age"],
                 "History Status":"READY" if t in history else "RETRY" if t in errors else "PENDING",
                 "Research attempted components":sum(p in re for p in PARTS),"News Coverage Method":(re.get("news",{}).get("value") or {}).get("News Coverage Method","PENDING"),"Current Event Risk":current_risk,
                 "Analysis Status":"RESEARCH PENDING","Calculation Detail":technical_errors.get(t,errors.get(t,"")),"Recommendation":"DATA INCOMPLETE","Trade Confirmation":"DATA INCOMPLETE","_rankable":False}
            if simple and not tech and not post and self.mode=="Intraday" and expected is not None and t in history:
                row["Analysis Status"]="LATEST COMPLETED CANDLE PENDING"
                if not row["Calculation Detail"]:row["Calculation Detail"]="15m history loaded; waiting for verified current-session candle coverage"
            if not tech and not post and self.mode=="Intraday" and current_session and expected is None:
                row.update({"Analysis Status":"WAITING FIRST COMPLETED 15m","Calculation Detail":"First eligible 15m candle after "+(current_session.start+timedelta(minutes=16)).strftime("%H:%M IST")})
            if tech:
                frozen=plan[2] if plan else partial.get(t,{})
                # Recalculate only when a component changes readiness/expiry, not on every tick.
                if plan and (any(frozen.get(p.title()+" Status")!=state for p,state in states.items()) or simple and frozen.get("Event Risk")!=current_risk):
                    adjusted=re
                    if self.mode=="Intraday" and tech.get("_sector_adjustment") is not None and "sector" in re:
                        e=re["sector"];v=e.get("value") or {};base=number(v.get("Score"))
                        if base is not None:adjusted={**re,"sector":{**e,"value":{**v,"Score":round(.6*base+.4*tech["_sector_adjustment"],2)}}}
                    # Report refreshes can repeat many times while a feed is
                    # expired. Recompute once for this evidence/readiness change.
                    expiry_key=(id(plan),tuple(states.values()),tuple(id(re.get(p)) for p in PARTS))
                    with self.lock:cached=self.expiry_rows.get(t)
                    if cached and cached[0]==expiry_key:frozen=cached[1]
                    else:
                        frozen=self._score_row(tech,adjusted,now) if simple else score_row(tech,adjusted,now)
                        with self.lock:
                            if self.plans.get(t) is plan:self.expiry_rows[t]=(expiry_key,frozen)
                row.update(frozen)
                row.update({c:tech.get(c) for c in FIELDS if c not in {"Event Risk","Event Evidence"}})
                if simple:row.update({c:tech.get(c) for c in ("Technical detail","Breakout Confirmed","MACD")})
                row.update({"Last Candle Time":tech.get("Candle time"),"Analyzed At IST":tech.get("Analyzed At IST"),
                            "Analysis Status":"COMPLETE" if row.get("_rankable") else "PARTIAL RESEARCH" if row.get("_partial_rankable") else "TECHNICAL READY / RESEARCH PENDING"})
            row.update({p.title()+" Status":state for p,state in states.items()})
            row["News Coverage Method"]=(re.get("news",{}).get("value") or {}).get("News Coverage Method","PENDING")
            if plan and not simple and not all(v=="READY" for v in states.values()):row["Research Status"]="PARTIAL / REFRESH PENDING"
            if row.get("_rankable") and item["Exchange"]+":"+item["Symbol"] in holdings and number(row.get("Common Score /100")) is not None and (row["Common Score /100"]<30 or (number(row.get("Technical /10")) is not None and row["Technical /10"]<3 and number(row.get("Fundamental /10")) is not None and row["Fundamental /10"]<4)):
                row["Recommendation"]="EXIT REVIEW"
            latest=bool(tech and session and (pd.Timestamp(tech["Candle time"]).date()==session.day if self.mode=="Swing" or post else expected is not None and pd.Timestamp(tech["Candle time"])==expected))
            if plan and not latest and (simple or post or self.mode=="Swing" or pd.Timestamp(tech["Candle time"]).date()!=now.date()):
                row.update({"_rankable":False,"_partial_rankable":False,"Rank Status":"UNRANKED","Rank Score /100":None,"Analysis Status":"LATEST SESSION PENDING","Recommendation":"DATA INCOMPLETE"})
            e5=entry5.get(t,("UNAVAILABLE",None))
            e5trend=e5[0] if e5[1]==expected5 and expected5 is not None else "UNAVAILABLE"
            if not post and self.mode=="Intraday":row["5m Entry Trend"]=e5trend;row["5m Trend"]=e5trend
            if simple and not post and not q["trade_fresh"]:
                row.update({"_rankable":False,"_partial_rankable":False,"Rank Status":"UNRANKED","Rank Score /100":None,"Common Score /100":None,"Analysis Status":"FRESH TRADE REQUIRED","Recommendation":"DATA INCOMPLETE"})
            latch=overlay(row,tech,tick,q,now,post,e5trend,bool(row.get("_rankable")) if simple else all(v=="READY" for v in states.values()),latest,latches.get(t))
            if simple and not post and row.get("Recommendation")=="STRONG BUY" and row.get("Entry Status")!="LIVE ENTRY CONFIRMED":
                row["Recommendation"]="BUY WATCH";row["Trade Confirmation"]="RESEARCH ONLY / ENTRY PENDING"
            if simple and not post and row.get("Recommendation")=="BUY WATCH" and not row.get("Risk Alert") and q["trade_fresh"]:
                lower=number(tech.get("Entry Low"));upper=number(tech.get("Entry High"));price=number(row.get("LTP"))
                if lower is not None and upper is not None and price is not None and not lower<=price<=upper:
                    row["Entry Status"]="PRICE OUTSIDE ENTRY ZONE / WATCH"
            if latch:
                with self.lock:
                    if self.plans.get(t) is plan:self.latches[t]=latch
            self._event_overlay(t,row,now,alerts.get(t))
            if post and not latest:row["LTP"]=None;row["Feed Status"]="NO_CANDLE"
            output.append(row)
        frame=pd.DataFrame(output)
        if frame.empty:return frame
        for c in ("Common Score /100","Technical /10","V3 Integrated /100","Data Coverage %","Rank Score /100","_partial_rankable"):
            if c not in frame:frame[c]=np.nan
        frame=frame.sort_values(["Rank Score /100","Data Coverage %","Common Score /100","Technical /10","Exchange","Symbol"],ascending=[False,False,False,False,True,True],na_position="last").reset_index(drop=True)
        frame.insert(0,"Rank",pd.Series(pd.NA,index=frame.index,dtype="Int64"))
        valid=(frame["_partial_rankable"].eq(True)|frame["_rankable"].eq(True))&frame["Rank Score /100"].notna()
        frame.loc[valid,"Rank"]=range(1,int(valid.sum())+1)
        return self.enrich_report(frame.drop(columns=["_rankable","_partial_rankable"]))

class StableLiveRun(StableMixin,AutoAnalysisRun):
    def _active(self):
        _,_,ticks,_=self.manager.snapshot();now=self.now()
        return bool(not self.stop_event.is_set() and self.open(now)),now,ticks

    def _research_ready(self,active,now,ticks):
        return active

    def _daily(self,token,now):
        f=super()._daily(token,now);session=session_for(self.open,now)
        if session is None or f.empty or f.index[-1].date()!=session.day:
            raise ValueError("Latest completed daily session unavailable; retry")
        return f

    def _catch_up(self,now,*,priority_only=False):
        """Bounded history repair, only when the live sampled bar is missing.
        Runs in existing history worker, never in the rendering thread."""
        session=today_session(self.open,now)
        expected=expected_bar(session,now,15)
        if expected is None:return
        expected5=expected_bar(session,now,5)
        with self.lock:
            if not hasattr(self,"repair_slots"):self.repair_slots={};self.repair_cursor=0
            candidate=None
            # Once per small base-history batch, prioritize actual buy candidates
            # awaiting 5m confirmation. Ordinary round robin repairs everyone.
            candidates=[t for t in self.tokens if self.rows.get(t,{}).get("Recommendation") in {"STRONG BUY","BUY WATCH"}] if priority_only else self.tokens
            for _ in candidates:
                t=candidates[self.repair_cursor%len(candidates)];self.repair_cursor+=1
                if t in self.history and (self.tech.get(t,{}).get("Candle time")!=expected or self.entry5.get(t,(None,None))[1]!=expected5) and self.repair_slots.get(t)!=expected5:
                    candidate=t;break
            if candidate is None:return False
            self.repair_slots[candidate]=expected5
            needed=[]
            if self.tech.get(candidate,{}).get("Candle time")!=expected:needed.append(("15minute",15,"intraday"))
            if self.entry5.get(candidate,(None,None))[1]!=expected5:needed.append(("5minute",5,"five"))
        # Only missing intervals, round-robin, using the existing shared Kite limiter.
        for interval,minutes,field in needed:
            try:
                requested=self.now()
                with self.lock:base=self.history.get(candidate,{}).get(field)
                initial_five=field=="five" and (base is None or len(base)<60)
                if initial_five:
                    from mp_v47_cache import warm_intraday
                    from mp_v41_filings import adjusted_history
                    f=warm_intraday(self,candidate,requested,interval,7)
                    f,_=adjusted_history(f,self.items[candidate],requested,self.exchange_sources)
                else:f=self._fetch(candidate,1,interval)
                limit=expected_bar(session,requested,minutes)
                if f.empty or limit is None:continue
                if not initial_five:f=f.loc[(f.index.date==session.day)&(f.index>=pd.Timestamp(session.start))&(f.index<=limit)]
                with self.lock:
                    h=self.history.get(candidate)
                    if h and not self.stop_event.is_set():
                        union=pd.concat([h.get(field,pd.DataFrame()),f]).sort_index(kind="stable")
                        self.history[candidate]={**h,field:union.loc[~union.index.duplicated(keep="last")].tail(2500)}
            except Exception:pass
        return True

    def _refresh_sectors(self,now):
        """Freeze a same-slot cohort once adequate per-exchange data exists.
        A peer median is not an exchange index return; label it explicitly."""
        if self.mode!="Intraday":return
        slot=expected_bar(today_session(self.open,now),now,15)
        if slot is None:return
        with self.lock:
            if not hasattr(self,"sector_slots"):self.sector_slots={}
            for ex in ("NSE","BSE"):
                if self.sector_slots.get(ex)==slot:continue
                all_tokens=[t for t,it in self.items.items() if it["Exchange"]==ex]
                matched=[(t,number(self.tech.get(t,{}).get("Session Return %"))) for t in all_tokens if self.tech.get(t,{}).get("Candle time")==slot]
                matched=[(t,v) for t,v in matched if v is not None]
                if len(matched)<max(5,len(all_tokens)*.5):continue
                market=float(np.median([v for _,v in matched]));groups={}
                for t,v in matched:
                    sector=(self.research.get(t,{}).get("sector",{}).get("value") or {}).get("Sector")
                    if sector and str(sector).lower()!="unknown":groups.setdefault(sector,[]).append((t,v))
                for peers in groups.values():
                    if len(peers)<5:continue
                    relative=float(np.median([v for _,v in peers]))-market
                    for t,_ in peers:
                        self.tech[t]={**self.tech[t],"Sector Relative Session %":round(relative,2),"Sector Peer Coverage":len(peers),"_sector_adjustment":float(np.clip(5+relative*2,0,10))}
                        self._publish(t,now)
                if groups:self.sector_slots[ex]=slot

    def _technical_one(self,token):
        now=self.now()
        if not self.open(now):return
        with self.lock:
            plan=self.plans.get(token);h=self.history.get(token);old=self.tech.get(token)
            watch=bool(plan and token not in self.latches and plan[2].get("Recommendation") in {"STRONG BUY","BUY WATCH"})
        # Only actionable plans need the sub-second risk latch. All listing
        # tick timestamps and LTP are still independently checked in report().
        if watch:
            tick=self.manager.tick_snapshot(token)
            if evaluate_tick(tick,now)["trade_fresh"]:
                with self.lock:
                    if self.plans.get(token) is plan and token not in self.latches:
                        p=number(tick.get("last_price"));sl=number(plan[1].get("Stop Loss 1"));t1=number(plan[1].get("Target 1"))
                        if p and sl and p<=sl:self.latches[token]="STOP REGION TOUCHED — setup invalidated"
                        elif p and t1 and p>=t1:self.latches[token]="TARGET REGION TOUCHED — do not chase"
        if not h or h["day"]!=now.date():return
        session=session_for(self.open,now)
        daily=h["daily"]
        if not session or daily.empty or daily.index[-1].date()!=session.day:return
        if self.mode=="Swing":
            raw=daily;five=None
            if old and old.get("Candle time")==raw.index[-1]:return
        else:
            today=today_session(self.open,now)
            expected=expected_bar(today,now,15);expected5=expected_bar(today,now,5)
            if expected is None:return
            # Avoid pandas aggregation on each tick. Refresh 5m entry only at a new
            # completed 5m slot, retry missing slots at most every 15 seconds.
            slot=now.replace(second=(now.second//15)*15,microsecond=0)
            with self.lock:
                if not hasattr(self,"attempted_slots"):self.attempted_slots={}
                if old and old.get("Candle time")==expected and self.entry5.get(token,(None,None))[1]==expected5:return
                if self.attempted_slots.get(token)==slot:return
                self.attempted_slots[token]=slot
            _,live=self.manager.tick_and_candles(token)
            base5=h.get("five")
            five=finalized_bars(base5,live,today,now,5,validated_history=True) if base5 is not None and (len(base5)>=60 or len(live)>=60) else pd.DataFrame()
            five_complete=bool(expected5 is not None and not five.empty and pd.date_range(pd.Timestamp(today.start),expected5,freq="5min").isin(five.index).all())
            with self.lock:self.entry5[token]=(trend(five),five.index[-1]) if five_complete else ("UNAVAILABLE",None)
            if old and old.get("Candle time")==expected:return
            raw=finalized_bars(h["intraday"],live,today,now,15,validated_history=True)
            if raw.empty or raw.index[-1]!=expected or not pd.date_range(pd.Timestamp(today.start),expected,freq="15min").isin(raw.index).all():return
        item=self.items[token]
        tech,err=core.analyze_stock(item["Symbol"],item["Exchange"],"1y" if self.mode=="Swing" else "14d",
            "1d" if self.mode=="Swing" else "15m",self.mode,self.broad.get(item["Exchange"],"UNKNOWN"),
            raw_override=raw,daily_override=daily,now_fn=self.now,open_fn=lambda _:False,include_chart=False,five_override=five,stable_research=True)
        if not tech:return
        tech.pop("Chart",None);tech.update(h.get("factors",{}));tech.update(long_factors(daily,tech.get("ATR")))
        if self.mode=="Intraday":tech.pop("Trailing Reference",None)
        tech.update({"Market Regime":self.regimes.get(item["Exchange"],"UNKNOWN"),"Candle time":raw.index[-1],"Analyzed At IST":now.isoformat(timespec="seconds")})
        if self.mode=="Intraday":tech["Session Return %"]=round(100*(float(raw.Close.iloc[-1])/float(daily.Close.iloc[-1])-1),2)
        with self.lock:
            if not self.stop_event.is_set():self.tech[token]=tech;self._publish(token,now)

class SwingResearchRun(StableLiveRun):pass
class IntradayResearchRun(StableLiveRun):pass
class StablePostRun(StableMixin,PostMarketRun):
    pass
