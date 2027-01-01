"""Compact shortlist-first view. Master and detailed columns are opt-in."""
import pandas as pd
import streamlit as st
from mp_v4_trade_report import make_excel

SHORT=["Exchange","Symbol","LTP","Recommendation","Buy Price","Target Price 1","Target Price 2","Stop Loss 1","Stop Loss 2","V4 Score /100","Data Coverage %","Entry Status","Risk Alert","LTP Type","Trading Date"]
MASTER=["Rank","Exchange","Constituent","Symbol","LTP","Recommendation","Common Score /100","Data Coverage %","Technical /10","Fundamental /10","Sector /10","News /10","Feed Status","Trade Age (s)","Instrument Series","Mapping Method","Last Candle Time","Missing Parameters","Analysis Status"]
def render(service,key,access,mode):
    run,frame,_,_=service.current(key,access,mode=mode)
    if run is None or frame is None or frame.empty:
        st.info("Preparing the V4 report.");return
    post=bool(getattr(run,"is_post",False));now=run.now()
    st.caption(f"V5.1.1 Simple · {mode} · "+(f"POST MARKET — {run.session.day} · last completed Zerodha session" if post and run.session else f"LIVE — {now.strftime('%H:%M:%S IST')} · 60-second freshness"))
    short=service.shortlist(key,access,mode,frame,run)
    fresh=frame["Feed Status"].eq("HISTORICAL" if post else "LIVE")
    a,b,c,d=st.columns(4)
    a.metric("NSE + BSE",len(frame));b.metric("Last close" if post else "Fresh trades",int(fresh.sum()));c.metric("Ranked",int(frame.Rank.notna().sum()));d.metric("Buy watch / strong",len(short))
    status,_,_,_=service.manager.snapshot()
    mapping=int(frame["Mapping Status"].eq("MAPPED").sum())
    st.caption(f"Mapped {mapping}/{len(frame)} · Feed: {'market closed' if post else status} · Research scores use completed candles; missing factors earn zero points.")
    if mode=="Intraday" and not post:
        loaded=int(frame["History Status"].eq("READY").sum())
        completed=int(frame["Last Candle Time"].notna().sum()) if "Last Candle Time" in frame else 0
        if completed<mapping:st.caption(f"15m history loaded: {loaded}/{mapping} · Technical calculated: {completed}/{mapping}. Rankings require the latest verified candle plus a fresh trade.")
    if mapping<len(frame):st.caption(f"{len(frame)-mapping} constituents remain unmapped; full report shows exact mapping status. No alternative exchange price substitution.")
    if not post and not fresh.any():st.warning("No fresh Zerodha trades yet. No stale prices are ranked.")
    if post:st.info("Post-market watchlist only. Revalidate against fresh prices next session.")
    if frame["Analysis Status"].eq("WAITING FIRST COMPLETED 15m").any():st.info("Intraday research begins after the first completed 15-minute candle and 60-second finalization window.")
    a,b=st.columns([1,2])
    ex=a.selectbox("Exchange",["Both","NSE","BSE"],key="v50_exchange")
    query=b.text_input("Find symbol",key="v50_find").strip().upper()
    def filtered(f):
        if ex!="Both":f=f.loc[f.Exchange.eq(ex)]
        if query:f=f.loc[f.Symbol.astype(str).str.upper().str.contains(query,regex=False)]
        return f
    st.subheader("Strong Buy / Buy Watch")
    if short.empty:st.info("No eligible current setups. Fresh trade, latest completed candle and valid risk levels are required. The report updates automatically.")
    else:
        st.caption("BUY WATCH is research, not a confirmed entry. Check coverage, price zone and risk before using levels.")
        st.dataframe(filtered(short).reindex(columns=SHORT),hide_index=True,use_container_width=True,height=min(460,80+35*len(short)),column_config={name:st.column_config.NumberColumn(name,format="₹ %.2f") for name in ("LTP","Buy Price","Target Price 1","Target Price 2","Stop Loss 1","Stop Loss 2")})
    if st.checkbox("Show full NSE 500 + BSE 500 report",key="v50_master"):
        details=st.checkbox("Show data-source and research details",key="v50_detail")
        st.dataframe(filtered(frame) if details else filtered(frame).reindex(columns=MASTER),hide_index=True,use_container_width=True,height=480)
    with st.expander("Report export"):
        def request_export():
            st.session_state["v50_export_request"]=(key,mode,id(run))
        st.button("Prepare Excel",key="v50_prepare",on_click=request_export)
        if st.session_state.get("v50_export_request")==(key,mode,id(run)):
            # Persist the user click across a fast fragment rerun. Clear the
            # request only after a replacement snapshot has been built.
            st.session_state["v50_export"]=(key,mode,id(run),now.isoformat(),make_excel(frame,short))
            st.session_state.pop("v50_export_request",None)
        export=st.session_state.get("v50_export")
        if export and len(export)==5 and export[:3]==(key,mode,id(run)):
            st.download_button("Download Excel",export[4],file_name=f"MarketPilot_V5_1_1_{mode}.xlsx",key="v50_xlsx")
            st.caption(f"Snapshot: {export[3]}")
    with st.expander("Score and risk rules"):
        st.caption("Intraday: technical 75%, fundamental 10%, sector 10%, news 5%. Swing: 60%, 25%, 10%, 5%. These fixed weights are starting heuristics, not optimized probabilities.")
        st.caption("Levels are ATR/market-structure scenarios, not orders or guaranteed outcomes. A watch with incomplete evidence is explicitly unconfirmed. News and market prices are best-effort; no claim of exhaustive coverage.")
