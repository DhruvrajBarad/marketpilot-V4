"""Evidence checks calculated once per completed daily history, not per UI refresh."""
import numpy as np
import pandas as pd
from mp_v41_research import number

FIELDS=("Momentum 6-1M %","Momentum 12-1M %","Relative Momentum 6-1M %",
        "Relative Momentum 12-1M %","Annualized Volatility 60D %","Max Drawdown 126D %",
        "Medium Term Evidence")

def _close(frame):
    if frame is None or frame.empty or "Close" not in frame:return pd.Series(dtype=float)
    c=pd.to_numeric(frame.Close,errors="coerce").copy()
    ix=pd.DatetimeIndex(c.index)
    if ix.tz is not None:ix=ix.tz_convert("Asia/Kolkata").tz_localize(None)
    c.index=ix.normalize()
    return c[~c.index.duplicated(keep="last")].sort_index().where(lambda x:np.isfinite(x)&(x>0)).dropna()

def medium_term(daily,benchmark):
    """Original 6/12 minus one month confirmation. Exact aligned trading dates;
    no relative claim if the latest benchmark date or required anchors differ."""
    s,b=_close(daily),_close(benchmark)
    out=dict.fromkeys(FIELDS);out["Medium Term Evidence"]="UNAVAILABLE"
    if len(s)>=61:
        out["Annualized Volatility 60D %"]=round(float(s.pct_change().tail(60).std()*np.sqrt(252)*100),2)
    if len(s)>=126:
        window=s.tail(126)
        out["Max Drawdown 126D %"]=round(float((window/window.cummax()-1).min()*100),2)
    for horizon,label in ((126,"6-1M"),(252,"12-1M")):
        if len(s)<=horizon:continue
        first,last=s.index[-horizon-1],s.index[-22]
        r=100*(s.loc[last]/s.loc[first]-1)
        out[f"Momentum {label} %"]=round(float(r),2)
        if b.empty or b.index[-1]!=s.index[-1]:continue
        # Require the entire stock observation window to be present on the
        # benchmark as well as both endpoints. Do not silently shift dates.
        if not s.index[-horizon-1:].isin(b.index).all():continue
        br=100*(b.loc[last]/b.loc[first]-1)
        out[f"Relative Momentum {label} %"]=round(float(r-br),2)
    relative=[number(out[f"Relative Momentum {p} %"]) for p in ("6-1M","12-1M")]
    if all(v is not None for v in relative):
        out["Medium Term Evidence"]="RELATIVE WEAKNESS" if all(v<0 for v in relative) else "RELATIVE STRENGTH" if all(v>0 for v in relative) else "MIXED"
    return out

def evidence_review(tech,fund,news,now):
    """Conservative confirmation gate, never a new optimized weight or probability."""
    reasons=[]
    if (number(fund.get("Coverage")) or 0)<60:reasons.append("FUNDAMENTAL COVERAGE LOW")
    if (number(news.get("Confidence")) or 0)<45:reasons.append("NEWS EVIDENCE LIMITED")
    if fund.get("Filing Published") and fund.get("Statement Period"):
        try:
            period=pd.Timestamp(fund["Statement Period"]).date()
            basis=str(fund.get("Statement Basis") or "").upper()
            age=(now.date()-period).days
            if age<0:reasons.append("INVALID REPORTING PERIOD")
            elif age>(550 if "ANNUAL" in basis else 240):reasons.append("FILING PERIOD OLD")
        except (TypeError,ValueError,OverflowError):reasons.append("INVALID REPORTING PERIOD")
    if fund.get("Equity Evidence")=="NONPOSITIVE":reasons.append("NONPOSITIVE EQUITY")
    if tech.get("Mode")=="Swing" and fund.get("Earnings Quality")=="CASH FLOW REVIEW":reasons.append("EARNINGS CASH FLOW REVIEW")
    if tech.get("Mode")=="Swing" and tech.get("Medium Term Evidence")=="RELATIVE WEAKNESS":
        reasons.append("6-1M / 12-1M RELATIVE WEAKNESS")
    return "; ".join(reasons)
