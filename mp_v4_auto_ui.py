"""One V4 report. All calculations run in the independent automatic analysis service."""
from __future__ import annotations
import pandas as pd
import streamlit as st
from mp_v4_trade_report import make_excel, SHORTLIST_COLUMNS

PRIMARY=["Rank","Exchange","Symbol","Mode","LTP","Technical /10","Fundamental /10","News /10","Sector /10",
         "AI Consistency /10","Common Score /100","Data Coverage %","Recommendation","Analysis Status",
         "Trade Age (s)","Data Source","Entry","Target 1","Target 2","Stop Loss 1","Stop Loss 2","Risk Reward"]
DIAGNOSTICS=["Exchange","Constituent","Symbol","Token","Mapping Status","LTP","Last received LTP",
             "Last Tick Time","Receive Time","Last Trade Time","Last Candle Time","Tick Age (s)",
             "Receive Age (s)","Trade Age (s)","Analysis trade age (s)","Candle start age (s)","Analyzed At IST",
             "Feed Status","History Status","Analysis Status","Research attempted components",
             "Data Source","Fundamental Status","News Status","Sector Status","Fundamental source",
             "Fundamental retrieved","Reporting period","Provider update time","News latest publication","News sources","Sector method"]

def render_master_report(service,api_key,access,mode):
    current=service.controller.current()
    if not current or not access or current.api_key!=api_key or current.access!=access:
        st.info("Click Generate V4 Report after daily Zerodha authorisation and BSE list setup. The report fills automatically as fresh trades and analysis become available.")
        return
    if current.mode!=mode:
        st.info(f"{mode} selected. Click Generate V4 Report to switch from {current.mode}. Previous mode's results are hidden.")
        return
    timeframe="1-day candles" if mode=="Swing" else "15-minute candles + daily trend confirmation"
    st.caption(f"{mode} report · {timeframe} · auto refresh 5 s · fresh trades ≤60 s")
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
    b.metric("Mapped / subscribed",f"{mapped_count:,}")
    c.metric("Fresh trades",f"{int(fresh.sum()):,}")
    d.metric("Fully ranked",f"{int(ranked.sum()):,}")
    counts={ex:int(frame.Exchange.eq(ex).sum()) for ex in ("NSE","BSE")}
    st.caption(f"WebSocket: {status} · NSE {counts['NSE']} + BSE {counts['BSE']} · History ready: {int(history.sum())} · Technical ready: {int(technical.sum())} · All 3 research components attempted: {int(research.sum())}/{mapped_count}")
    st.progress(float(research.sum())/max(1,mapped_count),text="Research coverage (attempted, not guaranteed available)")
    if mapped_count!=expected:
        st.warning(f"{expected-mapped_count} constituents have mapping errors. They are included in this report without a live score or rank.")
    if not fresh.any():
        st.warning("Waiting for fresh Zerodha trades. Market closure, unavailable feed or old ticks cannot produce a live rank.")
    elif not ranked.any():
        st.info("Report is filling automatically: historical warm-up, live technical scoring and external research are in progress.")
    # Default report/export includes every constituent. Filters affect the view only.
    shown=frame
    if exchange!="Both": shown=shown.loc[shown.Exchange.eq(exchange)]
    if search:
        shown=shown.loc[shown.Symbol.astype(str).str.contains(search,regex=False)|shown.Constituent.astype(str).str.contains(search,regex=False)]
    if ranked_only: shown=shown.loc[shown.Rank.notna()]
    st.caption("Live price/candles: Zerodha only. Fundamental and news are external cached research; sector uses Zerodha history. Final V4 score appears only after coverage and freshness validation.")
    st.subheader(f"V4 Master Report — {mode}")
    st.dataframe(shown.reindex(columns=PRIMARY),use_container_width=True,hide_index=True,height=540,
        column_config={"LTP":st.column_config.NumberColumn("Live LTP",format="₹ %.2f"),
                       "Common Score /100":st.column_config.NumberColumn("V4 Score /100",format="%.1f"),
                       "Trade Age (s)":st.column_config.NumberColumn("Trade age (s)",format="%.0f")})
    st.subheader(f"STRONG BUY / BUY WATCH — {mode}")
    historical=not shortlist.empty and shortlist["LTP Type"].eq("LAST VALIDATED").all()
    if historical:
        st.warning("LAST VALIDATED SNAPSHOT — not a current signal. Prices, model classifications and levels are from the last ranked report in this session. Do not interpret them as live.")
    elif shortlist.empty:
        st.info("No eligible STRONG BUY / BUY WATCH rows in the currently ranked report. Unranked, stale and incomplete rows are excluded.")
    else:
        strong=int(shortlist.Recommendation.eq("STRONG BUY").sum())
        st.caption(f"{strong} STRONG BUY · {len(shortlist)-strong} BUY WATCH · both exchanges, from the current fully ranked V4 report")
    st.dataframe(shortlist.reindex(columns=SHORTLIST_COLUMNS),hide_index=True,use_container_width=True,height=340,
        column_config={**{name:st.column_config.NumberColumn(name,format="₹ %.2f")
                         for name in ("LTP","Buy Price","Target Price 1","Target Price 2","Stop Loss 1","Stop Loss 2","Risk / Share (SL2)")},
                       "LTP":st.column_config.NumberColumn("Live / Last LTP",format="₹ %.2f"),
                       "V4 Score /100":st.column_config.NumberColumn("V4 Score /100",format="%.1f"),
                       "R:R T1":st.column_config.NumberColumn("Reward/Risk T1",format="%.2f"),
                       "R:R T2":st.column_config.NumberColumn("Reward/Risk T2",format="%.2f")})
    with st.expander("How to interpret the shortlist"):
        tight,wide=("1","1.5") if mode=="Intraday" else ("1.5","2")
        st.write(f"Buy Price is the analyzed candle close (indicative reference, not an order). SL1 uses {tight} × ATR below entry; SL2 uses {wide} × ATR or the lower support-buffer level. SL1 and SL2 are alternative invalidation levels, not two simultaneous stops. Targets are 2R and 3R relative to SL2; these are scenarios, not price forecasts.")
        st.write("BUY WATCH is not a confirmed entry. PRICE MOVED, STOP REGION and TARGET REGION flag setups for reassessment. Missing/invalid levels are blank. Recheck liquidity, market conditions and actual exchange tick-size before using any level. A stop is not a guaranteed execution price.")
        st.write("Intraday signals are intraday research; Swing signals use a longer daily timeframe. Report scores and targets are not a guarantee of returns. No automated trades.")
        st.markdown("[SEBI Investor: factors to consider before investing](https://investor.sebi.gov.in/investment-thingsbeforeinv.html)")
    stamp=run.now().strftime("%Y%m%d_%H%M%S")
    suffix="LAST_VALIDATED" if historical else "LIVE"
    st.download_button("Download buy shortlist (CSV)",shortlist.to_csv(index=False).encode("utf-8-sig"),
                       f"MarketPilot_V4_{mode}_Buy_Shortlist_{suffix}_{stamp}.csv","text/csv",
                       key="mp_buy_csv",use_container_width=True)
    col_a,col_b=st.columns(2)
    col_a.download_button("Download full V4 report (CSV)",frame.to_csv(index=False).encode("utf-8-sig"),
                          f"MarketPilot_V4_{mode}_{stamp}.csv","text/csv",key="mp_v4_csv",use_container_width=True)
    # Optional Excel export, generated automatically when enabled; no separate report generation step.
    if col_b.checkbox("Excel download",value=False,key="mp_v4_xlsx_enabled"):
        try:
            cached=st.session_state.get("mp_excel_snapshot")
            membership=tuple(shortlist[["Exchange","Symbol","Recommendation","LTP Type"]].itertuples(index=False,name=None))
            identity=(id(run),mode,historical,tuple(sorted(holdings)),membership)
            # Limit Excel serialization overhead. Snapshot timestamp is explicit (CSV above is current).
            if not cached or cached["identity"]!=identity or (run.now()-cached["time"]).total_seconds()>=30:
                cached={"identity":identity,"time":run.now(),"bytes":make_excel(frame,shortlist)}
                st.session_state["mp_excel_snapshot"]=cached
            col_b.download_button("Download Excel ("+cached["time"].strftime("%H:%M:%S IST")+")",cached["bytes"],
                f"MarketPilot_V4_{mode}_"+cached["time"].strftime("%Y%m%d_%H%M%S")+".xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",key="mp_v4_excel",use_container_width=True)
        except Exception as exc: col_b.error("Excel export unavailable: "+type(exc).__name__)
    if st.checkbox("Show data timestamps and unavailable constituent details",value=False,key="mp_v4_diag"):
        st.dataframe(shown.reindex(columns=DIAGNOSTICS),use_container_width=True,hide_index=True,height=350)
        st.caption(f"NSE source: {sources.get('NSE','Unavailable')} · BSE source: {sources.get('BSE','Unavailable')}")
        if started_at: st.caption(f"Report started: {started_at.isoformat(timespec='seconds')}")
        st.caption("Last received LTP is diagnostic only. Unmapped, stale, insufficient-history and incomplete-research rows cannot rank.")
    st.caption("Research-only; no broker order APIs. Scores are not probabilities of profit. Validate against real market data before relying on this model. No assurance of profit.")
