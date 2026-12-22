"""One V4 report. All calculations run in the independent automatic analysis service."""
from __future__ import annotations
import pandas as pd
import streamlit as st
from mp_v4_trade_report import make_excel, SHORTLIST_COLUMNS, historical_shortlist

PRIMARY=["Rank","Exchange","Symbol","Mode","Report Type","Trading Date","LTP","Technical /10","Fundamental /10","News /10","Sector /10",
         "Common Score /100","Data Coverage %","Data Confidence /100","Recommendation","Setup Status","Entry Status","Risk Alert","News Alert","News Published IST","News Alert State","Research Price","Research scored at","Trade Confirmation","Liquidity Status","Event Risk","Analysis Status",
         "Trade Age (s)","Data Source","Entry","Target 1","Target 2","Stop Loss 1","Stop Loss 2","Risk Reward"]
DIAGNOSTICS=["News Alert","News Alert Evidence","News Alert Source","News Published IST","News Detected IST","News Review Until","News Alert State","Previous Recommendation","Calibration Profile","Research Status","Calculation Detail","Research Engine","Research scored at","Research Price","5m Entry Trend","Long Trend","EMA200","52W High","52W Low","52W High Distance %","Trailing Reference","Opening Gap %","Sector Relative Session %","Sector Peer Coverage","Current Event Risk","Institutional Holding %","Exchange","Constituent","Symbol","Token","Mapping Status","LTP","Last received LTP",
             "Last Tick Time","Receive Time","Last Trade Time","Last Candle Time","Tick Age (s)",
             "Receive Age (s)","Trade Age (s)","Analysis trade age (s)","Candle start age (s)","Analyzed At IST",
             "Feed Status","History Status","Analysis Status","Research attempted components",
             "Data Source","Trading Date","Session End IST","Calendar Source","Fundamental Status","News Status","Sector Status","Fundamental source",
             "Fundamental retrieved","Reporting period","Provider update time","News latest publication","News method","FinBERT Headlines","Eligible News Headlines","News sources","Sector method","Filing Published","Filing URL","Filing Evidence","Financial Model","Piotroski F-Score",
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
        st.dataframe(shortlist.reindex(columns=SHORTLIST_COLUMNS),hide_index=True,use_container_width=True,height=230)
        st.download_button("Download saved report (Excel)",make_excel(frame,shortlist),
            f"MarketPilot_{mode}_SAVED_SNAPSHOT.xlsx",key="mp_saved_xlsx",use_container_width=True)

def render_master_report(service,api_key,access,mode):
    current=service.controller.current()
    if service.transition_error and service.config and service.config[:2]==(api_key,access):st.warning(service.transition_error)
    if not current or not access or current.api_key!=api_key or current.access!=access:
        st.info("Click Generate V4 Report after daily Zerodha authorisation and BSE list setup. The report fills automatically from live trades or the last completed session.")
        saved_report(service,api_key,access,mode)
        if service.cache and api_key and access:
            with st.expander("Saved news history — historical only"):
                if st.checkbox("Show last saved headlines",key="mp_saved_news"):
                    try:
                        from mp_v44_news_journal import NewsJournal
                        from datetime import datetime
                        from zoneinfo import ZoneInfo
                        journal=NewsJournal(service.cache,api_key,datetime.now(ZoneInfo("Asia/Kolkata")))
                        st.dataframe(journal.read(limit=500),hide_index=True,use_container_width=True,height=330)
                        st.caption("Saved evidence only. Generate or resume a report to catch up new information.")
                    except Exception:st.info("No saved news history available.")
        return
    if current.mode!=mode:
        st.info(f"{mode} selected. Click Generate V4 Report to switch from {current.mode}. Previous mode's results are hidden.")
        return
    timeframe="Completed daily + weekly candles" if mode=="Swing" else "Completed 15m + hourly / daily trend; 5m entry confirmation"
    st.caption(f"V4.5 · {mode} report · {timeframe}")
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
    if hasattr(run,"alert_table"):
        alerts=run.alert_table()
        if not alerts.empty:
            st.warning(f"{len(alerts)} price-sensitive news review(s). Both-mode entry confirmation blocked during review; scores update only when evidence is ready.")
            st.dataframe(alerts,hide_index=True,use_container_width=True,height=min(360,90+len(alerts)*36))
        cal=getattr(run,"calibration_state",{}) or {}
        profile=getattr(run,"calibration_profile",{}) or {}
        st.caption(f"Calibration ({mode}): {cal.get('status','COLLECTING')} · {cal.get('samples',0):,} resolved samples / {cal.get('days',0)} dates · active {profile.get('id','BASELINE')}. Requires ≥120 trading dates spanning ≥180 calendar days; no data = baseline.")
        with st.expander("News history, missed news & calibration evidence"):
            st.caption("Official announcements are polled, not pushed. Google News + ET + Business Standard + Moneycontrol-indexed headlines are finite feeds. Source availability and archive coverage are best effort. Publication and detection times are different.")
            if st.checkbox("Show available news history",key="mp_news_history"):
                try:
                    journal=run.news_journal
                    news=journal.read(limit=500)
                    if not news.empty:st.dataframe(news,hide_index=True,use_container_width=True,height=350)
                    else:st.info("No saved headlines yet.")
                    if st.button("Prepare complete saved news CSV",key="mp_news_export_prepare"):
                        full=journal.read(limit=None)
                        st.session_state["mp_news_export"]=(run.api_key,full.to_csv(index=False).encode("utf-8-sig"))
                    export=st.session_state.get("mp_news_export")
                    if export and export[0]==run.api_key:st.download_button("Download saved news CSV",export[1],"MarketPilot_News_History.csv","text/csv",key="mp_news_export_button")
                    st.caption("Latest 500 displayed; CSV includes all locally retained headlines, not guaranteed all published news.")
                    st.write({k:{v:x.get(v) for v in ("status","archive_status","day","page","checked") if x.get(v) is not None} for k,x in journal.state.items()})
                except Exception:st.warning("News archive unavailable.")
            st.write({k:v for k,v in cal.items() if k!="candidate"})
            if cal.get("candidate"):st.write({"validated shadow candidate":cal["candidate"]})
            st.caption("Calibrates a fixed horizon research screen (gross return); not orders, brokerage/tax, or a full target/stop trading-strategy backtest. Candidate is shadow-only unless opt-in configured; profile is frozen for current run.")
    with st.expander("Long-term Zerodha technical calibration (optional, after market close)"):
        st.caption("Swing: 3 years daily · Intraday: 1 year 15-minute. Current mapped constituents only. Real candles, not today's news/fundamentals backfilled into the past. Separate shadow experiment; no live Common Score changes.")
        if run.cache:
            try:
                from mp_v45_historical import job_status,start_job
                # Query persistent job only while this expander's explicit switch is on.
                if st.checkbox("Show / run historical calibration",key="mp_hist_enabled"):
                    state=job_status(run.cache,api_key,mode)
                    from mp_v4_disk_cache import scope
                    import json
                    imported=run.cache.get("pit_shadow_v45_latest",scope(api_key)+":"+mode)
                    if imported:st.write("Imported full-factor historical study (unverified, shadow only)",json.loads(imported[0]))
                    if state:
                        st.write({k:v for k,v in state.items() if k not in {"sample","result"}})
                        st.progress(min(1.,state.get("processed",0)/max(1,len(state["sample"]))),text=f"{state.get('processed',0)} / {len(state['sample'])} sampled listings checkpointed")
                        if state.get("result"):st.json(state["result"])
                    n=st.selectbox("Sample size (unique known companies; balanced by exchange)",[30,60,120,250,1000],index=1,key="mp_hist_n",disabled=bool(state))
                    busy=bool(getattr(run,"historical_thread",None) and run.historical_thread.is_alive())
                    if busy:st.caption("Historical job running in background; report remains usable. Progress persists at each completed listing.")
                    elif state and not state.get("result"):st.caption("Resume retries only missing listings. Old completed observations are reused.")
                    with run.lock:
                        warmed=all(t in run.tech or t in run.history_errors for t in run.tokens)
                    if not warmed:st.caption("Wait for initial report data warm-up to conserve Zerodha request capacity.")
                    if st.button("Start / resume historical calibration",key="mp_hist_start",disabled=busy or not warmed or not getattr(run,"is_post",False) or bool(state and state.get("result"))):
                        start_job(run,n);st.rerun()
                    if not getattr(run,"is_post",False):st.info("Available after the cash market closes.")
                    st.caption("Current constituent survivorship and unknown past corporate actions may bias results. Historical depth, spreads and full point-in-time research are not present. Holdout and minimum samples must pass; no guaranteed gain.")
            except Exception:st.warning("Historical calibration unavailable; verify durable storage and Zerodha authorisation.")
    post=bool(getattr(run,"is_post",False))
    if post:
        session=run.session
        market=run.open.label(run.now()) if hasattr(run.open,"label") else "MARKET CLOSED"
        st.info(f"{market} · POST MARKET · {session.day if session else 'session unavailable'} · completed Zerodha candles only · no WebSocket")
        if session: st.caption(f"Session end: {session.end.isoformat()} · {session.source}. Technical data date is separate from latest fundamental/news retrieval time. The post-market history worker allows a 2-minute provider-finalization window after session close.")
        else: st.warning("Completed trading session could not be determined.")
    else: st.caption(f"LIVE quotes · refresh {30 if mode=='Swing' else 5}s · valid trade, exchange and receive timestamps ≤60s. Research scores use completed candles only.")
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
    d.metric("Fully ranked",f"{int(ranked.sum()):,}")
    counts={ex:int(frame.Exchange.eq(ex).sum()) for ex in ("NSE","BSE")}
    st.caption(f"WebSocket: {'OFF (market closed)' if post else status} · NSE {counts['NSE']} + BSE {counts['BSE']} · History ready: {int(history.sum())} · Technical ready: {int(technical.sum())} · All 3 research components attempted: {int(research.sum())}/{mapped_count}")
    st.progress(float(research.sum())/max(1,mapped_count),text="Research coverage (attempted, not guaranteed available)")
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
    st.caption("Live price/candles: Zerodha only. Fundamental and news are external cached research; sector uses Zerodha history. Ranked research uses verified completed candles and required component coverage. Fresh live trades are required only for live entry confirmation; rankings and reference levels are not recalculated from LTP.")
    st.subheader(f"V4 Master Report — {mode} · {'POST MARKET' if post else 'LIVE'}")
    st.dataframe(shown.reindex(columns=PRIMARY),use_container_width=True,hide_index=True,height=540,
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
    st.dataframe(shortlist.reindex(columns=SHORTLIST_COLUMNS),hide_index=True,use_container_width=True,height=340,
        column_config={**{name:st.column_config.NumberColumn(name,format="₹ %.2f")
                         for name in ("LTP","Buy Price","Target Price 1","Target Price 2","Stop Loss 1","Stop Loss 2","Risk / Share (SL2)")},
                       "LTP":st.column_config.NumberColumn("Live / Last LTP",format="₹ %.2f"),
                       "V4 Score /100":st.column_config.NumberColumn("V4 Score /100",format="%.1f"),
                       "Trade Confirmation":st.column_config.TextColumn("Research confirmation"),"R:R T1":st.column_config.NumberColumn("Reward/Risk T1",format="%.2f"),
                       "R:R T2":st.column_config.NumberColumn("Reward/Risk T2",format="%.2f")})
    with st.expander("Signal validation and research evidence"):
        st.caption("Forward archive uses first actually observed ranked signal per symbol, mode, session and report phase. Minimum 20 resolved observations per symbol before hit rates are shown. Gross hypothetical outcomes; no brokerage or taxes. No future data is used to create the original signal.")
        st.caption("Replay columns: technical-only retrospective results from completed Zerodha candles, shown as soon as actual historical entries resolve. Samples below 20 are exploratory; confidence intervals, no-entry and excluded counts are in the full report. These are not historical V4 signal outcomes. Swing 5/10/20-session rates require at least 20 resolved replay entries per horizon.")
        aggregate=getattr(run,"stats_cache",({},{}))[1]
        if aggregate:
            st.write({"Resolved observations":aggregate.get("Historical Sample Size",0),"T1 hit rate %":aggregate.get("Historical T1 Hit %"),"T2 hit rate %":aggregate.get("Historical T2 Hit %"),"SL2 hit rate %":aggregate.get("Historical SL2 Hit %")})
        from mp_v42_finbert import model_status
        st.caption("News model: "+model_status())
        st.caption("Automatic public NSE/BSE sources use cached evidence and may be blocked or incomplete. Missing financial facts remain unavailable. FinBERT ONNX is the default; failed model inference is not replaced by rules. Data confidence is not profit probability.")
    with st.expander("How to interpret the shortlist"):
        tight,wide=("1","1.5") if mode=="Intraday" else ("1.5","2")
        st.write(f"Buy Price is the analyzed candle close (indicative reference, not an order). SL1 uses {tight} × ATR below entry; SL2 uses {wide} × ATR or the lower support-buffer level. SL1 and SL2 are alternative invalidation levels, not two simultaneous stops. Targets begin at 2R and 3R relative to SL2. T1 may be capped below measured resistance; T2 then requires a breakout. Entry range and risk are checked. These are scenarios, not forecasts.")
        st.write("BUY WATCH is not a confirmed entry. PRICE MOVED, STOP REGION and TARGET REGION flag setups for reassessment. Missing/invalid levels are blank. Recheck liquidity, market conditions and actual exchange tick-size before using any level. A stop is not a guaranteed execution price.")
        st.write("Intraday signals are intraday research; Swing signals use a longer daily timeframe. Report scores and targets are not a guarantee of returns. No automated trades.")
        st.markdown("[SEBI Investor: factors to consider before investing](https://investor.sebi.gov.in/investment-thingsbeforeinv.html)")
    stamp=run.now().strftime("%Y%m%d_%H%M%S")
    suffix="POST_MARKET" if post else "LAST_VALIDATED" if historical else "LIVE"
    st.download_button("Download buy shortlist (CSV)",shortlist.to_csv(index=False).encode("utf-8-sig"),
                       f"MarketPilot_V4_{mode}_Buy_Shortlist_{suffix}_{stamp}.csv","text/csv",
                       key="mp_buy_csv",use_container_width=True)
    col_a,col_b=st.columns(2)
    col_a.download_button("Download full V4 report (CSV)",frame.to_csv(index=False).encode("utf-8-sig"),
                          f"MarketPilot_V4_{mode}_{suffix}_{stamp}.csv","text/csv",key="mp_v4_csv",use_container_width=True)
    # Optional Excel export, generated automatically when enabled; no separate report generation step.
    if col_b.checkbox("Excel download",value=False,key="mp_v4_xlsx_enabled"):
        try:
            cached=st.session_state.get("mp_excel_snapshot")
            membership=tuple(shortlist[["Exchange","Symbol","Recommendation","LTP Type"]].itertuples(index=False,name=None))
            identity=(id(run),mode,post,historical,tuple(sorted(holdings)),membership)
            # Limit Excel serialization overhead. Snapshot timestamp is explicit (CSV above is current).
            if not cached or cached["identity"]!=identity or (run.now()-cached["time"]).total_seconds()>=30:
                cached={"identity":identity,"time":run.now(),"bytes":make_excel(frame,shortlist)}
                st.session_state["mp_excel_snapshot"]=cached
            col_b.download_button("Download Excel ("+cached["time"].strftime("%H:%M:%S IST")+")",cached["bytes"],
                f"MarketPilot_V4_{mode}_{suffix}_"+cached["time"].strftime("%Y%m%d_%H%M%S")+".xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",key="mp_v4_excel",use_container_width=True)
        except Exception as exc: col_b.error("Excel export unavailable: "+type(exc).__name__)
    if st.checkbox("Show data timestamps and unavailable constituent details",value=False,key="mp_v4_diag"):
        st.dataframe(shown.reindex(columns=DIAGNOSTICS),use_container_width=True,hide_index=True,height=350)
        st.caption(f"NSE source: {sources.get('NSE','Unavailable')} · BSE source: {sources.get('BSE','Unavailable')}")
        if started_at: st.caption(f"Report started: {started_at.isoformat(timespec='seconds')}")
        st.caption("Last received LTP is diagnostic only. Unmapped or incomplete research cannot rank. Stale live trades have no live LTP or entry confirmation.")
    st.caption("Research-only; no broker order APIs. Scores are not probabilities of profit. Validate against real market data before relying on this model. No assurance of profit.")
