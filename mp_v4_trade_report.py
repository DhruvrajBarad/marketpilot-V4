"""Mode-specific indicative long setup levels and strictly filtered V4 shortlist."""
from __future__ import annotations
import io
import math
import pandas as pd
from zoneinfo import ZoneInfo
from mp_v4_freshness import age_seconds, within_window

IST=ZoneInfo("Asia/Kolkata")
MODES={"Intraday":(1.0,1.5),"Swing":(1.5,2.0)}
BUY_ACTIONS={"STRONG BUY","BUY WATCH"}
SHORTLIST_COLUMNS=[
    "Exchange","Symbol","LTP","Recommendation","Buy Price","Target Price 1","Target Price 2",
    "Stop Loss 1","Stop Loss 2","Setup Status","Entry Status","Risk Alert","News Alert","News Published IST","News Alert State","Research Price","Research scored at","Last Candle Time","Trailing Reference","Opening Gap %","LTP Type","Trading Date","Session End IST","Last Trade IST","Report IST","Mode","V4 Score /100",
    "Risk / Share (SL2)","R:R T1","R:R T2","Plan Status","Data Coverage %","Rank Status","Points breakdown","Missing Parameters",
    "Entry Low","Entry High","Data Confidence /100","Trade Confirmation","Liquidity Status","Event Risk",
    "Risk Adjusted Momentum","RVOL","Level Status","Historical Sample Size","Historical T1 Hit %","Historical T2 Hit %",
    "Historical SL1 Hit %","Historical SL2 Hit %","Validation Status","Target Method",
    "Replay Sample Size","Replay T1 Hit %","Replay T2 Hit %","Replay SL1 Hit %","Replay SL2 Hit %","Replay T1 95% CI Low","Replay T1 95% CI High","Replay Status","Swing 5D Sample Size","Swing 5D T1 Hit %","Swing 5D T2 Hit %","Swing 5D SL1 Hit %","Swing 5D SL2 Hit %","Swing 5D Status","Swing 10D Sample Size","Swing 10D T1 Hit %","Swing 10D T2 Hit %","Swing 10D SL1 Hit %","Swing 10D SL2 Hit %","Swing 10D Status","Swing 20D Sample Size","Swing 20D T1 Hit %","Swing 20D T2 Hit %","Swing 20D SL1 Hit %","Swing 20D SL2 Hit %","Swing 20D Status",
]

def number(value):
    try:
        value=float(value)
        return value if math.isfinite(value) else None
    except (ValueError,TypeError,OverflowError):
        return None

def levels(close,atr,support,mode,resistance=None):
    """Entry reference and 2R/3R scenarios from the wider protective stop.
    The two stops are alternatives, not simultaneous orders. Prices are indicative
    to paise precision, not exchange tick-size validated.
    """
    price,atr,support=map(number,(close,atr,support))
    if mode not in MODES or price is None or atr is None or min(price,atr)<=0: return {}
    tight,wide=MODES[mode]
    entry=round(price,2)
    stop1=round(price-tight*atr,2)
    atr_stop=price-wide*atr
    stop2=round(min(atr_stop,support-.15*atr) if support is not None and 0<support<price else atr_stop,2)
    if not all(math.isfinite(v) for v in (entry,stop1,stop2)) or not 0<stop2<stop1<entry: return {}
    risk=round(entry-stop2,2)
    t1=round(entry+2*risk,2); t2=round(entry+3*risk,2)
    resistance=number(resistance)
    method="2R / 3R SCENARIOS"
    if resistance is not None and entry<resistance<t1+.15*atr:
        t1=min(t1,round(resistance-.15*atr,2))
        method="T1 BELOW RESISTANCE / T2 CONDITIONAL ON BREAKOUT"
    if not entry<t1<t2:return {}
    if not all(math.isfinite(v) for v in (t1,t2,risk)) or not entry<t1<t2: return {}
    return {"Entry":entry,"Stop Loss":stop2,"Stop Loss 1":stop1,"Stop Loss 2":stop2,
            "Target 1":t1,"Target 2":t2,"Target Method":method,"Risk Reward":round((t1-entry)/risk,2)}

def ist_string(value):
    try:
        t=pd.Timestamp(value)
        if pd.isna(t) or t.tzinfo is None: return ""
        return t.tz_convert(IST).isoformat(timespec="seconds")
    except (ValueError,TypeError,OverflowError):
        return ""

def plan_for_row(row):
    fields=("Entry","Target 1","Target 2","Stop Loss 1","Stop Loss 2")
    e,t1,t2,s1,s2=(number(row.get(c)) for c in fields)
    ltp=number(row.get("LTP")); atr=number(row.get("ATR"))
    if ltp is None and row.get("Research Engine") in {"V4.3 COMPLETED RESEARCH","V4.4 COMPLETED RESEARCH"}:ltp=number(row.get("Research Price"))
    if any(x is None for x in (e,t1,t2,s1,s2,ltp,atr)) or not 0<s2<s1<e<t1<t2 or min(ltp,atr)<=0:
        return {"Plan Status":"LEVELS UNAVAILABLE — verify candles / price precision"}
    risk=round(e-s2,2)
    if risk<=0: return {"Plan Status":"LEVELS UNAVAILABLE"}
    # These labels qualify the existing model classification, not trading orders.
    if ltp<=s1: status="STOP REGION — re-evaluate"
    elif ltp>=t1: status="TARGET REGION — re-evaluate"
    elif abs(ltp-e)>.25*atr+.005: status="PRICE MOVED — refresh setup"
    elif row.get("Recommendation")=="BUY WATCH": status="WATCH — confirmation pending"
    elif row.get("Mode")=="Intraday" and str(row.get("Daily Confirmation"))!="BULLISH": status="WATCH — daily trend not confirmed"
    else: status="SETUP REFERENCE — verify before use"
    return {"Buy Price":e,"Target Price 1":t1,"Target Price 2":t2,"Stop Loss 1":s1,"Stop Loss 2":s2,
            "Risk / Share (SL2)":risk,"R:R T1":round((t1-e)/risk,2),"R:R T2":round((t2-e)/risk,2),
            "Plan Status":status}

def build_shortlist(frame,mode,now,post=False):
    """Only current, fully ranked, exact V4 BUY classifications for the selected mode."""
    if mode not in MODES: raise ValueError("Invalid analysis mode")
    wanted={"Rank","Mode","Feed Status","Analysis Status","Recommendation","Exchange","Symbol","LTP","Common Score /100"}
    if frame is None or frame.empty or not wanted.issubset(frame.columns):
        return pd.DataFrame(columns=SHORTLIST_COLUMNS)
    stable=frame.get("Research Engine",pd.Series("",index=frame.index)).isin(["V4.3 COMPLETED RESEARCH","V4.4 COMPLETED RESEARCH"])
    simple=frame.get("Research Engine",pd.Series("",index=frame.index)).eq("V5 SIMPLE")
    strict=frame["Feed Status"].eq("HISTORICAL" if post else "LIVE")
    v5=simple & strict & (frame["Analysis Status"].eq("COMPLETE") | (frame["Analysis Status"].eq("PARTIAL RESEARCH") & frame["Recommendation"].eq("BUY WATCH")))
    mask=(frame["Mode"].eq(mode)&(frame["Feed Status"].eq("HISTORICAL" if post else "LIVE")|stable)&(frame["Analysis Status"].eq("COMPLETE") & ~simple | v5)&
          frame.Rank.notna()&frame["Recommendation"].isin(BUY_ACTIONS))
    candidates=frame.loc[mask].sort_values("Rank",kind="stable")
    rows=[]
    for row in candidates.to_dict("records"):
        ltp=number(row.get("LTP")); score=number(row.get("Common Score /100"))
        is_stable=row.get("Research Engine") in {"V4.3 COMPLETED RESEARCH","V4.4 COMPLETED RESEARCH"}
        is_simple=row.get("Research Engine")=="V5 SIMPLE"
        if is_simple and (row.get("Risk Alert") or "BLOCKED" in str(row.get("Entry Status"))):continue
        if ((post or not is_stable) and (ltp is None or ltp<=0)) or score is None or not 0<=score<=100: continue
        if not post and not all(within_window(age_seconds(now,row.get(name))) for name in ("Last Trade Time","Last Tick Time","Receive Time")):
            if not is_stable:continue
            ltp=None;row["LTP"]=None;row["Entry Status"]="WAITING FOR FRESH TICK"
        if post and (row.get("Report Type")!="POST MARKET" or not row.get("Trading Date") or not row.get("Session End IST")): continue
        plan=plan_for_row(row)
        if is_simple and plan.get("Buy Price") is None:continue
        if (is_stable or is_simple) and plan.get("Buy Price") is not None:plan["Plan Status"]=row.get("Entry Status","RESEARCH ONLY")
        if post and plan.get("Buy Price") is not None:
            plan["Plan Status"]="POST MARKET WATCHLIST — revalidate next session"
        rows.append({"Exchange":row["Exchange"],"Symbol":row["Symbol"],"LTP":ltp,
                     "Recommendation":row["Recommendation"],"Mode":mode,"LTP Type":"LAST CLOSE" if post else "LIVE" if ltp is not None else "UNAVAILABLE",
                     **{name:row.get(name) for name in ("Setup Status","Entry Status","Risk Alert","News Alert","News Published IST","News Alert State","Research Price","Research scored at","Last Candle Time","Trailing Reference","Opening Gap %")},
                     "Trading Date":row.get("Trading Date") if post else now.date().isoformat(),"Session End IST":row.get("Session End IST") if post else "",
                     "Last Trade IST":ist_string(row.get("Last Trade Time")),"Report IST":ist_string(now),
                     "V4 Score /100":score,**plan,**{name:row.get(name) for name in SHORTLIST_COLUMNS[SHORTLIST_COLUMNS.index("Plan Status")+1:]}})
    return pd.DataFrame(rows,columns=SHORTLIST_COLUMNS)

def historical_shortlist(frame):
    """Previously validated candidates are descriptive snapshots, not current signals."""
    previous=frame.copy(deep=True)
    previous["LTP Type"]="LAST VALIDATED"
    previous["Plan Status"]="HISTORICAL ONLY — no current signal"
    previous["Entry Status"]="HISTORICAL ONLY"
    return previous

def make_excel(frame,shortlist):
    buf=io.BytesIO()
    with pd.ExcelWriter(buf,engine="openpyxl") as writer:
        for sheet,data in (("V4 Master Report",frame),("Buy Shortlist",shortlist)):
            excel=data.copy()
            for col in excel.columns:
                if isinstance(excel[col].dtype,pd.DatetimeTZDtype) or col in {"Last Tick Time","Receive Time","Last Trade Time","Last Candle Time"}:
                    excel[col]=excel[col].astype(str)
            excel.to_excel(writer,sheet_name=sheet,index=False)
    return buf.getvalue()
