"""One V4 report. All calculations run in the independent automatic analysis service."""
from __future__ import annotations
import pandas as pd
import streamlit as st
from mp_v4_trade_report import make_excel, SHORTLIST_COLUMNS, historical_shortlist

PRIMARY=["Rank","Exchange","Symbol","LTP","Recommendation","Rank Score /100","Common Score /100","Rank Status",
         "Entry Status","Risk Alert","Research Review","Technical /10","Fundamental /10","News /10","Sector /10",
         "Data Coverage %","Missing Parameters","Data Confidence /100","Feed Status","Trade Age (s)","Data Source","Last Candle Time","Analysis Status"]
SHORT_VIEW=["Exchange","Symbol","LTP","Recommendation","Buy Price","Target Price 1","Target Price 2",
            "Stop Loss 1","Stop Loss 2","Entry Status","Risk Alert","LTP Type","V4 Score /100","Trade Confirmation"]
DIAGNOSTICS=["Sector Coverage %","Classification Source","Profit Margin Basis","Free Cash Flow Basis","Recovered financial metrics","Points breakdown","Fundamental missing metrics","Fundamental invalid metrics","Statement Basis","Earnings Quality","Annual EPS Growth Variability %","Medium Term Evidence","Momentum 6-1M %","Momentum 12-1M %","Relative Momentum 6-1M %","Relative Momentum 12-1M %","Annualized Volatility 60D %","Max Drawdown 126D %","News Alert","News Alert Evidence","News Alert Source","News Published IST","News Detected IST","News Review Until","News Alert State","Previous Recommendation","Calibration Profile","Calibration Weightage","Calibration Status","Research Status","Calculation Detail","Research Engine","Research scored at","Research Price","5m Entry Trend","Long Trend","EMA200","52W High","52W Low","52W High Distance %","Trailing Reference","Opening Gap %","Sector Relative Session %","Sector Peer Coverage","Current Event Risk","Institutional Holding %","Exchange","Constituent","Symbol","Token","Mapping Status","LTP","Last received LTP",
             "Last Tick Time","Receive Time","Last Trade Time","Last Candle Time","Tick Age (s)",
             "Receive Age (s)","Trade Age (s)","Analysis trade age (s)","Candle start age (s)","Analyzed At IST",
             "Feed Status","History Status","Analysis Status","Research attempted components",
             "Data Source","Trading Date","Session End IST","Calendar Source","Fundamental Status","News Status","Sector Status","Fundamental source",
             "Fundamental retrieved","Reporting period","Provider update time","News latest publication","News Coverage Method","News method","FinBERT Headlines","Eligible News Headlines","News sources","Sector method","Filing Published","Filing URL","Filing Evidence","Financial Model","Piotroski F-Score",
             "ROE","ROCE","Revenue YoY","Profit YoY","Revenue QoQ","Profit QoQ","Promoter Holding %","Pledged %","GNPA %","NNPA %","NIM %","Capital Adequacy %",
             "Zerodha P/E","Zerodha P/B","Sector median Zerodha P/E","Sector median Zerodha P/B","Relative Zerodha P/E","Relative Zerodha P/B",
             "RVOL","RVOL Basis","Candle Finality","5m Trend","15m Trend","Hourly Trend","Daily Trend","Weekly Trend","Timeframe Confirmation",
             "Market Regime","Market Breadth %","Breadth Coverage %","Average Traded Value","Bid Ask Spread (bps)","Depth Imbalance","Momentum 1M %","Momentum 3M %","Momentum 6M %","Momentum 12M %","Risk Adjusted Momentum","Relative Momentum 6M %","Relative Momentum 12M %","Corporate Action Status","Event Evidence",
             "Historical Sample Size","Historical T1 Hit %","Historical T2 Hit %","Historical SL1 Hit %","Historical SL2 Hit %","Historical Profit Factor","Historical Drawdown %","Historical Avg Holding Bars","Validation Status",
             "Replay Sample Size","Replay Signals","Replay No Entry","Replay Excluded","Replay T1 Hit %","Replay T2 Hit %","Replay SL1 Hit %","Replay SL2 Hit %","Replay T1 95% CI Low","Replay T1 95% CI High","Replay T2 95% CI Low","Replay T2 95% CI High","Replay Window Start","Replay Window End","Replay Model","Replay Status"]

def saved_report(service,api_key,access,mode):
    if not service.cache or not api_key or not access:return
    saved=service.cache.read_report(api_key,mode)
    if not saved:return
    frame,shortlist,saved_at=saved
    frame["Report Type"]="SAVED SNAPSHOT"
    frame["Feed Status"]="SAVED SNAPSHOT"
    frame["Entry Status"]="HISTORICAL ONLY"
    shortlist=historical_shortlist(shortlist)
    with st.expander(f"Last saved {mode} report — historical only ({saved_at})",expanded=True):
        st.warning("Saved snapshot, not a newly calculated report or live signal. Click Generate V4 Report for the current session.")
        st.dataframe(frame.reindex(columns=PRIMARY),hide_index=True,use_container_width=True,height=350)
        st.dataframe(shortlist.reindex(columns=SHORT_VIEW),hide_index=True,use_container_width=True,height=230)
        if st.button("Prepare saved Excel",key="mp_saved_prepare"):
            st.session_state["mp_saved_export"]=(api_key,mode,saved_at,make_excel(frame,shortlist))
        cached=st.session_state.get("mp_saved_export")
        if cached and cached[:3]==(api_key,mode,saved_at):
            st.download_button("Download saved report (Excel)",cached[3],
                f"MarketPilot_{mode}_SAVED_SNAPSHOT.xlsx",key="mp_saved_xlsx",use_container_width=True)

def render_master_report(service,api_key,access,mode):
    current=service.controller.current()
    if service.transition_error and service.config and service.config[:2]==(api_key,access):st.warning(service.transition_error)
    if not current or not access or current.api_key!=api_key or current.access!=access:
        st.info("Click Generate V4 Report after daily Zerodha authorisation and BSE list setup. The report fills automatically from live trades or the last completed session.")
        saved_report(service,api_key,access,mode)
        return
    if current.mode!=mode:
        st.info(f"{mode} selected. Click Generate V4 Report to switch from {current.mode}. Previous mode's results are hidden.")
        return
    if getattr(current,"simple_research",False):
        from mp_v50_ui import render
        return render(service,api_key,access,mode)
    timeframe="Completed daily + weekly candles" if mode=="Swing" else "Completed 15m + hourly / daily trend; 5m entry confirmation"
    st.caption(f"V4.9.2 · {mode} report · {timeframe}")
    a,b,c=st.columns([1,2,1])
    exchange=a.selectbox("Exchange",["Both","NSE","BSE"],key="mp_report_exchange")
    search=b.text_input("Search symbol or constituent code",key="mp_report_search").strip().upper()
    ranked_only=c.checkbox("Ranked only",value=False,key="mp_report_ranked")
    with st.expander("Optional portfolio holdings"):
        raw=st.text_input("Existing holdings (NSE:RELIANCE, BSE:500325, …)",key="mp_report_holdings")
        holdings={s.strip().upper() for s in raw.replace("\n",",").split(",") if ":" in s}
    run,frame,sources,started_at=service.current(api_key,access,holdings,mode=mode)
    if run is None or frame is None or frame.empty:
        st.info("Report stopped or awaiting constituent data.")
        return
    post=bool(getattr(run,"is_post",False))
    if post:
        session=run.session
        market=run.open.label(run.now()) if hasattr(run.open,"label") else "MARKET CLOSED"
        st.info(f"{market} · POST MARKET · {session.day if session else 'session unavailable'} · completed Zerodha candles only · no WebSocket")
        if session: st.caption(f"Session end: {session.end.isoformat()} · {session.source}. Technical data date is separate from latest fundamental/news retrieval time. The post-market history worker allows a 2-minute provider-finalization window after session close.")
        else: st.warning("Completed trading session could not be determined.")
    else:
        st.caption(f"LIVE quotes · refresh {30 if mode=='Swing' else 5}s · valid trade, exchange and receive timestamps ≤60s. Research scores use completed candles only.")
        if mode=="Intraday" and hasattr(run.open,"session"):
            from datetime import timedelta
            session=run.open.session(run.now().date())
            if session and run.now()<session.start+timedelta(minutes=16):
                st.info("Live prices are updating. First complete 15-minute research candle is eligible at "+(session.start+timedelta(minutes=16)).strftime("%H:%M IST")+". No previous-day candle is substituted.")
    shortlist=service.shortlist(api_key,access,mode,frame,run,holdings)
    status,_,_,_=service.manager.snapshot()
    mapped=frame["Mapping Status"].eq("MAPPED")
    fresh=frame["Feed Status"].eq("LIVE")
    ranked=frame.Rank.notna()
    technical=frame["Technical /10"].notna()
    history=frame["History Status"].eq("READY")
    research=frame["Research attempted components"].eq(3)
    expected=len(frame); mapped_count=int(mapped.sum())
    a,b,c,d=st.columns(4)
    a.metric("Index constituents",f"{expected:,}")
    b.metric("Mapped",f"{mapped_count:,}")
    c.metric("Completed session prices" if post else "Fresh trades",f"{int(frame['Feed Status'].eq('HISTORICAL').sum() if post else fresh.sum()):,}")
    d.metric("Ranked (incl. partial)",f"{int(ranked.sum()):,}")
    counts={ex:int(frame.Exchange.eq(ex).sum()) for ex in ("NSE","BSE")}
    st.caption(f"WebSocket: {'OFF (market closed)' if post else status} · NSE {counts['NSE']} + BSE {counts['BSE']} · Technical ready: {int(technical.sum())} · Research attempted: {int(research.sum())}/{mapped_count}")
    st.progress(float(research.sum())/max(1,mapped_count),text="Initial research attempted (including local evidence; not full coverage)")
    if "News Coverage Method" in frame:
        waiting=int(frame["News Coverage Method"].eq("JOURNAL + BULK / TARGETED PENDING").sum())
        failed=int(frame["News Coverage Method"].eq("TARGETED SOURCE UNAVAILABLE / LOCAL EVIDENCE").sum())
        ready_counts=" · ".join(f"{part} ready: {int(frame.get(part+' Status',pd.Series(dtype=str)).eq('READY').sum()):,}" for part in ("Fundamental","Sector","News"))
        st.caption(f"{ready_counts} · Targeted news queued: {waiting:,} · Targeted source unavailable: {failed:,}. Local evidence alone is partial research.")
    if mapped_count!=expected:
        st.warning(f"{expected-mapped_count} constituents have mapping errors. They are included in this report without a live score or rank.")
    if post and not ranked.any():
        st.info("Loading completed-session history and research. Missing session candles remain unranked; no earlier closing price is substituted.")
    elif not post and not fresh.any():
        st.warning("Waiting for fresh Zerodha trades. Research setups may remain ranked; live prices and live entry confirmation are unavailable.")
    elif not ranked.any():
        st.info("Report is filling automatically: historical warm-up, live technical scoring and external research are in progress.")
    # Default report/export includes every constituent. Filters affect the view only.
    shown=frame
    if exchange!="Both": shown=shown.loc[shown.Exchange.eq(exchange)]
    if search:
        shown=shown.loc[shown.Symbol.astype(str).str.contains(search,regex=False)|shown.Constituent.astype(str).str.contains(search,regex=False)]
    if ranked_only: shown=shown.loc[shown.Rank.notna()]
    st.caption("Zerodha prices/candles only · external fundamental/news research included in V4 score · fresh trades required for live entry.")
    detailed=st.checkbox("Show full report columns",value=False,key="mp_v46_full_columns")
    master_cols=list(dict.fromkeys(PRIMARY+DIAGNOSTICS+["Setup Status","Trade Confirmation","Entry","Target 1","Target 2","Stop Loss 1","Stop Loss 2","Risk Reward"])) if detailed else PRIMARY
    st.caption("Rank Score = actual earned weighted points; V4 Score = score normalized over available evidence. Partial ranks are research-only and never enter the buy shortlist.")
    st.subheader(f"V4 Master Report — {mode} · {'POST MARKET' if post else 'LIVE'}")
    st.dataframe(shown.reindex(columns=master_cols),use_container_width=True,hide_index=True,height=540,
        column_config={"LTP":st.column_config.NumberColumn("Last session close" if post else "Live LTP",format="₹ %.2f"),
                       "Common Score /100":st.column_config.NumberColumn("V4 Score /100",format="%.1f"),
                       "Trade Confirmation":st.column_config.TextColumn("Research confirmation"),"Trade Age (s)":st.column_config.NumberColumn("Trade age (s)",format="%.0f")})
    st.subheader(f"STRONG BUY / BUY WATCH — {mode}")
    historical=not shortlist.empty and shortlist["LTP Type"].eq("LAST VALIDATED").all()
    if post and not shortlist.empty:
        st.warning("POST MARKET WATCHLIST — last completed session, not live. All levels require revalidation against the next session.")
    elif historical:
        st.warning("LAST VALIDATED SNAPSHOT — not a current signal. Prices, model classifications and levels are from the last ranked report in this session. Do not interpret them as live.")
    elif shortlist.empty:
        st.info("No eligible STRONG BUY / BUY WATCH rows in the currently ranked report. Unranked and incomplete setups are excluded; stale quotes never qualify as live entries.")
    else:
        strong=int(shortlist.Recommendation.eq("STRONG BUY").sum())
        st.caption(f"{strong} STRONG BUY · {len(shortlist)-strong} BUY WATCH · both exchanges, research candidates · check Entry Status before interpreting live eligibility")
    st.dataframe(shortlist.reindex(columns=SHORTLIST_COLUMNS if detailed else SHORT_VIEW),hide_index=True,use_container_width=True,height=340,
        column_config={**{name:st.column_config.NumberColumn(name,format="₹ %.2f")
                         for name in ("LTP","Buy Price","Target Price 1","Target Price 2","Stop Loss 1","Stop Loss 2","Risk / Share (SL2)")},
                       "LTP":st.column_config.NumberColumn("Live / Last LTP",format="₹ %.2f"),
                       "V4 Score /100":st.column_config.NumberColumn("V4 Score /100",format="%.1f"),
                       "Trade Confirmation":st.column_config.TextColumn("Research confirmation"),"R:R T1":st.column_config.NumberColumn("Reward/Risk T1",format="%.2f"),
                       "R:R T2":st.column_config.NumberColumn("Reward/Risk T2",format="%.2f")})
    with st.expander("How to interpret the shortlist"):
        state=getattr(run,"calibration_state",{}) or {};monitor=state.get("monitor") or {}
        if state:
            st.caption(f"Forward monitoring ({mode}, last post-market review) · {state.get('status','COLLECTING OBSERVATIONS')} · profile: {getattr(run,'calibration_profile',{}).get('id','BASELINE')} · candidates recorded: {monitor.get('captured',0)} · confirmed setups resolved: {monitor.get('confirmed_resolved',0)} / {monitor.get('actual_confirmed',0)} · confirmed pending: {monitor.get('confirmed_pending',0)} · no entry: {monitor.get('confirmed_no_entry',0)} · excluded: {monitor.get('confirmed_excluded',0)}")
            audit=state.get("history_audit") or {}
            if audit:st.caption(f"History quality audit · legacy rows {audit.get('legacy',0)} · compatible copied {audit.get('migrated',0)} · invalid current rows excluded {audit.get('invalid_current',0)} · research observations {audit.get('shadow',0)} · research results resolved {audit.get('shadow_resolved',0)} · invalid research records excluded {audit.get('shadow_invalid',0)}. Research-only cohorts never train live target/stop calibration.")
            weights=getattr(run,"calibration_profile",{}).get("weights",{})
            if weights:st.caption("Active weightage: "+" · ".join(f"{k} {v}%" for k,v in weights.items()))
            if getattr(run,"calibration_capture_error",None) or getattr(run,"calibration_review_error",None):
                st.caption("Monitoring retry pending; verify durable research storage. Main report remains independent.")
            if monitor.get("t1_hit_pct") is not None:
                st.caption(f"Observed confirmed setups, simulated next-open entry (gross): T1 {monitor['t1_hit_pct']}% · T2 {monitor['t2_hit_pct']}% · SL1 {monitor['sl1_hit_pct']}% · SL2 {monitor['sl2_hit_pct']}% · positive return {monitor['positive_return_pct']}%. Not executed trades.")
        tight,wide=("1","1.5") if mode=="Intraday" else ("1.5","2")
        st.write(f"Buy Price is the analyzed candle close (indicative reference, not an order). SL1 uses {tight} × ATR below entry; SL2 uses {wide} × ATR or the lower support-buffer level. SL1 and SL2 are alternative invalidation levels, not two simultaneous stops. Targets begin at 2R and 3R relative to SL2. T1 may be capped below measured resistance; T2 then requires a breakout. Entry range and risk are checked. These are scenarios, not forecasts.")
        st.write("BUY WATCH is not a confirmed entry. PRICE MOVED, STOP REGION and TARGET REGION flag setups for reassessment. Missing/invalid levels are blank. Recheck liquidity, market conditions and actual exchange tick-size before using any level. A stop is not a guaranteed execution price.")
        st.write("Intraday signals are intraday research; Swing signals use a longer daily timeframe. Report scores and targets are not a guarantee of returns. No automated trades.")
        st.markdown("[SEBI Investor: factors to consider before investing](https://investor.sebi.gov.in/investment-thingsbeforeinv.html)")
    export_key=(id(run),api_key,mode,post,tuple(sorted(holdings)))
    with st.expander("Download report"):
        options=st.radio("Download format",["CSV","Excel"],horizontal=True,key="mp_v46_export_format")
        if st.button("Prepare download",key="mp_v46_prepare_export"):
            try:
                stamp=run.now().strftime("%Y%m%d_%H%M%S")
                suffix="POST_MARKET" if post else "LAST_VALIDATED" if historical else "LIVE"
                payload=(make_excel(frame,shortlist),) if options=="Excel" else (
                    frame.to_csv(index=False).encode("utf-8-sig"),shortlist.to_csv(index=False).encode("utf-8-sig"))
                st.session_state["mp_v46_export"]=(export_key,options,stamp,suffix,payload)
            except Exception:st.error("Report export unavailable. Try again.")
        cached=st.session_state.get("mp_v46_export")
        if cached and cached[:2]==(export_key,options):
            _,fmt,stamp,suffix,payload=cached
            st.caption("Prepared snapshot: "+stamp+" IST. Prepare again to update.")
            name=f"MarketPilot_V4_{mode}_{suffix}_{stamp}"
            if fmt=="Excel":
                st.download_button("Download V4 report and shortlist (Excel)",payload[0],name+".xlsx",
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",key="mp_v46_excel")
            else:
                st.download_button("Download full V4 report (CSV)",payload[0],name+".csv","text/csv",key="mp_v46_full_csv")
                st.download_button("Download buy shortlist (CSV)",payload[1],name+"_Buy_Shortlist.csv","text/csv",key="mp_v46_buy_csv")
    st.caption("Research only. No order placement or guaranteed returns. Missing evidence and stale trades cannot confirm an entry.")

def render_maintenance(run,api_key,mode):
    if run is None or run.cache is None or run.mode!=mode or run.api_key!=api_key:return
    with st.expander("Optional long-term calibration (after close)"):
        st.caption("Swing: 3 years daily · Intraday: 1 year 15-minute. Current mapped constituents only. Real candles, not today's news/fundamentals backfilled into the past. Separate shadow experiment; no live Common Score changes.")
        if run.cache:
            try:
                from mp_v45_historical import job_status,start_job
                # Query persistent job only while this expander's explicit switch is on.
                if st.checkbox("Show / run historical calibration",key="mp_hist_enabled"):
                    state=job_status(run.cache,api_key,mode)
                    if state:
                        st.caption(state.get("status","READY"))
                        st.progress(min(1.,state.get("processed",0)/max(1,len(state["sample"]))),text=f"{state.get('processed',0)} / {len(state['sample'])} sampled listings checkpointed")
                        if state.get("result"):st.caption(state["result"].get("status","Saved shadow result"))
                    n=st.selectbox("Sample size (unique known companies; balanced by exchange)",[30,60,120,250,1000],index=1,key="mp_hist_n",disabled=bool(state))
                    busy=bool(getattr(run,"historical_thread",None) and run.historical_thread.is_alive())
                    if st.button("Check calibration progress",key="mp_hist_progress"):st.rerun()
                    if busy:st.caption("Historical job running in background; report remains usable. Progress persists at each completed listing.")
                    elif state and not state.get("result"):st.caption("Resume retries only missing listings. Old completed observations are reused.")
                    warmed=run.core_warmup_complete()
                    if not warmed:st.caption("Wait for initial report data warm-up to conserve Zerodha request capacity.")
                    if st.button("Start / resume historical calibration",key="mp_hist_start",disabled=busy or not warmed or not getattr(run,"is_post",False) or bool(state and state.get("result"))):
                        start_job(run,n);st.rerun()
                    if not getattr(run,"is_post",False):st.info("Available after the cash market closes.")
                    st.caption("Current constituent survivorship and unknown past corporate actions may bias results. Historical depth, spreads and full point-in-time research are not present. Holdout and minimum samples must pass; no guaranteed gain.")
            except Exception:st.warning("Historical calibration unavailable; verify durable storage and Zerodha authorisation.")

