"""One V4 report. All calculations run in the independent automatic analysis service."""
from __future__ import annotations
import io
import pandas as pd
import streamlit as st

PRIMARY=["Rank","Exchange","Symbol","LTP","Technical /10","Fundamental /10","News /10","Sector /10",
         "AI Consistency /10","Common Score /100","Data Coverage %","Recommendation","Analysis Status",
         "Trade Age (s)","Data Source"]
DIAGNOSTICS=["Exchange","Constituent","Symbol","Token","Mapping Status","LTP","Last received LTP",
             "Last Tick Time","Receive Time","Last Trade Time","Last Candle Time","Tick Age (s)",
             "Receive Age (s)","Trade Age (s)","Analysis trade age (s)","Candle start age (s)","Analyzed At IST",
             "Feed Status","History Status","Analysis Status","Research attempted components",
             "Data Source","Fundamental Status","News Status","Sector Status","Fundamental source",
             "Fundamental retrieved","Reporting period","Provider update time","News latest publication","News sources","Sector method"]

def make_excel(frame):
    buf=io.BytesIO()
    with pd.ExcelWriter(buf,engine="openpyxl") as writer:
        excel=frame.copy()
        for col in excel.columns:
            if isinstance(excel[col].dtype,pd.DatetimeTZDtype) or col in {"Last Tick Time","Receive Time","Last Trade Time","Last Candle Time"}:
                excel[col]=excel[col].astype(str)
        excel.to_excel(writer,sheet_name="V4 Master Report",index=False)
    return buf.getvalue()

def render_master_report(service,api_key,access):
    current=service.controller.current()
    if not current or not access or current.api_key!=api_key or current.access!=access:
        st.info("Click Generate V4 Report after daily Zerodha authorisation and BSE list setup. The report fills automatically as fresh trades and analysis become available.")
        return
    st.caption("Current report: "+current.mode+" · updates every 5 seconds · 60-second fresh-trade rule")
    a,b,c=st.columns([1,2,1])
    exchange=a.selectbox("Exchange",["Both","NSE","BSE"],key="mp_report_exchange")
    search=b.text_input("Search symbol or constituent code",key="mp_report_search").strip().upper()
    ranked_only=c.checkbox("Ranked only",value=False,key="mp_report_ranked")
    with st.expander("Optional portfolio holdings"):
        raw=st.text_input("Existing holdings (NSE:RELIANCE, BSE:500325, …)",key="mp_report_holdings")
        holdings={s.strip().upper() for s in raw.replace("\n",",").split(",") if ":" in s}
    run,frame,sources,started_at=service.current(api_key,access,holdings)
    if run is None or frame is None or frame.empty:
        st.info("Report stopped or awaiting constituent data.")
        return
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
    st.dataframe(shown.reindex(columns=PRIMARY),use_container_width=True,hide_index=True,height=540,
        column_config={"LTP":st.column_config.NumberColumn("Live LTP",format="₹ %.2f"),
                       "Common Score /100":st.column_config.NumberColumn("V4 Score /100",format="%.1f"),
                       "Trade Age (s)":st.column_config.NumberColumn("Trade age (s)",format="%.0f")})
    stamp=run.now().strftime("%Y%m%d_%H%M%S")
    col_a,col_b=st.columns(2)
    col_a.download_button("Download full V4 report (CSV)",frame.to_csv(index=False).encode("utf-8-sig"),
                          f"MarketPilot_V4_{stamp}.csv","text/csv",key="mp_v4_csv",use_container_width=True)
    # Optional Excel export, generated automatically when enabled; no separate report generation step.
    if col_b.checkbox("Excel download",value=False,key="mp_v4_xlsx_enabled"):
        try:
            cached=st.session_state.get("mp_excel_snapshot")
            identity=(id(run),tuple(sorted(holdings)))
            # Limit Excel serialization overhead. Snapshot timestamp is explicit (CSV above is current).
            if not cached or cached["identity"]!=identity or (run.now()-cached["time"]).total_seconds()>=30:
                cached={"identity":identity,"time":run.now(),"bytes":make_excel(frame)}
                st.session_state["mp_excel_snapshot"]=cached
            col_b.download_button("Download Excel ("+cached["time"].strftime("%H:%M:%S IST")+")",cached["bytes"],
                "MarketPilot_V4_"+cached["time"].strftime("%Y%m%d_%H%M%S")+".xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",key="mp_v4_excel",use_container_width=True)
        except Exception as exc: col_b.error("Excel export unavailable: "+type(exc).__name__)
    if st.checkbox("Show data timestamps and unavailable constituent details",value=False,key="mp_v4_diag"):
        st.dataframe(shown.reindex(columns=DIAGNOSTICS),use_container_width=True,hide_index=True,height=350)
        st.caption(f"NSE source: {sources.get('NSE','Unavailable')} · BSE source: {sources.get('BSE','Unavailable')}")
        if started_at: st.caption(f"Report started: {started_at.isoformat(timespec='seconds')}")
        st.caption("Last received LTP is diagnostic only. Unmapped, stale, insufficient-history and incomplete-research rows cannot rank.")
    st.caption("Research-only; no broker order APIs. Scores are not probabilities of profit. Report must be validated against real market data before relying on it.")
