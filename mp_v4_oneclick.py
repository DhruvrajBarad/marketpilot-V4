"""One-click fixed-universe launch and complete constituent report; no Streamlit dependency."""
from __future__ import annotations
from dataclasses import dataclass
from threading import RLock, Event, Thread
from datetime import datetime, timedelta
from mp_v4_session import session_for
from itertools import zip_longest
from zoneinfo import ZoneInfo
import pandas as pd
from universe500 import read_members,read_constituent_metadata,ConstituentMembers
from mp_v4_trade_report import build_shortlist, historical_shortlist

IST=ZoneInfo("Asia/Kolkata")
ACTIVE_SOCKET_STATES={"CONNECTING","CONNECTED","CONNECTED_NO_TICKS"}

class SetupError(ValueError):
    """Actionable validation error safe for display."""

def normalized_members(exchange, raw):
    def clean(value):
        value=str(value).strip().upper()
        if exchange=="BSE" and value.endswith(".0") and value[:-2].isdigit():
            value=value[:-2]
        return value
    values=list(dict.fromkeys(clean(x) for x in raw if x is not None and not pd.isna(x) and str(x).strip().upper() not in {"","NAN","NONE"}))
    maximum=501 if exchange=="BSE" else 500
    if not 500<=len(values)<=maximum:
        raise SetupError(f"{exchange}: expected 500{'–501' if exchange=='BSE' else ''} distinct constituents; received {len(values)}. Supply the correct official constituent file.")
    return values

def read_bse_csv(data):
    try: return ConstituentMembers(normalized_members("BSE",read_members(data)),read_constituent_metadata(data,"BSE"))
    except SetupError: raise
    except Exception as exc: raise SetupError("BSE 500 CSV requires Symbol, Scrip Code or Security Code and a complete constituent list.") from exc

@dataclass
class Universe:
    mapped: pd.DataFrame
    inventory: pd.DataFrame

def build_universe(master,nse_members,bse_members,nse_metadata=None,bse_metadata=None,aliases=None):
    """Match one official constituent to one unique EQ token, retaining missing/ambiguous rows."""
    needed={"exchange","tradingsymbol","instrument_token"}
    if master is None or not needed.issubset(master.columns):
        raise SetupError("Zerodha equity instrument master is unavailable. Check Access Token and try again.")
    members={"NSE":normalized_members("NSE",nse_members),"BSE":normalized_members("BSE",bse_members)}
    m=master.copy()
    m["exchange"]=m["exchange"].astype(str).str.upper()
    m["tradingsymbol"]=m["tradingsymbol"].astype(str).str.strip().str.upper()
    m["instrument_token"]=pd.to_numeric(m["instrument_token"],errors="coerce")
    m=m.loc[m.instrument_token.notna() & m.instrument_token.gt(0) & (m.instrument_token%1==0)].copy()
    m.instrument_token=m.instrument_token.astype("int64")
    from mp_v51_identity import series_of, symbol_root, NSE_SUFFIXES, DELIVERY_ONLY, name_phrase
    if "instrument_type" in m:
        typ=m.instrument_type.astype(str).str.upper()
        # Some master feeds name REIT/InvIT units explicitly instead of EQ.
        units=m.exchange.eq("NSE") & m.tradingsymbol.map(series_of).isin({"RR","RT","IV","ID"}) & typ.isin({"REIT","INVIT"})
        m=m.loc[typ.eq("EQ")|units]
    if "segment" in m: m=m.loc[~m.segment.astype(str).str.upper().eq("INDICES")]
    m=m.drop_duplicates(["exchange","tradingsymbol","instrument_token"]).reset_index(drop=True)
    nse_metadata=nse_metadata or {};bse_metadata=bse_metadata or {};aliases=aliases or {}
    import re
    def verified_isin(value):
        v=str(value).strip().upper() if value is not None else ""
        return v if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}[0-9]",v) else ""
    by_isin={verified_isin(v.get("isin")):v for v in nse_metadata.values() if verified_isin(v.get("isin"))}
    lookup={};master_isins={};conflicts=set()
    for row in m.to_dict("records"):
        exchange=row["exchange"]
        if exchange not in members: continue
        raw_isin=verified_isin(row.get("isin"))
        meta=nse_metadata.get(row["tradingsymbol"],{}) if exchange=="NSE" else (bse_metadata.get(str(row.get("exchange_token") or "").removesuffix(".0")) or bse_metadata.get(row["tradingsymbol"]) or by_isin.get(raw_isin,{}))
        expected_isin=verified_isin(meta.get("isin"))
        if raw_isin and expected_isin and raw_isin!=expected_isin:
            conflicts.add(int(row["instrument_token"]))
            meta={}
        if meta:
            if expected_isin and not raw_isin:row["isin"]=expected_isin
            row["official_sector"]=meta.get("sector");row["official_company_name"]=meta.get("shortName");row["classification_source"]=meta.get("classification_source")
        # For symbol renames, only a real ISIN in the actual broker master is
        # accepted; never use an inferred/enriched ISIN as proof of an alias.
        if raw_isin:master_isins.setdefault((exchange,raw_isin),{})[int(row["instrument_token"])]=row
        keys={row["tradingsymbol"]}
        if exchange=="BSE" and row.get("exchange_token") is not None:
            keys.add(str(row["exchange_token"]).strip().upper().removesuffix(".0"))
        for key in keys: lookup.setdefault((exchange,key),{}).setdefault(int(row["instrument_token"]),row)
    entries=[]; selected={}
    for exchange,values in members.items():
        for code in values:
            candidates=lookup.get((exchange,code),{})
            constituent=(nse_metadata if exchange=="NSE" else bse_metadata).get(code,{})
            wanted_isin=verified_isin(constituent.get("isin"))
            mismatch=any(t in conflicts or (wanted_isin and verified_isin(r.get("isin")) and wanted_isin!=verified_isin(r.get("isin"))) for t,r in candidates.items())
            if mismatch:candidates={}
            explicit=aliases.get(exchange+":"+code)
            mapping_method="EXACT SYMBOL / CODE"
            if not candidates and wanted_isin:
                candidates={t:r for t,r in master_isins.get((exchange,wanted_isin),{}).items() if t not in conflicts}
                if candidates:mapping_method="BROKER MASTER ISIN"
            if not candidates and not mismatch and isinstance(explicit,str) and explicit.startswith(exchange+":"):
                candidates={t:r for t,r in lookup.get((exchange,explicit.split(":",1)[1]),{}).items() if t not in conflicts and (not wanted_isin or not verified_isin(r.get("isin")) or wanted_isin==verified_isin(r.get("isin")))}
                if candidates:mapping_method="EXPLICIT ALIAS"
            if not candidates and not mismatch and exchange=="NSE":
                # Official Nifty list uses unsuffixed symbols; Kite may list the
                # current NSE cash-market series (e.g. RR, BE). Require one
                # exact root, allowed security series and compatible evidence.
                series_candidates={}
                for suffix in NSE_SUFFIXES:
                    for token,row in lookup.get((exchange,code+"-"+suffix),{}).items():
                        if token in conflicts:continue
                        raw_isin=verified_isin(row.get("isin"))
                        if wanted_isin and raw_isin and wanted_isin!=raw_isin:continue
                        exact_name=name_phrase(constituent.get("shortName")) and name_phrase(constituent.get("shortName"))==name_phrase(row.get("name"))
                        same_isin=bool(wanted_isin and raw_isin==wanted_isin)
                        # BE/BZ also contain rights entitlements; require identity
                        # confirmation rather than accepting the suffix alone.
                        if suffix in {"BE","BZ"} and not (same_isin or exact_name):continue
                        series_candidates[token]=row
                if series_candidates:candidates=series_candidates;mapping_method="EXACT NSE CASH SERIES"
            entry={"Exchange":exchange,"Constituent":code,"Symbol":code,"Token":None,"Mapping Method":"UNAVAILABLE","Instrument Series":None,"Intraday Eligible":False,
                   "Mapping Status":"MAPPING_ERROR: ISIN CONFLICT" if mismatch else "MAPPING_ERROR: NOT FOUND"}
            if len(candidates)==1:
                token,row=next(iter(candidates.items()))
                if constituent and wanted_isin and (verified_isin(row.get("isin"))==wanted_isin or mapping_method=="EXACT NSE CASH SERIES" and not verified_isin(row.get("isin"))):
                    row={**row,"isin":wanted_isin,"official_sector":constituent.get("sector") or row.get("official_sector"),"official_company_name":constituent.get("shortName") or row.get("official_company_name"),"classification_source":constituent.get("classification_source") or row.get("classification_source")}
                series=series_of(row["tradingsymbol"]) if exchange=="NSE" else "EQ"
                eligible=series not in DELIVERY_ONLY
                row={**row,"instrument_series":series,"intraday_eligible":eligible}
                entry.update(Symbol=row["tradingsymbol"],Token=token,**{"Mapping Status":"MAPPED","Mapping Method":mapping_method,"Instrument Series":series,"Intraday Eligible":eligible})
                selected.setdefault(token,[]).append((entry,row))
            elif candidates: entry["Mapping Status"]="MAPPING_ERROR: AMBIGUOUS"
            entries.append(entry)
    # Two constituent rows must never collapse into a single subscribed token.
    mapped=[]
    for token,matches in selected.items():
        if len(matches)!=1:
            for entry,_ in matches: entry.update(Token=None,**{"Mapping Status":"MAPPING_ERROR: DUPLICATE TOKEN","Mapping Method":"UNAVAILABLE","Intraday Eligible":False})
        else: mapped.append(matches[0][1])
    inventory=pd.DataFrame(entries)
    inventory["Token"]=pd.array(inventory["Token"],dtype="Int64")
    # Alternate exchanges so initial history and research work progresses on both.
    by_exchange=[[r for r in mapped if r["exchange"]==ex] for ex in ("NSE","BSE")]
    interleaved=[r for pair in zip_longest(*by_exchange) for r in pair if r is not None]
    frame=pd.DataFrame(interleaved) if interleaved else m.iloc[:0].copy()
    return Universe(frame,inventory)

def full_report(inventory,scored,mode=None,post=False):
    """Join only subscribed token results, retaining every constituent and explicit unavailable states."""
    inv=inventory.copy()
    if inv.empty: return inv
    mapped=inv.loc[inv.Token.notna()].copy()
    missing=inv.loc[inv.Token.isna()].copy()
    if scored is None or scored.empty: scored=pd.DataFrame(columns=["Token"])
    scored=scored.copy()
    if mode is not None and "Mode" in scored:
        scored=scored.loc[scored["Mode"].eq(mode)].copy()
    # Engine must emit exactly one row per subscribed instrument.
    scored=scored.drop_duplicates(subset="Token",keep="last")
    scored["Token"]=pd.to_numeric(scored["Token"],errors="coerce").astype("Int64")
    scored=scored.loc[scored.Token.notna()].drop(columns=["Exchange","Symbol","Constituent","Mapping Status"],errors="ignore")
    result=mapped.merge(scored,on="Token",how="left",validate="one_to_one")
    if "Analysis Status" not in result: result["Analysis Status"]="WAITING FOR FRESH TICK"
    else: result["Analysis Status"]=result["Analysis Status"].fillna("WAITING FOR FRESH TICK")
    if "Feed Status" not in result: result["Feed Status"]="NO TICK"
    else: result["Feed Status"]=result["Feed Status"].fillna("NO TICK")
    missing=missing.assign(**{"Feed Status":"MAPPING_ERROR","Analysis Status":missing["Mapping Status"],
                             "Recommendation":"DATA INCOMPLETE","Data Source":"Unavailable"})
    result=pd.concat([result,missing],ignore_index=True)
    if mode is not None: result["Mode"]=mode
    for col in ("Rank","Common Score /100","Technical /10","Fundamental /10","News /10","Sector /10","AI Consistency /10","Data Coverage %","LTP","Trade Age (s)"):
        if col not in result: result[col]=pd.NA
        result[col]=pd.to_numeric(result[col],errors="coerce")
    result["Rank"]=result["Rank"].astype("Int64")
    if "History Status" not in result: result["History Status"]="PENDING"
    if "Research attempted components" not in result: result["Research attempted components"]=0
    result["Research attempted components"]=pd.to_numeric(result["Research attempted components"],errors="coerce").fillna(0).astype(int)
    # The primary report is strict: an old quote is retained only as diagnostic
    # evidence, never as the live LTP. Incomplete components remain visible but
    # a final V4 score and recommendation require a live, fully ranked row.
    if "Last received LTP" not in result:result["Last received LTP"]=result["LTP"] if not post else pd.NA
    live=result["Feed Status"].eq("HISTORICAL" if post else "LIVE") & result.Token.notna()
    if post:
        if {"Trading Date","Last Candle Time","Report Type"}.issubset(result.columns):
            candle_date=pd.to_datetime(result["Last Candle Time"],errors="coerce",utc=True).dt.tz_convert(IST).dt.strftime("%Y-%m-%d")
            live=live & result["Report Type"].eq("POST MARKET") & candle_date.eq(result["Trading Date"])
        else:
            live=live & False
        result["Report Type"]="POST MARKET"
    else:
        result["Report Type"]="LIVE"
    result.loc[~live,"LTP"]=pd.NA
    stable=result.get("Research Engine",pd.Series("",index=result.index)).isin(["V4.3 COMPLETED RESEARCH","V4.4 COMPLETED RESEARCH"])
    result.loc[(~live & ~stable) | ~(result["Analysis Status"].eq("COMPLETE") | (result["Analysis Status"].eq("PARTIAL RESEARCH") & result.get("Rank Status",pd.Series("",index=result.index)).eq("PARTIAL / RESEARCH ONLY"))),"Rank"]=pd.NA
    incomplete=result["Rank"].isna()
    result.loc[incomplete,"Common Score /100"]=pd.NA
    if "Rank Score /100" in result:result.loc[incomplete,"Rank Score /100"]=pd.NA
    if "Rank Status" in result:result.loc[incomplete,"Rank Status"]="UNRANKED"
    if "Recommendation" not in result: result["Recommendation"]="DATA INCOMPLETE"
    result.loc[incomplete,"Recommendation"]="DATA INCOMPLETE"
    result.loc[result.Token.isna(),"History Status"]="MAPPING_ERROR"
    if "Missing Parameters" not in result:result["Missing Parameters"]=""
    result.loc[result.Token.isna(),"Missing Parameters"]="Instrument mapping unavailable — verify official symbol/ISIN and Zerodha master"
    no_candle=result.Token.notna() & result["Technical /10"].isna()
    result.loc[no_candle,"Missing Parameters"]="Technical: valid completed candle/history unavailable; "+result.loc[no_candle,"Missing Parameters"].fillna("").astype(str)
    waiting=result["Analysis Status"].eq("WAITING FIRST COMPLETED 15m")
    if "Calculation Detail" in result:
        result.loc[waiting,"Missing Parameters"]=result.loc[waiting,"Calculation Detail"].fillna("")
    # Even before the first completed candle explain which other factors are
    # pending/unavailable. Mapping errors cannot be evaluated at all.
    for part in ("Fundamental","News","Sector"):
        col=part+" Status"
        if col not in result:result[col]="PENDING"
        pending=no_candle & ~result[col].eq("READY")
        result.loc[pending,"Missing Parameters"]=result.loc[pending,"Missing Parameters"].fillna("")+"; "+part+": "+result.loc[pending,col].fillna("PENDING").astype(str)
    result=result.sort_values(["Rank","Exchange","Constituent"],na_position="last",kind="stable").reset_index(drop=True)
    # V3 is an internal gate; this edition exports just the V4 report.
    return result.drop(columns=["V3 Integrated /100","V3 Coverage %","V3 Signal"],errors="ignore")

class OneClickReport:
    """Lifecycle coordinator. Same live session/selection is idempotent; no redundant sockets."""
    def __init__(self,manager,controller,cache=None,auto_transition=False,now_fn=None):
        self.manager=manager; self.controller=controller
        self.lock=RLock()
        self.universe=None; self.sources={}; self.started_at=None
        self.last_shortlist=None; self.snapshot_key=None
        self.cache=cache; self.auto_transition=auto_transition
        self.now_fn=now_fn or (lambda:datetime.now(IST))
        self.config=None; self.scheduler_stop=Event(); self.scheduler=None
        self.saved_at=None; self.saved_identity=None; self.saved_revision=None; self.pending_snapshot=None
        self.transition_error=None; self.retry_at=None
    def _ensure_scheduler(self):
        if not self.auto_transition or self.scheduler and self.scheduler.is_alive(): return
        self.scheduler_stop=Event()
        stop=self.scheduler_stop
        def loop():
            while not stop.wait(15):
                try:
                    with self.lock:self._transition()
                    # Do not hold the service/UI lock during DB writes.
                    self._checkpoint_background()
                except Exception:
                    # Retry next clock check; never promote a historical report to live.
                    pass
        self.scheduler=Thread(target=loop,name="MarketPilot-session-clock",daemon=True)
        self.scheduler.start()
    def _due_snapshot(self,run,now):
        return (self.saved_at is None or self.saved_identity is None
                or self.saved_identity[:3]!=(id(run),run.mode,bool(getattr(run,"is_post",False)))
                or (now-self.saved_at).total_seconds()>=60)
    def _checkpoint_background(self):
        """One bounded most-recent snapshot, prepared outside the UI thread.
        Also works while a live or post-market report has no browser refresh."""
        with self.lock:
            run=self.controller.current()
            if not self.cache or not run or self.universe is None or run.stop_event.is_set():return
            now=run.now()
            if not self._due_snapshot(run,now):return
            pending=self.pending_snapshot
            self.pending_snapshot=None
            inv=self.universe.inventory
            if pending and (pending[0] is not run or (now-pending[3]).total_seconds()>30):pending=None
            if not pending and getattr(run,"is_post",False) and self.saved_revision==(id(run),run.revision):return
        if pending:
            _,frame,shortlist,observed,revision=pending
        else:
            with run.lock:
                if not run.tech:return
            revision=getattr(run,"revision",None)
            frame=self._frame(run,(),inventory=inv)
            observed=run.now()
            shortlist=build_shortlist(frame,run.mode,observed,post=bool(getattr(run,"is_post",False)))
        if frame.empty or not frame.Rank.notna().any():return
        with self.lock:
            if self.controller.current() is not run or run.stop_event.is_set():return
        self._save_snapshot(run,frame,shortlist,observed,revision)
    def _save_snapshot(self,run,frame,shortlist,now,revision=None):
        if getattr(run,"signal_archive",None):run.signal_archive.record(frame,now)
        if getattr(run,"calibration",None) and hasattr(run.calibration,"review"):
            try:
                from mp_v48_calibration import capture_frame
                if not run.stop_event.is_set():
                    if not getattr(run,"simple_research",False):capture_frame(run,frame,run.now())
                    if hasattr(run.calibration,"capture_research"):run.calibration.capture_research(run,frame,run.now())
                    run.calibration_capture_error=None
            except Exception as exc:run.calibration_capture_error=type(exc).__name__  # retry on next checkpoint
        if self.cache.save_report(run.api_key,run.mode,frame,shortlist):
            with self.lock:
                if self.controller.current() is run:
                    self.saved_at=now
                    self.saved_revision=(id(run),revision)
                    self.saved_identity=(id(run),run.mode,bool(getattr(run,"is_post",False)),int(frame.Rank.notna().sum()))
    def _frame(self,run,holdings,inventory=None):
        post=bool(getattr(run,"is_post",False))
        frame=full_report(self.universe.inventory if inventory is None else inventory,run.report(holdings),run.mode,post=post)
        now=run.now()
        frame["Report IST"]=now.isoformat(timespec="seconds")
        if post and run.session:
            frame["Trading Date"]=str(run.session.day)
            frame["Session End IST"]=run.session.end.isoformat()
            frame["Calendar Source"]=run.session.source
        elif not post:
            frame["Trading Date"]=now.date().isoformat()
        return frame
    def _transition(self):
        if not self.config or self.universe is None: return
        key,access,mode,master,calendar,aliases=self.config
        now=self.now_fn(); post=not calendar(now)
        prior=self.controller.current()
        session=session_for(calendar,now) if post else None
        if prior and not prior.stop_event.is_set() and bool(getattr(prior,"is_post",False))==post and (not post or prior.session==session):
            return
        if self.retry_at and now<self.retry_at:return
        try:
            if prior: prior.stop()
            self.manager.stop()
            if not post:
                self.manager.start(key,access,self.universe.mapped.instrument_token.astype(int).tolist())
            self.controller.start(self.manager,key,access,self.universe.mapped,master,mode,calendar,aliases,post=post,cache=self.cache,now_fn=self.now_fn)
            self.last_shortlist=None; self.snapshot_key=None; self.pending_snapshot=None
            self.started_at=now;self.transition_error=None;self.retry_at=None
        except Exception as exc:
            self.controller.stop();self.manager.stop()
            self.transition_error="Automatic session switch failed ("+type(exc).__name__+"). Check daily Zerodha authorisation or click Generate again. Retrying in 2 minutes."
            self.retry_at=now+timedelta(minutes=2)
    def generate(self,key,access,mode,load_master,load_nse,load_bse,calendar_factory,aliases=None):
        if not key or not access: raise SetupError("Complete Zerodha Login before generating the report.")
        if mode not in {"Swing","Intraday"}: raise SetupError("Choose Swing or Intraday.")
        with self.lock:
            # Validate both constituent universes, no silent substitute.
            raw_nse=load_nse();nse=normalized_members("NSE",raw_nse)
            raw_bse,source=load_bse()
            bse=normalized_members("BSE",raw_bse)
            master=load_master(key,access)
            universe=build_universe(master,nse,bse,getattr(raw_nse,"metadata",{}),getattr(raw_bse,"metadata",{}),aliases)
            tokens=universe.mapped.instrument_token.astype(int).tolist()
            if not tokens: raise SetupError("None of the constituent instruments matched the Zerodha master.")
            if len(tokens)>1001: raise SetupError("Unexpected universe size; check constituent mapping.")
            calendar=calendar_factory()
            now=self.now_fn(); post=not calendar(now)
            prior=self.controller.current()
            state,_,_,active_tokens=self.manager.snapshot()
            same_session=bool(prior and prior.api_key==key and prior.access==access)
            same_socket=same_session and state in ACTIVE_SOCKET_STATES and set(active_tokens)==set(tokens)
            same_post=bool(post and same_session and getattr(prior,"is_post",False) and prior.session==session_for(calendar,now))
            same_symbols=bool((same_post or (not post and same_socket)) and len(prior.items)==len(tokens) and all(prior.items.get(int(r.instrument_token),{}).get("Symbol")==r.tradingsymbol and prior.items.get(int(r.instrument_token),{}).get("Exchange")==r.exchange for r in universe.mapped.itertuples()))
            if same_symbols:
                metadata_fields=(("isin","ISIN"),("official_sector","Official Sector"),("official_company_name","Official Name"),("classification_source","Classification Source"))
                for r in universe.mapped.to_dict("records"):
                    for source,field in metadata_fields:
                        value=r.get(source)
                        if value is not None and pd.notna(value) and str(value).strip() and str(value)!=prior.items[int(r["instrument_token"])].get(field):
                            same_symbols=False;break
                    if not same_symbols:break
                same_symbols=same_symbols and prior.aliases==(aliases or {})
            if same_symbols and prior.mode==mode and not prior.stop_event.is_set():
                if self.universe is None or not self.universe.inventory.equals(universe.inventory):
                    self.last_shortlist=None; self.snapshot_key=None; self.pending_snapshot=None
                self.universe=universe
                self.config=(key,access,mode,master,calendar,aliases)
                self.sources={"NSE":"Nifty Indices constituent CSV","BSE":source}
                self._ensure_scheduler()
                return universe
            self.last_shortlist=None; self.snapshot_key=None; self.pending_snapshot=None
            try:
                if post or not same_socket:
                    if prior: prior.stop()
                    self.manager.stop()
                    if not post: self.manager.start(key,access,tokens)
                self.controller.start(self.manager,key,access,universe.mapped,master,mode,calendar,aliases,post=post,cache=self.cache,now_fn=self.now_fn)
            except Exception:
                self.controller.stop(); self.manager.stop()
                self.universe=None; self.sources={}; self.started_at=None; self.config=None
                raise
            self.universe=universe
            self.sources={"NSE":"Nifty Indices constituent CSV","BSE":source}
            self.started_at=now
            self.config=(key,access,mode,master,calendar,aliases)
            self.transition_error=None; self.retry_at=None
            self._ensure_scheduler()
            return universe
    def current(self,key,access,holdings=(),mode=None):
        with self.lock:
            if not self.auto_transition and self.config and self.config[0:2]==(key,access):
                self._transition()
            run=self.controller.current()
            if run is None or self.universe is None or not key or not access or run.api_key!=key or run.access!=access:
                return None,None,{},None
            if mode is not None and run.mode!=mode:
                return None,None,{},None
            frame=self._frame(run,holdings)
            return run,frame,dict(self.sources),self.started_at
    def shortlist(self,key,access,mode,frame,run,holdings=()):
        with self.lock:
            current=self.controller.current()
            if current is not run or current is None or current.api_key!=key or current.access!=access or current.mode!=mode:
                return build_shortlist(None,mode,datetime.now(IST))
            now=run.now()
            post=bool(getattr(run,"is_post",False))
            live=build_shortlist(frame,mode,now,post=post)
            if self.cache and not holdings and frame is not None and frame.Rank.notna().any():
                if self._due_snapshot(run,now):
                    # Latest-wins, bounded to one frame. The normal dashboard never
                    # serializes or writes an archive snapshot synchronously.
                    if self.auto_transition:self.pending_snapshot=(run,frame,live,now,None)
                    else:self._save_snapshot(run,frame,live,now)
            if post or getattr(run,"stable_research",False): return live
            identity=(id(run),mode,tuple(sorted(holdings)))
            if self.snapshot_key!=identity:
                self.last_shortlist=None; self.snapshot_key=identity
            if frame is not None and "Rank" in frame and frame.Rank.notna().any():
                # An empty current shortlist replaces a previous buy snapshot.
                self.last_shortlist=live.copy(deep=True)
            state,_,_,_=self.manager.snapshot()
            if not run.open(now) or state!="CONNECTED":
                if self.last_shortlist is not None:
                    return historical_shortlist(self.last_shortlist)
                return live.iloc[0:0]
            return live
    def stop(self):
        with self.lock:
            self.scheduler_stop.set(); self.scheduler=None; self.config=None; self.transition_error=None; self.retry_at=None
            self.controller.stop()
            self.manager.stop()
            self.universe=None; self.sources={}; self.started_at=None
            self.last_shortlist=None; self.snapshot_key=None; self.pending_snapshot=None
