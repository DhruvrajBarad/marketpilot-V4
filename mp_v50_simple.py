"""V5: single-pass completed-candle scoring. Weights are research heuristics, not calibrated forecasts."""
from datetime import timedelta
import numpy as np
import pandas as pd
from mp_v4_auto_analysis import research_at, PARTS, clean_history
from mp_v43_stable import StableLiveRun, StablePostRun, finalized_bars, expected_bar, today_session, long_factors, event_block
from mp_v4_session import session_for
from mp_v4_freshness import evaluate_tick
from mp_v41_research import number, trend, rvol, liquidity, momentum
from mp_v47_research import medium_term
from mp_v41_filings import adjusted_history
from mp_v4_trade_report import levels
from mp_v4_postmarket import completed_bars

ENGINE="V5 SIMPLE"
WEIGHTS={"Intraday":(75,10,10,5),"Swing":(60,25,10,5)}

def simple_technical(raw,daily,mode,now):
    if raw is None or len(raw)<60:return None
    raw=raw.tail(650);c=raw.Close;p=float(c.iloc[-1])
    if p<=0 or not np.isfinite(p):return None
    ema20=c.ewm(span=20,adjust=False).mean().iloc[-1]
    ema50=c.ewm(span=50,adjust=False).mean().iloc[-1]
    diff=c.diff();g=diff.clip(lower=0).ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1]
    l=(-diff.clip(upper=0)).ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1]
    rsi=50 if g==l==0 else 100 if l==0 else 100-100/(1+g/l)
    macd=c.ewm(span=12,adjust=False).mean()-c.ewm(span=26,adjust=False).mean()
    hist=macd-macd.ewm(span=9,adjust=False).mean()
    tr=pd.concat([raw.High-raw.Low,(raw.High-c.shift()).abs(),(raw.Low-c.shift()).abs()],axis=1).max(axis=1)
    atr=number(tr.ewm(alpha=1/14,adjust=False,min_periods=14).mean().iloc[-1])
    rv,basis=rvol(raw,mode,now,post=True)
    high=float(raw.High.iloc[-21:-1].max()); support=float(raw.Low.iloc[-11:-1].min())
    bullish=p>ema20>ema50
    breakout=p>high
    daily_trend=trend(daily,20,50)
    hourly=weekly="UNAVAILABLE"
    if mode=="Intraday":
        # Consecutive 4-candle hours at the exchange open; exclude partial hours.
        ag=raw.resample("1h",label="left",closed="left",offset="15min").agg({"Close":"last","High":"size"})
        hourly=trend(ag.loc[ag.High.eq(4),["Close"]],5,10)
        secondary=hourly
    else:
        week=daily.Close.resample("W-FRI").last().dropna() if daily is not None and not daily.empty else pd.Series(dtype=float)
        if len(week) and week.index[-1].date()>daily.index[-1].date():week=week.iloc[:-1]
        weekly=trend(week.to_frame("Close"),5,10);secondary=weekly
    points={"Trend":30 if bullish else 10 if p>ema20 else 0,
            "RSI":10 if 50<=rsi<=72 else 5 if 45<=rsi<50 or 72<rsi<=78 else 0,
            "MACD":10 if macd.iloc[-1]>0 and hist.iloc[-1]>0 else 4 if hist.iloc[-1]>0 else 0,
            "Breakout":20 if breakout else 10 if bullish and atr and p>=high-.5*atr else 0}
    possible=70
    if rv is not None:
        possible+=15;points["Volume"]=15 if rv>=1.5 else 10 if rv>=1.1 else 5 if rv>=.8 else 0
    for name,value,weight in (("Daily",daily_trend,8),("Higher timeframe",secondary,7)):
        if value!="UNAVAILABLE":possible+=weight;points[name]=weight if value=="BULLISH" else 0
    total=sum(points.values())
    aligned=bullish and daily_trend==secondary=="BULLISH"
    # Do not use a distant support to manufacture huge stops or targets.
    nearby=support if atr and 0<p-support<=3*atr else None
    plan=levels(p,atr,nearby,mode,high if high>p else None)
    wide=bool(plan and atr and (p-plan["Stop Loss 2"]>4*atr or (p-plan["Stop Loss 2"])/p>(.035 if mode=="Intraday" else .12)))
    level_status="LEVELS UNAVAILABLE" if not plan else "WIDE RISK DISTANCE" if wide else "RESISTANCE BEFORE T1" if plan["Risk Reward"]<1.5 else "INDICATIVE ATR / STRUCTURE"
    if plan and atr:
        plan["Entry Low"]=round(max(plan["Stop Loss 1"]+.01,p-.25*atr),2);plan["Entry High"]=round(p+.25*atr,2)
    return {"Mode":mode,"Price":p,"Score":total/10,"Technical Coverage %":possible,"Technical detail":", ".join(f"{k} {v}" for k,v in points.items()),
            "Signal":"BUY SETUP" if bullish and total>=65 else "WATCH" if bullish else "NO BUY SETUP",
            "RSI":round(rsi,2),"EMA20":round(ema20,2),"EMA50":round(ema50,2),"MACD":round(float(macd.iloc[-1]),4),
            "ATR":atr,"ATR %":round(100*atr/p,2) if atr else None,"RVOL":rv,"RVOL Basis":basis,"Volume Ratio":rv,
            "Daily Confirmation":daily_trend,"Daily Trend":daily_trend,"15m Trend":trend(raw) if mode=="Intraday" else "N/A",
            "Hourly Trend":hourly,"Weekly Trend":weekly,"Timeframe Confirmation":"ALIGNED" if aligned else "UNAVAILABLE" if "UNAVAILABLE" in (daily_trend,secondary) else "NOT ALIGNED",
            "Breakout Confirmed":breakout,"Candle Finality":"COMPLETED","Level Status":level_status,
            **plan,"Candle time":raw.index[-1],"Analyzed At IST":now.isoformat(timespec="seconds")}

def valid_raw(entry,now):
    try:
        return entry["value"] if entry and entry["expires"]>now and (not entry.get("retrieved") or entry["retrieved"]<=now) else {}
    except (TypeError,KeyError):return {}

def simple_score(tech,research,now):
    vals,states=research_at(research,now); f,n,s=(vals[p] for p in PARTS)
    raw_n=valid_raw(research.get("news"),now);raw_f=valid_raw(research.get("fundamental"),now)
    mode=tech["Mode"];wt,wf,ws,wn=WEIGHTS[mode]
    technical=number(tech.get("Score")); tc=number(tech.get("Technical Coverage %")) or 0
    rankable=technical is not None and 0<=technical<=10 and tc>=70
    fc=number(f.get("Coverage")) or 0;sc=number(s.get("Coverage")) if s.get("Available") else 0;sc=100 if sc is None else sc
    nc=number(n.get("Confidence")) or 0
    fs=number(f.get("Score"));ss=number(s.get("Score Swing") if mode=="Swing" and s.get("Score Swing") is not None else s.get("Score"));ns=number(n.get("Score"))
    ss=ss if ss is not None and 0<=ss<=10 else None
    if ss is None:sc=0
    def earned(score,weight,coverage):return weight*(score or 0)/10*max(0,min(100,coverage))/100
    points=[wt*(technical or 0)/10,earned(fs,wf,fc),earned(ss,ws,sc),earned(ns,wn,nc)]
    total=round(sum(points),2) if rankable else None
    coverage=round((wt*tc+wf*fc+ws*sc+wn*nc)/100,1)
    event=raw_n.get("Event Risk","UNAVAILABLE")
    target_ok=raw_n.get("News Coverage Method") in {"JOURNAL + BULK + TARGETED RSS RESPONSE","TARGETED RSS CACHE / WITHIN ORIGINAL TTL"} and not raw_n.get("Targeted Check Pending") and not raw_n.get("Targeted Source Unavailable")
    restricted=mode=="Intraday" and tech.get("Intraday Eligible") is False
    risk=restricted or event_block(event) or "REVIEW" in str(tech.get("Corporate Action Status")) or tech.get("Liquidity Status") in {"LOW TURNOVER","WIDE SPREAD"} or tech.get("Level Status") in {"LEVELS UNAVAILABLE","WIDE RISK DISTANCE","RESISTANCE BEFORE T1"}
    watch=rankable and tech.get("Signal")=="BUY SETUP" and total>=(48 if mode=="Intraday" else 39) and not risk
    research_ok=bool(fs is not None and fs>=6 and fc>=60 and ss is not None and ss>=5 and sc>=50)
    if mode=="Swing":research_ok=research_ok and bool(f.get("Filing Published") and tech.get("Long Trend")=="BULLISH" and (number(tech.get("Relative Momentum 6M %")) or 0)>0)
    full=bool(rankable and tc==100 and research_ok and target_ok and event!="UNAVAILABLE")
    strong=bool(watch and full and total>=70 and coverage>=75 and tech.get("Timeframe Confirmation")=="ALIGNED" and tech.get("Breakout Confirmed") and (number(tech.get("RVOL")) or 0)>=1.5 and tech.get("Liquidity Status")=="HISTORICAL TURNOVER OK / DEPTH NOT LIVE" and tech.get("Market Regime")=="BULLISH" and str(tech.get("Corporate Action Status")) not in {"UNAVAILABLE","UNVERIFIED PRICE BASIS"})
    missing=[p.title()+": "+state for p,state in states.items() if state!="READY"]
    if restricted:missing.append("Delivery-only NSE series: intraday entry not eligible")
    if tc<100:missing.append("Technical coverage incomplete")
    if not target_ok:missing.append("Targeted news / event check pending or unavailable")
    if event=="UNAVAILABLE":missing.append("Official event evidence unavailable")
    if raw_f.get("Missing Parameters"):missing.append("Fundamental metrics: "+", ".join(raw_f["Missing Parameters"]))
    if not f.get("Provider Updated Time"):missing.append("Provider update timestamp unavailable")
    action="STRONG BUY" if strong else "BUY WATCH" if watch else "HOLD" if rankable and (total>=30 or risk) else "AVOID" if rankable else "DATA INCOMPLETE"
    return {"Technical /10":technical,"Technical Coverage %":tc,"Fundamental /10":fs,"Fundamental Coverage %":fc,"Sector /10":ss,"Sector Coverage %":sc,
        "News /10":ns,"News Confidence %":nc,"News Sentiment":n.get("Label"),"News Coverage Method":raw_n.get("News Coverage Method"),
        "Common Score /100":total,"Rank Score /100":total,"Data Coverage %":coverage,"Rank Status":"FULL" if full else "PARTIAL / RESEARCH ONLY" if rankable else "UNRANKED",
        "Recommendation":action,"Trade Confirmation":"CONFIRMED RESEARCH" if strong else "WATCH / NOT CONFIRMED" if watch else "RISK FILTER" if risk else "REVIEW",
        "Research Status":"EVIDENCE REVIEWED" if full else "PARTIAL / PENDING","Missing Parameters":"; ".join(missing) or "None reported",
        "Points breakdown":" · ".join(f"{k} {v:.2f}/{w}" for k,v,w in zip(("Technical","Fundamental","Sector","News"),points,(wt,wf,ws,wn))),
        **{p.title()+" Status":state for p,state in states.items()},"Fundamental source":f.get("Data Source"),"Fundamental retrieved":f.get("Retrieved UTC"),"Reporting period":f.get("Statement Period"),"Provider update time":f.get("Provider Updated Time"),"Filing Published":f.get("Filing Published"),"Filing URL":f.get("Filing URL"),
        "Financial Model":f.get("Financial Model"),"Sector":s.get("Sector"),"Sector method":s.get("Method"),"News latest publication":n.get("Latest Publication"),"News sources":raw_n.get("Sources"),"Event Risk":event,"Event Evidence":raw_n.get("Event Evidence"),
        "Research scored at":now.isoformat(timespec="seconds"),"Calibration Profile":"V5 FIXED / NOT OPTIMIZED","Calibration Weightage":"/".join(map(str,(wt,wf,ws,wn))),
        "_rankable":full,"_partial_rankable":rankable}

class SimpleMixin:
    simple_research=True
    def __init__(self,*a,**kw):
        super().__init__(*a,**kw)
        from mp_v49_history import AuditedCalibration
        self.calibration=AuditedCalibration(self.cache,self.api_key+"|v50-simple") if self.cache else None
        self.legacy_calibration=AuditedCalibration(self.cache,self.api_key) if self.cache and getattr(self,"is_post",False) else None
        self.calibration_profile={"id":"V5-FIXED","gap":2.,"spread":50.,"weights":dict(zip(("Technical","Fundamental","Sector","News"),WEIGHTS[self.mode]))}
        self.calibration_state={"status":"V5 FIXED HEURISTICS / COLLECTING NEW OBSERVATIONS"}
    def _score_row(self,tech,research,now):return simple_score(tech,research,now)
    def _publish(self,token,now):
        tech=self.tech.get(token)
        if not tech:return
        research=self.research.get(token,{})
        _,states=research_at(research,now)
        key=(str(tech.get("Candle time")),id(tech),tuple((id(research.get(part)),id((research.get(part) or {}).get("value")),states[part]) for part in PARTS),self.urgent_alerts.get(token,{}).get("id"))
        old=self.plans.get(token)
        if old and old[0]==key:return
        row=self._score_row(tech,research,now)
        if old and old[0][0]!=key[0]:self.latches.pop(token,None)
        self.plans[token]=(key,tech,row);self.rows[token]=row;self.expiry_rows.pop(token,None);self.revision+=1
    def enrich_report(self,frame):
        # No duplicate valuation, simulated replay or broad dashboard computations.
        if not frame.empty:frame["Calibration Status"]=self.calibration_state["status"]
        return frame
    def _validation_loop(self):
        # Separate V5 forward records; no expensive replay/optimization in the live path.
        if not self.signal_archive:return
        while not self.stop_event.is_set():
            if not getattr(self,"is_post",False):self.stop_event.wait(10);continue
            active,now,_=self._active()
            if not active:self.stop_event.wait(5);continue
            with self.lock:
                token=next((t for t in self.history if t not in self.validation_claimed),None)
                if token is not None:self.validation_claimed.add(token);h=self.history[token].copy()
            if token is None:self.stop_event.wait(10);continue
            self._resolve_archived(token,h,now)
            if self.calibration:
                try:
                    item=self.items[token];bars=h["daily"] if self.mode=="Swing" else h["intraday"]
                    self.calibration.resolve(self.mode,item["Exchange"]+":"+item["Symbol"],bars,now,self.open,h.get("factors",{}).get("Corporate Action Status",""))
                    if self.legacy_calibration:
                        self.legacy_calibration.resolve(self.mode,item["Exchange"]+":"+item["Symbol"],bars,now,self.open,h.get("factors",{}).get("Corporate Action Status",""))
                except Exception:pass
            self.stop_event.wait(.2)
    def _short_daily(self,token,session,now):
        if not session:raise ValueError("Completed session unavailable")
        identity=[int(token),self.items.get(token,{}).get("Exchange","INDEX"),self.items.get(token,{}).get("Symbol","INDEX")]
        name="day-v50"
        for label in ("day",name):
            if self.cache:
                ck=self.cache.history_key(self.api_key,identity,label,session);raw=self.cache.read_history(ck)
                if raw is not None:
                    f=completed_bars(raw,session,"day")
                    if len(f)>=60 and f.index[-1].date()==session.day:return f
        from mp_v47_cache import extend_daily
        f=extend_daily(self,token,identity,session,now,name) if self.cache else None
        if f is None and self.cache:f=extend_daily(self,token,identity,session,now)
        if f is None:f=self._fetch(token,360,"day")
        f=completed_bars(f,session,"day")
        if len(f)<60 or f.index[-1].date()!=session.day:raise ValueError("Latest completed daily history unavailable")
        if self.cache and now>=session.end+timedelta(minutes=2):self.cache.save_history(self.cache.history_key(self.api_key,identity,name,session),f)
        return f

class SimpleLiveRun(SimpleMixin,StableLiveRun):
    def _daily(self,token,now):return self._short_daily(token,session_for(self.open,now),now)
    def _catch_up(self,now,*,priority_only=False):
        # Repair missing 15m bars for all; 5m REST warm-up only candidates.
        session=today_session(self.open,now);e=expected_bar(session,now,15);e5=expected_bar(session,now,5)
        if e is None:return False
        if not hasattr(self,"simple_repair"):self.simple_repair={};self.simple_cursor=0
        with self.lock:
            tokens=[t for t in self.tokens if self.rows.get(t,{}).get("Recommendation") in {"BUY WATCH","STRONG BUY"}] if priority_only else self.tokens
            for _ in tokens:
                t=tokens[self.simple_cursor%len(tokens)];self.simple_cursor+=1
                if t not in self.history:continue
                buy=self.rows.get(t,{}).get("Recommendation") in {"BUY WATCH","STRONG BUY"}
                field="intraday" if self.tech.get(t,{}).get("Candle time")!=e else "five" if buy and self.entry5.get(t,(None,None))[1]!=e5 else None
                if field:
                    target=e if field=="intraday" else e5
                    attempted=self.simple_repair.get((t,field))
                    if attempted is None or attempted[0]!=target or now>=attempted[1]:break
            else:return False
            self.simple_repair[(t,field)]=(e if field=="intraday" else e5,now+timedelta(seconds=90));h=self.history[t];base=h.get(field,pd.DataFrame())
        try:
            from mp_v47_cache import warm_intraday
            interval="15minute" if field=="intraday" else "5minute"
            if field=="five" and len(base)<20:f=warm_intraday(self,t,now,interval,7)
            else:f=self._fetch(t,1,interval)
            f=adjusted_history(f,self.items[t],now,self.exchange_sources)[0]
            limit=e if field=="intraday" else e5
            f=f.loc[f.index<=limit]
            if not f.empty:
                union=pd.concat([base,f]).sort_index(kind="stable")
                with self.lock:
                    if self.history.get(t) is h:self.history[t]={**h,field:union.loc[~union.index.duplicated(keep="last")].tail(2500)}
        except Exception:pass
        return True
    def _refresh_sectors(self,now):return # use the cached mapped sector benchmark; no full-universe peer recalculation
    def _technical_one(self,t):
        now=self.now()
        if not self.open(now):return
        with self.lock:h=self.history.get(t);old=self.tech.get(t);plan=self.plans.get(t)
        if not h or h["day"]!=now.date():return
        daily=h["daily"];session=session_for(self.open,now)
        if not session or daily.empty or daily.index[-1].date()!=session.day:return
        if self.mode=="Swing":
            raw=daily
            if old and old.get("Candle time")==raw.index[-1] and old.get("Market Regime")==self.regimes.get(self.items[t]["Exchange"],"UNKNOWN"):return
        else:
            current=today_session(self.open,now);e=expected_bar(current,now,15);e5=expected_bar(current,now,5)
            if e is None:return
            candidate=bool(plan and plan[2].get("Recommendation") in {"BUY WATCH","STRONG BUY"})
            if candidate and t not in self.latches:
                tick=self.manager.tick_snapshot(t)
                if evaluate_tick(tick,now)["trade_fresh"]:
                    p=number(tick.get("last_price"));sl=number(plan[1].get("Stop Loss 1"));target=number(plan[1].get("Target 1"))
                    if p and ((sl and p<=sl) or (target and p>=target)):
                        with self.lock:
                            if self.plans.get(t) is plan:self.latches[t]="STOP REGION TOUCHED — setup invalidated" if sl and p<=sl else "TARGET REGION TOUCHED — do not chase"
            same=bool(old and old.get("Candle time")==e and old.get("Market Regime")==self.regimes.get(self.items[t]["Exchange"],"UNKNOWN"))
            if same and (not candidate or self.entry5.get(t,(None,None))[1]==e5):return
            if not hasattr(self,"simple_attempts"):self.simple_attempts={}
            slot=(int(now.timestamp())//15,id(h))
            if self.simple_attempts.get(t)==slot:return
            self.simple_attempts[t]=slot
            _,live=self.manager.tick_and_candles(t)
            if candidate:
                five=finalized_bars(h.get("five"),live,current,now,5,validated_history=True)
                if not five.empty and e5 is not None and five.index[-1]==e5 and pd.date_range(current.start,e5,freq="5min").isin(five.index).all():
                    with self.lock:self.entry5[t]=(trend(five),e5)
            if same:return
            raw=finalized_bars(h["intraday"],live,current,now,15,validated_history=True)
            if raw.empty or raw.index[-1]!=e or not pd.date_range(current.start,e,freq="15min").isin(raw.index).all():return
        tech=simple_technical(raw,daily,self.mode,now)
        if not tech:return
        tech.update(h.get("factors",{}))
        if self.mode=="Swing" and "Medium Term Evidence" not in tech:
            tech.update(medium_term(daily,self.benchmarks.get(self.items[t]["Exchange"])))
        tech.update(long_factors(daily,tech.get("ATR")))
        tech.update({"Market Regime":self.regimes.get(self.items[t]["Exchange"],"UNKNOWN"),"_calibration_profile":self.calibration_profile,"Intraday Eligible":self.items[t].get("Intraday Eligible",True)})
        if self.mode=="Intraday":tech["Session Return %"]=round(100*(float(raw.Close.iloc[-1])/float(daily.Close.iloc[-1])-1),2)
        with self.lock:
            if not self.stop_event.is_set():self.tech[t]=tech;self._publish(t,now)

class SimplePostRun(SimpleMixin,StablePostRun):
    def _completed(self,token,interval):
        return self._short_daily(token,self.session,self.now()) if interval=="day" else super()._completed(token,interval)
    def _post_one(self,token):
        now=self.now();item=self.items[token]
        daily,action=adjusted_history(self._completed(token,"day"),item,now,self.exchange_sources)
        raw=daily if self.mode=="Swing" else adjusted_history(self._completed(token,"15minute"),item,now,self.exchange_sources)[0]
        tech=simple_technical(raw,daily,self.mode,now)
        if not tech:raise ValueError("Technical indicators unavailable")
        factors={**momentum(daily,self.benchmarks.get(item["Exchange"])),**liquidity({},daily,post=True),"Corporate Action Status":action,"Market Regime":self.regimes.get(item["Exchange"],"UNKNOWN")}
        tech.update(factors);tech.update(long_factors(daily,tech.get("ATR")))
        tech.update({"Session Close Price":float(daily.Close.iloc[-1]),"_calibration_profile":self.calibration_profile,"Intraday Eligible":item.get("Intraday Eligible",True)})
        if not self._active()[0]:return
        with self.lock:
            self.history[token]={"day":self.session.day,"daily":daily,"intraday":raw if self.mode=="Intraday" else pd.DataFrame(),"factors":factors}
            self.tech[token]=tech;self.history_errors.pop(token,None);self.history_retry.pop(token,None);self._publish(token,now)
