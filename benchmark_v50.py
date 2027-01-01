"""Local synthetic CPU comparison; NOT a real Kite or prediction benchmark."""
import time
import numpy as np
import pandas as pd
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from mp_v50_simple import simple_technical,simple_score
from mp_v4_auto_analysis import score_row,core
NOW=datetime(2026,12,18,12,0,tzinfo=ZoneInfo("Asia/Kolkata"))
idx=pd.bdate_range(end="2026-12-17",periods=240,tz="Asia/Kolkata")
c=100+np.arange(240)*.12+np.sin(np.arange(240)/3)*1.1
f=pd.DataFrame(dict(Open=c-.15,High=c+.8,Low=c-.8,Close=c,Volume=100000+np.arange(240)*300),index=idx)
def old():
    x,_=core.analyze_stock("TEST","NSE","1y","1d","Swing","BULLISH",raw_override=f,daily_override=f,now_fn=lambda:NOW,open_fn=lambda _:False,include_chart=False,stable_research=True)
    if not x:raise RuntimeError("Legacy synthetic technical failed")
    return score_row(x,{},NOW)
def new():return simple_score(simple_technical(f,f,"Swing",NOW),{},NOW)
if __name__=="__main__":
    old();new()
    n=80
    results={}
    for label,func in (("V4.9.2",old),("V5 Simple",new)):
        start=time.perf_counter()
        for _ in range(n):func()
        results[label]=time.perf_counter()-start
    for label,t in results.items():print(f"{label}: {n} synthetic computations: {t:.3f} s")
    print("CPU speed ratio:",round(results["V4.9.2"]/results["V5 Simple"],2))
