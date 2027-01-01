"""Offline synthetic performance smoke test. No API keys, network or price claims.
Run from the project root: python benchmark_v492.py"""
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from time import perf_counter
import json
import numpy as np
import pandas as pd
import mp_v4_analysis_core as core
from mp_v43_stable import SwingResearchRun
from mp_v4_session import TradingCalendar

now=datetime(2026,12,31,14,45,tzinfo=ZoneInfo("Asia/Kolkata"))
cal=TradingCalendar(library=False)
def bars(idx):
    t=np.arange(len(idx));c=100+t*.035+np.sin(t/3)*.7
    return pd.DataFrame({"Open":c-.1,"High":c+1,"Low":c-1,"Close":c,"Volume":10000+np.arange(len(idx))*2},index=idx)
days=pd.date_range(end=pd.Timestamp(cal.completed(now).day).tz_localize("Asia/Kolkata"),periods=280,freq="B")
daily=bars(days)
sessions=pd.date_range(end=pd.Timestamp(now.date()).tz_localize("Asia/Kolkata"),periods=60,freq="B")
idx=pd.DatetimeIndex([d+pd.Timedelta(hours=9,minutes=15+15*i) for d in sessions for i in range(25) if d+pd.Timedelta(hours=9,minutes=30+15*i)<=pd.Timestamp(now)])
raw=bars(idx)
start=perf_counter();good=0;score=None
for i in range(80):
    x,e=core.analyze_stock("SYNTH","NSE","14d","15m","Intraday","BULLISH",raw_override=raw,daily_override=daily,now_fn=lambda:now,open_fn=lambda _:False,include_chart=False,stable_research=True)
    if x:good+=1;score=x.get("Score")
technical=perf_counter()-start
class Manager:
    def snapshot(self):return "CONNECTED","",{i:tick for i in range(1,1001)},list(range(1,1001))
    def tick_snapshot(self,t):return tick.copy()
tick={"received_at":now,"exchange_timestamp":now,"last_trade_time":now,"last_price":110}
master=pd.DataFrame([{"instrument_token":i,"exchange":"NSE" if i<=500 else "BSE","tradingsymbol":"S"+str(i),"name":"Synthetic "+str(i)} for i in range(1,1001)])
r=SwingResearchRun(Manager(),"synthetic","not-a-real-token",master,master,"Swing",cal,now_fn=lambda:now)
tech={"Mode":"Swing","Score":8.0,"Signal":"WATCH","Price":110,"Candle time":daily.index[-1],"Previous Close":110,"Long Trend":"BULLISH","Relative Momentum 6M %":4,"Liquidity Status":"HISTORICAL TURNOVER OK / DEPTH NOT LIVE","ATR":2}
for t in r.tokens:
    r.tech[t]=tech.copy();r.history[t]={"day":now.date(),"daily":daily}
    r._publish(t,now)
r.report()
start=perf_counter()
for _ in range(5):frame=r.report()
report=perf_counter()-start
print(json.dumps({"synthetic_technical_80_seconds":round(technical,3),"technical_valid":good,"last_technical_score":score,"synthetic_1000_rows_5_reports_seconds":round(report,3),"rows":len(frame),"ranks":int(frame.Rank.notna().sum())}))
