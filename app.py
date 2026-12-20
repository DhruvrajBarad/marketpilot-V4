"""MarketPilot V4 — one screen, one-click, fixed NSE 500 + BSE 500 report."""
from __future__ import annotations
import io
import os
import tempfile
from datetime import datetime
from functools import lru_cache
from pathlib import Path
import pandas as pd
import requests
import streamlit as st
from dotenv import load_dotenv
from cryptography.fernet import Fernet

APP_DIR=Path(__file__).resolve().parent
load_dotenv(APP_DIR/".env")
st.set_page_config(page_title="MarketPilot V4 | Live Master Report",page_icon="📈",layout="wide",
                   initial_sidebar_state="auto")
try:
    from kite_live import LiveTickerManager,build_login_url,exchange_request_token,load_equity_instruments,make_kite
    from mp_v4_auto_analysis import AutoAnalysisController,normal_open
    from mp_v4_session import TradingCalendar
    from mp_v4_disk_cache import DiskCache
    from mp_v4_oneclick import OneClickReport,SetupError,read_bse_csv,normalized_members
    from mp_v4_auto_ui import render_master_report
    from mp_v4_market import read_aliases
    from official_sources import cached_bse_members,official_download,parse_calendar,session_state,library_session,nse_holidays
    from token_store import load_kite_session,save_kite_session,clear_kite_session
    from universe500 import read_members,NSE_URL
except ImportError:
    st.error("Mixed or incomplete release. Replace ALL files from the new MarketPilot ZIP and reboot Streamlit.")
    st.stop()

st.markdown("""
<style>
.block-container {padding:1.25rem 1.5rem 2rem; max-width:1700px;}
div[data-testid="stMetric"] {background:#f4f7fb;border:1px solid #dfe6ef;border-radius:12px;padding:12px;color:#14243b;}
[data-testid="stMetricValue"] {font-variant-numeric:tabular-nums;color:#14243b;}
.stButton>button[kind="primary"] {background:#087b63;color:white;border:0;font-weight:700;}
[data-testid="stDataFrame"] {max-width:100%;overflow-x:auto;}
@media (max-width:760px){
.block-container {padding:.65rem .65rem 1.2rem;}
[data-testid="stHorizontalBlock"] {flex-wrap:wrap!important;gap:.45rem!important;}
[data-testid="stHorizontalBlock"]>[data-testid="column"] {min-width:calc(50% - .5rem)!important;flex:1 1 calc(50% - .5rem)!important;}
[data-testid="stMetricValue"] {font-size:1.25rem;overflow-wrap:anywhere;}
.stButton>button,.stDownloadButton>button {width:100%;min-height:2.6rem;}
}
@media (max-width:390px){[data-testid="stHorizontalBlock"]>[data-testid="column"] {min-width:100%!important;}}
</style>
""",unsafe_allow_html=True)

def get_secret(name,default=""):
    try: value=st.secrets.get(name,default)
    except Exception: value=default
    return str(value or os.getenv(name,default) or "").strip()

@st.cache_resource
def get_report_service():
    return OneClickReport(LiveTickerManager(),AutoAnalysisController(),cache=DiskCache(get_secret("MP_CACHE_DIR") or str(APP_DIR/"data"/"runtime_cache")),auto_transition=True)

@st.cache_data(ttl=86400,show_spinner=False)
def fetch_nse_members():
    response=requests.get(NSE_URL,headers={"User-Agent":"Mozilla/5.0"},timeout=20)
    response.raise_for_status()
    if len(response.content)>5_000_000: raise SetupError("Unexpected NSE constituent file size.")
    return normalized_members("NSE",read_members(response.content))

@st.cache_data(ttl=3600,show_spinner=False)
def load_master(key,access):
    return load_equity_instruments(key,access)

@st.cache_data(ttl=86400,show_spinner=False)
def source_bse(url):
    return cached_bse_members(url,APP_DIR/"data"/"bse500_cache.json")

@st.cache_data(ttl=3600,show_spinner=False)
def configured_calendar(url):
    return parse_calendar(official_download(url,("nseindia.com","bseindia.com","niftyindices.com","bseindices.com")))

@st.cache_data(ttl=86400,show_spinner=False)
def holiday_dates():
    try: return nse_holidays()
    except Exception: return {}

def worker_calendar():
    url=get_secret("EXCHANGE_CALENDAR_CSV_URL")
    calendar={}
    if url:
        try: calendar=configured_calendar(url)
        except Exception: pass
    local=APP_DIR/"data"/"exchange_calendar.csv"
    if local.is_file():
        try: calendar={**calendar,**parse_calendar(local.read_bytes())}
        except Exception: pass
    return TradingCalendar(calendar,holiday_dates())

def save_uploaded_members(members):
    """Persist an explicit user-uploaded list; never manufacture constituent data."""
    path=APP_DIR/"data"/"bse500_uploaded.csv"
    path.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",newline="",dir=path.parent,delete=False) as f:
        tmp=Path(f.name)
        pd.DataFrame({"Symbol":members}).to_csv(f,index=False)
    try: tmp.replace(path)
    finally: tmp.unlink(missing_ok=True)

def bse_input(upload,bse_url):
    if upload is not None:
        return read_bse_csv(upload.getvalue()),"User-uploaded BSE 500 constituent snapshot"
    if bse_url:
        try:
            values,provenance=source_bse(bse_url)
            return normalized_members("BSE",values),"Configured BSE CSV · "+provenance
        except Exception:
            # A previously supplied BSE list is a disclosed fallback, never NSE data.
            for filename in ("bse500.csv","bse500_uploaded.csv"):
                path=APP_DIR/"data"/filename
                if path.is_file():
                    try: return read_bse_csv(path.read_bytes()),f"Local BSE snapshot ({filename}); URL unavailable"
                    except SetupError: pass
            raise SetupError("Configured BSE 500 CSV is unavailable or invalid. Supply the official BSE list in settings.")
    for filename in ("bse500.csv","bse500_uploaded.csv"):
        path=APP_DIR/"data"/filename
        if path.is_file():
            return read_bse_csv(path.read_bytes()),f"Local BSE 500 snapshot ({filename})"
    raise SetupError("One-time setup: upload the actual BSE 500 CSV or configure BSE500_CSV_URL. Nifty 500 is not substituted.")

# Optional public official data settings and a locally installed financial sentiment model.
for setting in ("MP_FINANCIAL_FILINGS_CSV_URL","MP_CORPORATE_EVENTS_CSV_URL","MP_COMPANY_IDENTITY_CSV_URL","MP_FINBERT_ONNX_DIR","MP_AUTO_EXCHANGE","HF_HUB_OFFLINE","MP_CACHE_DIR"):
    value=get_secret(setting)
    if value:os.environ[setting]=value
service=get_report_service()
api_key=get_secret("KITE_API_KEY")
api_secret=get_secret("KITE_API_SECRET")
encryption_key=get_secret("KITE_TOKEN_ENCRYPTION_KEY")
if encryption_key: os.environ["KITE_TOKEN_ENCRYPTION_KEY"]=encryption_key
try:
    Fernet(encryption_key.encode("ascii"))
    encrypted_ready=True
except (ValueError,UnicodeError): encrypted_ready=False
if st.session_state.get("mp_auth_key")!=api_key:
    st.session_state.pop("kite_access_token",None)
    st.session_state.pop("kite_user_name",None)
    st.session_state["mp_auth_key"]=api_key
if api_key and encrypted_ready and not st.session_state.get("kite_access_token"):
    try:
        stored=load_kite_session(api_key)
        if stored:
            st.session_state["kite_access_token"]=stored.get("access_token","")
            st.session_state["kite_user_name"]=stored.get("user_name","Zerodha user")
    except Exception:
        st.sidebar.warning("Stored login could not be restored; please authorise again.")
access=st.session_state.get("kite_access_token","")
request_token=st.query_params.get("request_token","")
bse_url=get_secret("BSE500_CSV_URL")
local_bse=any((APP_DIR/"data"/f).is_file() for f in ("bse500.csv","bse500_uploaded.csv"))

with st.sidebar:
    st.header("Zerodha & settings")
    if not api_key or not api_secret:
        st.warning("Set KITE_API_KEY and KITE_API_SECRET in Streamlit Secrets or .env.")
    elif not encrypted_ready:
        st.warning("Configure a valid KITE_TOKEN_ENCRYPTION_KEY before login.")
    else:
        try:
            st.link_button("Zerodha Login / Authorise",build_login_url(api_key),use_container_width=True)
        except Exception: st.error("Login link unavailable; check Zerodha configuration.")
    if request_token:
        st.info("Authorisation callback received. Generate V4 Report will finish login automatically.")
    elif access:
        st.success("Saved access token available (verification on Generate).")
    else:
        st.caption("Authorise once per trading day.")
    if access and st.button("Logout / clear token",key="mp_logout",use_container_width=True):
        current=service.controller.current()
        if current and current.api_key==api_key and current.access==access: service.stop()
        clear_kite_session()
        st.session_state.pop("kite_access_token",None)
        st.session_state.pop("kite_user_name",None)
        st.query_params.clear()
        st.rerun()
    mode=st.radio("Report analysis mode",["Swing","Intraday"],horizontal=True,key="mp_oneclick_mode")
    st.caption("Swing: daily + weekly · Intraday: 5m + 15m + hourly")
    with st.expander("BSE 500 constituent setup",expanded=not (bse_url or local_bse)):
        st.caption("One-time setup. Use the actual BSE 500 constituent CSV or configure BSE500_CSV_URL in Secrets. Snapshot date should be checked.")
        upload=st.file_uploader("BSE 500 CSV",type=["csv"],key="mp_oneclick_bse")
        if bse_url: st.caption("Configured BSE CSV URL available.")
        elif local_bse: st.caption("Saved BSE 500 constituent file available.")
    st.caption("NSE 500 + BSE 500 only. No order placement.")

st.title("MarketPilot V4.2 · Live Master Report")
st.caption("NSE 500 + BSE 500 • one-click technical, fundamental, news, sector and consistency analysis")
controls,stop_control=st.columns([3,1])
can_generate=bool(api_key and api_secret and encrypted_ready and (request_token or access))
generate=controls.button(f"Generate V4 Report — {mode} · NSE 500 + BSE 500",type="primary",use_container_width=True,
                         disabled=not can_generate,key="mp_generate")
current=service.controller.current()
if stop_control.button("Stop Report",use_container_width=True,disabled=not bool(current and current.api_key==api_key and current.access==access),key="mp_stop"):
    service.stop()
    st.session_state.pop("mp_excel_snapshot",None)
    st.rerun()
if generate:
    try:
        # Complete the daily authorised callback as part of the same Generate click.
        if request_token:
            session=exchange_request_token(api_key,api_secret,request_token)
            new_access=session["access_token"]
            name=session.get("user_name","Zerodha user")
            save_kite_session(new_access,name,api_key)
            service.stop()
            st.session_state["kite_access_token"]=new_access
            st.session_state["kite_user_name"]=name
            access=new_access
            st.query_params.clear()
        with st.spinner("Validating constituent lists, Zerodha access and starting the automatic report…"):
            active_run=service.controller.current()
            if not active_run or active_run.api_key!=api_key or active_run.access!=access or service.manager.snapshot()[0] not in {"CONNECTING","CONNECTED","CONNECTED_NO_TICKS"}:
                make_kite(api_key,access).profile()
            universe=service.generate(api_key,access,mode,load_master,fetch_nse_members,
                                      lambda:bse_input(upload,bse_url),worker_calendar,
                                      read_aliases(APP_DIR/"data"/"instrument_aliases.json"))
            if upload is not None:
                try: save_uploaded_members(read_bse_csv(upload.getvalue()))
                except OSError: st.warning("Uploaded BSE list is valid for this run but could not be saved on this server.")
            st.session_state.pop("mp_excel_snapshot",None)
            st.success(f"Automatic report started: {len(universe.mapped)} / {len(universe.inventory)} instruments mapped. Automatic Live / Post Market analysis is in progress.")
    except SetupError as exc:
        st.error(str(exc))
    except Exception as exc:
        st.error(f"Report start failed ({type(exc).__name__}). Check Zerodha login, API permissions and constituent sources, then retry. No fabricated data is used.")
elif not can_generate:
    st.info("Complete Zerodha Login and token encryption setup to enable report generation.")

# One page; no navigation, tabs, separate scanner or manual research buttons.
active=service.controller.current()
def refresh_period(run):
    if not run and service.config and service.config[:3]==(api_key,access,mode):return "30s"
    if not run or not access or run.api_key!=api_key or run.access!=access or run.mode!=mode:
        return None
    if not getattr(run,"is_post",False): return "5s"
    with run.lock:
        settled=all(t in run.tech or t in run.history_errors for t in run.tokens) and all(
            len(run.research.get(t,{}))==3 for t in run.tokens)
    return "120s" if settled else "30s"
refresh=refresh_period(active)
@st.fragment(run_every=refresh)
def live_report_fragment():
    if refresh_period(service.controller.current())!=refresh:
        st.rerun()
    render_master_report(service,api_key,st.session_state.get("kite_access_token",""),mode)
live_report_fragment()
