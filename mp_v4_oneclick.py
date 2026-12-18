"""One-click fixed-universe launch and complete constituent report; no Streamlit dependency."""
from __future__ import annotations
from dataclasses import dataclass
from threading import RLock
from datetime import datetime
from itertools import zip_longest
from zoneinfo import ZoneInfo
import pandas as pd
from universe500 import read_members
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
    try: return normalized_members("BSE",read_members(data))
    except SetupError: raise
    except Exception as exc: raise SetupError("BSE 500 CSV requires Symbol, Scrip Code or Security Code and a complete constituent list.") from exc

@dataclass
class Universe:
    mapped: pd.DataFrame
    inventory: pd.DataFrame

def build_universe(master,nse_members,bse_members):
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
    if "instrument_type" in m: m=m.loc[m.instrument_type.astype(str).str.upper().eq("EQ")]
    if "segment" in m: m=m.loc[~m.segment.astype(str).str.upper().eq("INDICES")]
    m=m.drop_duplicates(["exchange","tradingsymbol","instrument_token"]).reset_index(drop=True)
    lookup={}
    for row in m.to_dict("records"):
        exchange=row["exchange"]
        if exchange not in members: continue
        keys={row["tradingsymbol"]}
        if exchange=="BSE" and row.get("exchange_token") is not None:
            keys.add(str(row["exchange_token"]).strip().upper().removesuffix(".0"))
        for key in keys: lookup.setdefault((exchange,key),{}).setdefault(int(row["instrument_token"]),row)
    entries=[]; selected={}
    for exchange,values in members.items():
        for code in values:
            candidates=lookup.get((exchange,code),{})
            entry={"Exchange":exchange,"Constituent":code,"Symbol":code,"Token":None,
                   "Mapping Status":"MAPPING_ERROR: NOT FOUND"}
            if len(candidates)==1:
                token,row=next(iter(candidates.items()))
                entry.update(Symbol=row["tradingsymbol"],Token=token,**{"Mapping Status":"MAPPED"})
                selected.setdefault(token,[]).append((entry,row))
            elif candidates: entry["Mapping Status"]="MAPPING_ERROR: AMBIGUOUS"
            entries.append(entry)
    # Two constituent rows must never collapse into a single subscribed token.
    mapped=[]
    for token,matches in selected.items():
        if len(matches)!=1:
            for entry,_ in matches: entry.update(Token=None,**{"Mapping Status":"MAPPING_ERROR: DUPLICATE TOKEN"})
        else: mapped.append(matches[0][1])
    inventory=pd.DataFrame(entries)
    inventory["Token"]=pd.array(inventory["Token"],dtype="Int64")
    # Alternate exchanges so initial history and research work progresses on both.
    by_exchange=[[r for r in mapped if r["exchange"]==ex] for ex in ("NSE","BSE")]
    interleaved=[r for pair in zip_longest(*by_exchange) for r in pair if r is not None]
    frame=pd.DataFrame(interleaved,columns=m.columns)
    return Universe(frame,inventory)

def full_report(inventory,scored,mode=None):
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
    result["Last received LTP"]=result["LTP"]
    live=result["Feed Status"].eq("LIVE") & result.Token.notna()
    result.loc[~live,"LTP"]=pd.NA
    result.loc[~live | ~result["Analysis Status"].eq("COMPLETE"),"Rank"]=pd.NA
    incomplete=result["Rank"].isna()
    result.loc[incomplete,"Common Score /100"]=pd.NA
    if "Recommendation" not in result: result["Recommendation"]="DATA INCOMPLETE"
    result.loc[incomplete,"Recommendation"]="DATA INCOMPLETE"
    result.loc[result.Token.isna(),"History Status"]="MAPPING_ERROR"
    result=result.sort_values(["Rank","Exchange","Constituent"],na_position="last",kind="stable").reset_index(drop=True)
    # V3 is an internal gate; this edition exports just the V4 report.
    return result.drop(columns=["V3 Integrated /100","V3 Coverage %","V3 Signal"],errors="ignore")

class OneClickReport:
    """Lifecycle coordinator. Same live session/selection is idempotent; no redundant sockets."""
    def __init__(self,manager,controller):
        self.manager=manager; self.controller=controller
        self.lock=RLock()
        self.universe=None; self.sources={}; self.started_at=None
        self.last_shortlist=None; self.snapshot_key=None
    def generate(self,key,access,mode,load_master,load_nse,load_bse,calendar_factory,aliases=None):
        if not key or not access: raise SetupError("Complete Zerodha Login before generating the report.")
        if mode not in {"Swing","Intraday"}: raise SetupError("Choose Swing or Intraday.")
        with self.lock:
            # Validate both constituent universes, no silent substitute.
            nse=normalized_members("NSE",load_nse())
            bse,source=load_bse()
            bse=normalized_members("BSE",bse)
            master=load_master(key,access)
            universe=build_universe(master,nse,bse)
            tokens=universe.mapped.instrument_token.astype(int).tolist()
            if not tokens: raise SetupError("None of the constituent instruments matched the Zerodha master.")
            if len(tokens)>1001: raise SetupError("Unexpected universe size; check constituent mapping.")
            prior=self.controller.current()
            state,_,_,active_tokens=self.manager.snapshot()
            same_session=bool(prior and prior.api_key==key and prior.access==access)
            same_socket=same_session and state in ACTIVE_SOCKET_STATES and set(active_tokens)==set(tokens)
            same_symbols=bool(same_socket and all(prior.items.get(int(r.instrument_token),{}).get("Symbol")==r.tradingsymbol and prior.items.get(int(r.instrument_token),{}).get("Exchange")==r.exchange for r in universe.mapped.itertuples()))
            if same_symbols and prior.mode==mode and not prior.stop_event.is_set():
                if self.universe is None or not self.universe.inventory.equals(universe.inventory):
                    self.last_shortlist=None; self.snapshot_key=None
                self.universe=universe
                self.sources={"NSE":"Nifty Indices constituent CSV","BSE":source}
                return universe
            self.last_shortlist=None; self.snapshot_key=None
            calendar=calendar_factory()
            try:
                if not same_socket:
                    if prior: prior.stop()
                    self.manager.stop()
                    self.manager.start(key,access,tokens)
                self.controller.start(self.manager,key,access,universe.mapped,master,mode,calendar,aliases)
            except Exception:
                self.controller.stop(); self.manager.stop()
                self.universe=None; self.sources={}; self.started_at=None
                raise
            self.universe=universe
            self.sources={"NSE":"Nifty Indices constituent CSV","BSE":source}
            self.started_at=datetime.now(IST)
            return universe
    def current(self,key,access,holdings=(),mode=None):
        with self.lock:
            run=self.controller.current()
            if run is None or self.universe is None or not key or not access or run.api_key!=key or run.access!=access:
                return None,None,{},None
            if mode is not None and run.mode!=mode:
                return None,None,{},None
            frame=full_report(self.universe.inventory,run.report(holdings),run.mode)
            return run,frame,dict(self.sources),self.started_at
    def shortlist(self,key,access,mode,frame,run,holdings=()):
        with self.lock:
            current=self.controller.current()
            if current is not run or current is None or current.api_key!=key or current.access!=access or current.mode!=mode:
                return build_shortlist(None,mode,datetime.now(IST))
            now=run.now()
            live=build_shortlist(frame,mode,now)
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
            self.controller.stop()
            self.manager.stop()
            self.universe=None; self.sources={}; self.started_at=None
            self.last_shortlist=None; self.snapshot_key=None
