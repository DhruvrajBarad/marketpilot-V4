"""Bounded announcement polling + event-driven two-mode research refresh.
Public feeds are best effort; no claim of push/news completeness or predictive price direction.
"""
from __future__ import annotations
import hashlib,json,re,os
from datetime import timedelta
from threading import Thread,Event
import pandas as pd
from mp_v42_exchange import NSE_NEWS,BSE_NEWS,normalize_event
from mp_v4_disk_cache import scope
from mp_v4_freshness import evaluate_tick
from mp_v41_research import number
from mp_v41_filings import event_assessment,adjusted_history
from mp_v44_news_journal import NewsJournal,FEEDS,fetch_feed,build_aliases,match_headline,google

POLL_SECONDS=60
MAX_ALERT_AGE=timedelta(hours=24)
IMPACT=re.compile(r"(?i)\b(?:financial results|quarterly results|earnings|profit warning|guidance|board meeting|dividend|bonus|split|rights issue|demerger|merger|acquisition|takeover|order win|(?:receiv|award|secur)\w*\s+(?:an?\s+)?(?:major\s+)?(?:order|contract)|default|fraud|regulatory|penalty|suspension|auditor.{0,25}resign|credit rating|downgrad\w*|upgrad\w*|insolvency|litigation|buyback|fund rais|stake sale|management change|resignation|insider|material event|plung\w*|surg\w*|profit warning|lower circuit|upper circuit)\b")
CATEGORIES={"RESULTS","BOARD MEETING","GUIDANCE","ORDER WIN","FRAUD","DEFAULT","REGULATORY","AUDITOR RESIGNATION","RISK KEYWORD REVIEW","SUSPENSION","SPLIT","BONUS","RIGHTS","DEMERGER","DIVIDEND"}

def is_impact(event):
    return str(event.get("category","")).upper() in CATEGORIES or bool(IMPACT.search(str(event.get("subject",""))))

def event_id(event):
    text=" ".join(re.sub(r"[^a-z0-9 ]"," ",str(event.get("subject","")).lower()).split())
    return hashlib.sha256((str(event.get("published_at"))+"|"+text).encode()).hexdigest()[:24]

def announcement_pages(source,now,notify):
    """Two short bulk requests (BSE capped at 3 pages). No session-cookie workaround."""
    start=now-timedelta(days=1)
    for exchange in ("NSE","BSE"):
        try:
            groups=[]
            if exchange=="NSE":
                payload=source._fetch(NSE_NEWS,{"index":"equities","from_date":start.strftime("%d-%m-%Y"),"to_date":now.strftime("%d-%m-%Y")})
                if not isinstance(payload,list):raise ValueError("Malformed NSE response")
                groups=[payload]
                for group in groups:
                    rows=[r for x in group if (r:=normalize_event(x,now,"NSE"))]
                    notify(rows)
            else:
                for page in range(1,4):
                    if source._stopped():return
                    data=source._fetch(BSE_NEWS,{"pageno":page,"strCat":"All","strPrevDate":start.strftime("%Y%m%d"),"strScrip":"","strSearch":"P","strToDate":now.strftime("%Y%m%d"),"strType":"C","subcategory":"-1"})
                    if not isinstance(data,dict) or not isinstance(data.get("Table"),list):raise ValueError("Malformed BSE response")
                    group=data["Table"]
                    rows=[r for x in group if (r:=normalize_event(x,now,"BSE"))]
                    notify(rows)
                    total=number((data.get("Table1") or [{}])[0].get("ROWCNT"))
                    if not group or total is not None and page*len(group)>=total:break
            source._status("Urgent "+exchange,"POLL RESPONSE / coverage not guaranteed",now)
        except Exception as exc:source._status("Urgent "+exchange,"UNAVAILABLE / "+type(exc).__name__,now)

def other_mode(run):
    return "Swing" if run.mode=="Intraday" else "Intraday"

class EventMixin:
    """Mixin on stable engine. One shared urgent ledger, no 1000-symbol duplicate WebSocket."""
    def _init_events(self):
        self.urgent_alerts={};self.urgent_seen={};self.urgent_revision=0;self.urgent_wake=Event();self.urgent_retry={};self.urgent_news_retry={}
        self.news_journal=NewsJournal(self.cache,self.api_key,self.now());self.bulk_headlines={};self.news_journal_primed=False;self.news_aliases=build_aliases(self.items)
        self.urgent_key=scope(self.api_key)+"|events-v44"
        if self.cache:
            found=self.cache.get("urgent_events_v44",self.urgent_key)
            if found:
                try:
                    saved=json.loads(found[0]);self.urgent_seen=saved.get("seen",{})
                    for token,it in self.items.items():
                        old=saved.get("alerts",{}).get(it["Exchange"]+":"+it["Symbol"])
                        if old and pd.Timestamp(old["until"])>pd.Timestamp(self.now()):
                            if getattr(self,"simple_research",False):
                                from mp_v51_identity import item_matches,alert_severity
                                official="EXCHANGE ANNOUNCEMENT" in old.get("evidence","")
                                if not official and not item_matches(old.get("title",""),it):continue
                                old={**old,"severity":alert_severity(old.get("category",""),old.get("title",""),official)}
                            # Previous-mode summaries are not fresh setups for the new run.
                            self.urgent_alerts[token]={**old,"mode_results":{},"pending":True}
                except Exception:pass
        self.urgent_revision=len(self.urgent_alerts)
    def _prime_news_journal(self,now):
        # Only the news worker calls this. Do not hold the live run lock
        # during the database query. Live feed items win over archived duplicates.
        if self.news_journal_primed:return
        try:
            recovered=self.news_journal.recent_headlines(self.items,now,3 if self.mode=="Intraday" else 14)
            with self.lock:
                for token,rows in recovered.items():
                    present=list(self.bulk_headlines.get(token,[]))
                    seen={(x["title"],str(x["Published UTC"])) for x in present}
                    present.extend(x for x in rows if (x["title"],str(x["Published UTC"])) not in seen)
                    self.bulk_headlines[token]=sorted(present,key=lambda x:pd.Timestamp(x["Published UTC"]),reverse=True)[:24]
            self._prime_cached_news(now)
        finally:
            # Failed archival recovery must not stop live targeted retrieval.
            self.news_journal_primed=True

    def _prime_cached_news(self,now):
        """Install already-computed, unexpired target-RSS scores in bulk. New
        journal publications, fresh events, or changed official risk force a
        new targeted check. Cached score dates never get extended."""
        from mp_v47_cache import prefetch_news,decode_factor,key,event_allows
        from mp_v41_filings import company_id,event_assessment
        news_account=self.api_key+("|v51-news" if getattr(self,"simple_research",False) else "")
        payloads=prefetch_news(self.cache,news_account,self.mode)
        for token,item in self.items.items():
            if self.stop_event.is_set():return
            identity=company_id(item)
            payload=payloads.get(key(news_account,identity,"news",self.mode))
            if not payload:continue
            stamp=self.now()
            entry=decode_factor(payload,"news",self.mode,stamp)
            if not entry:continue
            value=entry["value"]
            if getattr(self,"simple_research",False) and value.get("Identity Policy")!="STRICT_V51":continue
            if value.get("News Coverage Method")!="JOURNAL + BULK + TARGETED RSS RESPONSE" or value.get("Targeted Source Unavailable") or value.get("Targeted Check Pending"):continue
            try:
                cutoff=pd.Timestamp(entry["retrieved"])
                current,events=event_assessment(item,stamp,self.exchange_sources)
                if current.get("Event Risk")!=value.get("Event Risk") or any(pd.Timestamp(e["published_at"])>cutoff for e in events):continue
                with self.lock:
                    if "news" in self.research.get(token,{}) or not event_allows(entry,self.urgent_alerts.get(token),"news",stamp):continue
                    if any(pd.Timestamp(h["Published UTC"])>cutoff for h in self.bulk_headlines.get(token,[])):continue
                    cached={**entry,"value":{**value,**current,"News Coverage Method":"TARGETED RSS CACHE / WITHIN ORIGINAL TTL"}}
                    self._install_research_entry(token,"news",cached,stamp)
                    self.news_targeted.add((identity,"news"));self.company_cache[(identity,"news")]=cached
                    self._publish(token,stamp)
            except (ValueError,TypeError,KeyError,AttributeError):continue

    def _persist_events(self):
        if not self.cache or self.stop_event.is_set():return
        with self.lock:
            data={"seen":self.urgent_seen.copy(),"alerts":{self.items[t]["Exchange"]+":"+self.items[t]["Symbol"]:dict(v) for t,v in self.urgent_alerts.items()}}
        try:self.cache.put("urgent_events_v44",self.urgent_key,json.dumps(data,allow_nan=False))
        except Exception:pass
    def _start_events(self):
        tasks=[("urgent-news",self._urgent_loop),("market-rss",self._market_news_loop)]
        # The selected mode is recalculated by its normal urgent-priority
        # research queue. Companion-mode extra history calls are opt-in.
        if os.getenv("MP_COMPANION_NEWS_RESEARCH","0")=="1":tasks.append(("urgent-research",self._urgent_recalc_loop))
        for name,fn in tasks:
            t=Thread(target=fn,name="MarketPilot-"+name,daemon=True);self.threads.append(t);t.start()
    def _urgent_loop(self):
        if self.exchange_sources is None or os.getenv("MP_AUTO_EXCHANGE","1")=="0" or os.getenv("MP_URGENT_NEWS","1")=="0":return
        self.exchange_sources.load()
        while not self.stop_event.is_set():
            active,now,_=self._active()
            if active:
                # No per-stock requests; polling is separate from slow bulk filing tasks.
                try:
                    announcement_pages(self.exchange_sources,now,self._ingest_official)
                    for exchange in ("NSE","BSE"):
                        if self.stop_event.is_set():break
                        self.news_journal.backfill(self.exchange_sources,exchange,self.now(),self._ingest_official)
                except Exception:pass
            self.stop_event.wait(POLL_SECONDS)
    def _market_news_loop(self):
        if os.getenv("MP_URGENT_NEWS","1")=="0":return
        blocked={}
        while not self.stop_event.is_set():
            active,now,_=self._active()
            if active:
                feeds=dict(FEEDS)
                # On restart request archive-search windows for missing dates.
                # RSS/search is finite and not a guaranteed archive.
                if self.news_journal.market_force:
                    prior=self.news_journal.previous.get("Google News – India markets")
                    if prior and pd.Timestamp(now)-pd.Timestamp(prior)>pd.Timedelta(minutes=2):
                        start=pd.Timestamp(prior).date().isoformat();end=(now.date()+timedelta(days=1)).isoformat()
                        feeds["Google News – recovery search"]=google(f"India stocks companies NSE BSE site:moneycontrol.com OR site:economictimes.indiatimes.com OR site:business-standard.com after:{start} before:{end}")
                    self.news_journal.market_force=False
                for provider,url in feeds.items():
                    if self.stop_event.is_set():return
                    if blocked.get(provider,now)>now:continue
                    try:
                        rows=fetch_feed(url,self.now(),provider)
                        if self.stop_event.is_set():return
                        self._ingest_market(provider,rows,self.now())
                        self.news_journal.checkpoint(provider,self.now(),"OK / FINITE RSS WINDOW")
                    except Exception as exc:
                        blocked[provider]=now+timedelta(minutes=5)
                        self.news_journal.checkpoint(provider,self.now(),"UNAVAILABLE / "+type(exc).__name__)
            self.stop_event.wait(POLL_SECONDS)
    def _ingest_market(self,provider,rows,now):
        if self.stop_event.is_set():return
        archive=[];triggered=False
        for row in rows:
            tokens=match_headline(row["title"],self.news_aliases)
            labels=[self.items[t]["Exchange"]+":"+self.items[t]["Symbol"] for t in tokens]
            archive.append({**row,"Matched Symbols":", ".join(labels)})
            for t in tokens:
                news={"title":row["title"],"link":row["link"],"Published UTC":row["published_at"],"source":row["source"],"snippet":row.get("snippet","")}
                with self.lock:
                    old=self.bulk_headlines.get(t,[])
                    if not any(x["title"]==news["title"] and x["Published UTC"]==news["Published UTC"] for x in old):
                        self.bulk_headlines[t]=[news]+old[:23]
                event={"subject":row["title"],"published_at":row["published_at"],"source_url":row["link"],"category":"HEADLINE IMPACT REVIEW"}
                age=pd.Timestamp(now)-pd.Timestamp(event["published_at"])
                if 0<=age.total_seconds()<=MAX_ALERT_AGE.total_seconds() and is_impact(event):
                    triggered=self._register_urgent(t,event,now,False) or triggered
        self.news_journal.record(provider,archive,now)
        if triggered:self._persist_events();self.urgent_wake.set()
    def _ingest_official(self,rows,recovered=False):
        now=self.now()
        if self.stop_event.is_set() or not rows:return
        # Map exact listing or shared ISIN; archive every available timestamped
        # announcement (including ones that do not merit urgent price review).
        with self.exchange_sources.lock:
            reverse={}
            for t,item in self.items.items():
                for key in self.exchange_sources.item_keys(item):reverse.setdefault(key,[]).append(t)
            mapped=[];archive={}
            for row in rows:
                key=row["exchange"]+":"+row["symbol"]
                ident=row.get("isin") or self.exchange_sources.identity.get(key)
                tokens=set(reverse.get(key,[]))|set(reverse.get(ident,[]))
                archive.setdefault(row["exchange"]+" official",[]).append({**row,"Matched Symbols":", ".join(self.items[t]["Exchange"]+":"+self.items[t]["Symbol"] for t in sorted(tokens))})
                try:
                    age=(pd.Timestamp(now)-pd.Timestamp(row["published_at"])).total_seconds()
                    # Older recovered material events are reviewed, never called newly published.
                    limit=14*86400 if recovered else MAX_ALERT_AGE.total_seconds()
                    prior=self.news_journal.previous.get(row["exchange"]+" official")
                    eligible=0<=age<=limit and (age<=MAX_ALERT_AGE.total_seconds() or prior and pd.Timestamp(row["published_at"])>pd.Timestamp(prior))
                    if row.get("publication_known") and eligible and is_impact(row):
                        for t in tokens:mapped.append((t,row))
                except (KeyError,ValueError,TypeError):continue
        changed=[]
        for t,row in mapped:
            if self._register_urgent(t,row,now,official=True):changed.append(row)
        if changed:
            self.urgent_wake.set()
            self.exchange_sources._merge("events",changed,now)
            self._persist_events()
        for provider,group in archive.items():self.news_journal.record(provider,group,now)
    def _register_urgent(self,token,event,now,official,already_researched=False):
        if self.stop_event.is_set():return False
        eid=event_id(event);it=self.items[token]
        simple=getattr(self,"simple_research",False)
        if simple:
            from mp_v51_identity import item_matches,alert_severity
            if not official and not item_matches(event.get("subject",""),it):return False
            severity=alert_severity(event.get("category",""),event.get("subject",""),official)
        else:severity="MATERIAL_REVIEW"
        key=it["Exchange"]+":"+it["Symbol"]+"|"+eid
        with self.lock:
            if key in self.urgent_seen:return False
            self.urgent_seen[key]=now.isoformat()
            # Keep deduplication history bounded, long enough for source lookback.
            if len(self.urgent_seen)>15000:
                self.urgent_seen={k:v for k,v in self.urgent_seen.items() if pd.Timestamp(now)-pd.Timestamp(v)<pd.Timedelta(days=7)}
            existing=self.urgent_alerts.get(token)
            if existing and (pd.Timestamp(existing["published"])>pd.Timestamp(event["published_at"]) or simple and existing.get("severity")=="MATERIAL_REVIEW" and severity=="REFRESH_ONLY" and pd.Timestamp(existing["until"])>pd.Timestamp(now)):
                return False
            category=str(event.get("category","ANNOUNCEMENT"))
            self.urgent_alerts[token]={"id":eid,"title":str(event.get("subject",""))[:300],"published":str(event["published_at"]),
                "detected":now.isoformat(),"source":str(event.get("source_url",""))[:500],
                "evidence":("RECOVERED EXCHANGE ANNOUNCEMENT" if (pd.Timestamp(now)-pd.Timestamp(event["published_at"])).total_seconds()>86400 else "EXCHANGE ANNOUNCEMENT") if official else "HEADLINE / NOT FACT VERIFIED",
                "category":category,"severity":severity,"until":(min(now+timedelta(hours=2),pd.Timestamp(event["published_at"])+timedelta(hours=24)) if simple else now+timedelta(hours=2)).isoformat(),"pending":not already_researched,"mode_results":{}}
            self.urgent_retry.pop(token,None);self.urgent_news_retry.pop(token,None)
            # Invalidate only affected company news; no mass universe rescan.
            if not already_researched:
                if token in self.research and "news" in self.research[token]:self.research[token]["news"]={**self.research[token]["news"],"expires":now}
                from mp_v41_filings import company_id
                self.company_cache.pop((company_id(it),"news"),None)
                # Announced results/guidance can invalidate earlier fundamentals.
                if official and category in {"RESULTS","GUIDANCE"}:
                    if token in self.research and "fundamental" in self.research[token]:
                        self.research[token]["fundamental"]={**self.research[token]["fundamental"],"expires":now}
                    self.company_cache.pop((company_id(it),"fundamental"),None)
            self.urgent_revision+=1
            if already_researched:self._publish(token,now)
        return True
    def _headline_alerts(self,token,value,now):
        item=self.items[token]
        available=bool(value.get("Available") and value.get("Score") is not None)
        for event in value.get("Impact Headlines",[])[:12]:
            try:
                if 0<=(pd.Timestamp(now)-pd.Timestamp(event["published_at"])).total_seconds()<=MAX_ALERT_AGE.total_seconds() and self._register_urgent(token,event,now,False,already_researched=available):
                    if not available:self.urgent_news_retry[token]=now+timedelta(minutes=2)
                    self.urgent_wake.set();self._persist_events()
            except Exception:continue
        self.news_journal.record("Google News / targeted research",[{**x,"Matched Symbols":item["Exchange"]+":"+item["Symbol"]} for x in value.get("Relevant Headlines",[])],now)
        if value.get("Relevant Headlines"):self.news_journal.checkpoint("Google News / targeted research",now,"OK / TARGETED NONEXHAUSTIVE")
    def _urgent_news_done(self,token,claimed_id,done,value):
        # A fetch started before a new event may not clear its pending state.
        with self.lock:
            event=self.urgent_alerts.get(token)
            if event and event["id"]==claimed_id:
                if not (value.get("Available") and value.get("Score") is not None) and not (getattr(self,"simple_research",False) and value.get("News Coverage Method")=="JOURNAL + BULK + TARGETED RSS RESPONSE" and not value.get("Targeted Source Unavailable")):
                    self.urgent_news_retry[token]=done+timedelta(minutes=2)
                else:
                    self.urgent_news_retry.pop(token,None)
                    event["pending"]=False;event["mode_results"]={};event["researched"]=done.isoformat()
                    self.urgent_revision+=1
                    if event["category"] in {"RESULTS","GUIDANCE"}:
                        from mp_v41_filings import company_id
                        part=self.research.get(token,{}).get("fundamental")
                        if part:part["expires"]=done
                        self.company_cache.pop((company_id(self.items[token]),"fundamental"),None)
                    self._publish(token,done)
        self._headline_alerts(token,value,done)
        self.urgent_wake.set()
    def _event_overlay(self,token,row,now,event):
        if not event or pd.Timestamp(now)>=pd.Timestamp(event["until"]):return
        if getattr(self,"simple_research",False) and event.get("severity")=="REFRESH_ONLY":
            row.update({"News Alert":event["title"],"News Published IST":event["published"],"News Alert Evidence":event["evidence"],
                        "News Alert State":"RESEARCH QUEUED" if event["pending"] else "NEWS RESEARCH UPDATED"})
            if event["pending"] and row.get("Recommendation")=="STRONG BUY":
                row["Recommendation"]="BUY WATCH";row["Entry Status"]="NEWS RESEARCH PENDING / WATCH";row["Trade Confirmation"]="REVIEW"
            return
        row.update({"News Alert":event["title"],"News Published IST":event["published"],"News Detected IST":event["detected"],
                    "News Alert Source":event["source"],"News Alert Evidence":event["evidence"],
                    "News Review Until":event["until"],"News Alert State":"RESEARCH QUEUED" if event["pending"] else "REVIEW WINDOW",
                    "Risk Alert":"NEWS IMPACT REVIEW — "+event["category"],"Entry Status":"NEWS RISK REVIEW / BLOCKED"})
        # Do not present prior BUY classification as actionable during re-analysis.
        if row.get("Recommendation") in {"STRONG BUY","BUY WATCH","AVOID – DATA INCOMPLETE"}:
            row["Previous Recommendation"]=row["Recommendation"];row["Recommendation"]="HOLD — NEWS REVIEW"
    def alert_table(self):
        now=pd.Timestamp(self.now())
        with self.lock:
            result=[]
            for t,e in self.urgent_alerts.items():
                if pd.Timestamp(e["until"])<=now:continue
                item=self.items[t];m=e.get("mode_results",{})
                result.append({"Exchange":item["Exchange"],"Symbol":item["Symbol"],"News":e["title"],"Published":e["published"],"Detected":e["detected"],"Source":e["source"],"Evidence":e["evidence"],
                   "Intraday score":m.get("Intraday",{}).get("score"),"Intraday research":m.get("Intraday",{}).get("status","QUEUED / WAITING FOR DATA"),"Intraday recommendation":m.get("Intraday",{}).get("recommendation"),"Intraday research candle":m.get("Intraday",{}).get("candle"),
                   "Swing score":m.get("Swing",{}).get("score"),"Swing research":m.get("Swing",{}).get("status","QUEUED / WAITING FOR DATA"),"Swing recommendation":m.get("Swing",{}).get("recommendation"),"Swing research candle":m.get("Swing",{}).get("candle"),
                   "Both entries":"BLOCKED — NEWS REVIEW","Review until":e["until"]})
        return pd.DataFrame(result).sort_values("Detected",ascending=False) if result else pd.DataFrame()
    def _urgent_recalc_loop(self):
        while not self.stop_event.is_set():
            active,now,_=self._active()
            task=None
            if active and (getattr(self,"simple_research",False) or self.core_warmup_complete()):
                with self.lock:
                    for token,event in self.urgent_alerts.items():
                        if pd.Timestamp(event["until"])<=pd.Timestamp(now) or event["pending"]:continue
                        if len(event.get("mode_results",{}))==2 and all(v.get("score") is not None for v in event["mode_results"].values()):continue
                        if self.urgent_retry.get(token,now)>now:continue
                        task=(token,event["id"]);self.urgent_retry[token]=now+timedelta(seconds=60);break
            if task:
                try:self._recalculate_both(*task)
                except Exception:pass
            else:self.urgent_wake.wait(2);self.urgent_wake.clear()
    def _recalculate_both(self,token,eid):
        from mp_v4_auto_analysis import score_row, research_at
        from mp_v41_research import news_assessment,momentum,liquidity
        from mp_v43_stable import long_factors,today_session,expected_bar,finalized_bars
        from mp_v4_session import session_for
        from mp_v4_postmarket import completed_bars,complete_session
        import mp_v4_analysis_core as core
        now=self.now();it=self.items[token];post=bool(getattr(self,"is_post",False))
        with self.lock:
            if self.urgent_alerts.get(token,{}).get("id")!=eid:return
            entry={p:dict(v) for p,v in self.research.get(token,{}).items()}
            hist=self.history.get(token,{}).copy();plan=self.plans.get(token)
        values,states=research_at(entry,now)
        result={}
        session=session_for(self.open,now)
        expected=expected_bar(today_session(self.open,now),now,15) if not post and self.mode=="Intraday" else None
        valid_plan=bool(plan and session and (pd.Timestamp(plan[1]["Candle time"]).date()==session.day if post or self.mode=="Swing" else pd.Timestamp(plan[1]["Candle time"])==expected))
        simple=getattr(self,"simple_research",False)
        if valid_plan and (simple or all(v=="READY" for v in states.values())):
            result[self.mode]={"score":number(plan[2].get("Common Score /100")),"status":"RECALCULATED / NEWS REVIEW","recommendation":plan[2].get("Recommendation"),"candle":str(plan[1].get("Candle time"))}
        else:result[self.mode]={"score":None,"status":"RESEARCH DATA PENDING"}
        other=other_mode(self)
        result[other]={"score":None,"status":"RESEARCH DATA PENDING"}
        if (simple or all(v=="READY" for v in states.values())) and hist.get("daily") is not None and "news" in entry:
            daily=hist["daily"];session=session_for(self.open,now)
            if session and not daily.empty and daily.index[-1].date()==session.day:
                raw=daily;five=None;ready=True
                if other=="Intraday":
                    today=session if post else today_session(self.open,now)
                    requested=self.now()
                    raw=self._fetch(token,14,"15minute")
                    if post:
                        raw=completed_bars(raw,today,"15minute")
                        ready=complete_session(raw,today,"15minute") and pd.date_range(today.start,today.end-timedelta(minutes=15),freq="15min").isin(raw.index).all()
                    else:
                        end=expected_bar(today,requested,15)
                        raw=finalized_bars(raw,pd.DataFrame(),today,requested,15)
                        ready=end is not None and not raw.empty and raw.index[-1]==end and pd.date_range(today.start,end,freq="15min").isin(raw.index).all()
                    raw,_=adjusted_history(raw,it,now,self.exchange_sources)
                if ready and not raw.empty:
                    if simple:
                        from mp_v50_simple import simple_technical
                        tech=simple_technical(raw,daily,other,now)
                    else:tech,err=core.analyze_stock(it["Symbol"],it["Exchange"],"1y" if other=="Swing" else "14d","1d" if other=="Swing" else "15m",other,self.broad.get(it["Exchange"],"UNKNOWN"),raw_override=raw,daily_override=daily,now_fn=self.now,open_fn=lambda _:False,include_chart=False,five_override=five,stable_research=True)
                    if tech:
                        tech.update({**momentum(daily,self.benchmarks.get(it["Exchange"])),**liquidity({},daily,post=True),**long_factors(daily,tech.get("ATR")),"Corporate Action Status":hist.get("factors",{}).get("Corporate Action Status","UNVERIFIED PRICE BASIS"),"Market Regime":self.regimes.get(it["Exchange"],"UNKNOWN"),"_stable_research":True})
                        if other=="Swing" and (tech.get("Long Trend")!="BULLISH" or (number(tech.get("Relative Momentum 6M %")) or 0)<=0):tech["Signal"]="WATCH"
                        evt,events=event_assessment(it,now,self.exchange_sources)
                        prev=values["news"];profile=values["fundamental"].get("Profile") or {}
                        n=news_assessment((entry["news"].get("value") or {}).get("Headlines",[]) if simple else prev.get("Headlines",[]),now,profile.get("shortName") or it["Name"],it["Symbol"],events,mode=other,allow_model=not simple,**({"strict_identity":True,"identity_names":(it.get("Official Name"),it.get("Name"))} if simple else {}))
                        n.update(evt)
                        if simple:
                            for field in ("Targeted Check Pending","Targeted Source Unavailable","News Coverage Method"):n[field]=(entry["news"].get("value") or {}).get(field)
                        re={**entry,"news":{**entry["news"],"value":n}}
                        if self.calibration and not simple:tech["_calibration_profile"]=self.calibration.profile(other)
                        other_row=self._score_row(tech,re,now) if simple else score_row(tech,re,now)
                        if other_row["_rankable"] or simple and other_row["_partial_rankable"]:result[other]={"score":number(other_row["Common Score /100"]),"status":"RECALCULATED / NEWS REVIEW"+(" / HISTORICAL SECTOR" if other=="Intraday" else ""),"recommendation":other_row["Recommendation"],"candle":str(raw.index[-1])}
        with self.lock:
            if self.urgent_alerts.get(token,{}).get("id")==eid and not self.stop_event.is_set():
                if self.urgent_alerts[token].get("mode_results")!=result:
                    self.urgent_alerts[token]["mode_results"]=result
        self._persist_events()
