import ast
import time
import threading
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd
import mp_v4_analysis_core as core
from mp_v4_auto_analysis import (AutoAnalysisRun,AutoAnalysisController,make_daily,merge_intraday,score_row,PARTS)
IST=ZoneInfo("Asia/Kolkata")
NOW=datetime(2026,12,18,11,1,45,tzinfo=IST)

def tick(now,age=0,price=105,vol=12000):
    t=now-timedelta(seconds=age)
    return {"last_price":price,"received_at":t,"exchange_timestamp":t,"last_trade_time":t,
            "volume_traded":vol,"ohlc":{"open":100,"high":106,"low":99,"close":100}}

def daily(now=NOW,n=100):
    index=pd.date_range(end=pd.Timestamp(now).normalize()-pd.Timedelta(days=1),periods=n,freq="B")
    c=80+np.arange(n)*.2+np.sin(np.arange(n)/3)*.8
    return pd.DataFrame({"Open":c-.2,"High":c+1,"Low":c-1,"Close":c,"Volume":10000+np.arange(n)*10},index=index)

class Fake:
    def __init__(self):
        self.ticks={1:tick(NOW),2:tick(NOW)}
        self.status="CONNECTED"
        self.tokens=[1,2]
    def snapshot(self): return self.status,"",dict(self.ticks),list(self.tokens)
    def tick_snapshot(self,t): return dict(self.ticks.get(t,{}))

def run_factory(manager=None, mode="Swing", now_fn=lambda:NOW):
    m=manager or Fake()
    master=pd.DataFrame([{"instrument_token":1,"exchange":"NSE","tradingsymbol":"ABC","name":"A"},
                         {"instrument_token":2,"exchange":"BSE","tradingsymbol":"ABC","name":"A"}])
    r=AutoAnalysisRun(m,"a","b",master,master,mode,calendar=lambda n:True,now_fn=now_fn,
                      history_fn=lambda a,b,t,days,interval:daily(now_fn()))
    return r

FUND={"Available":True,"Score":8.0,"Coverage":100,"Profile":{"sector":"financial"}}
NEWS={"Available":True,"Score":7.0,"Confidence":55,"Label":"POSITIVE"}
SECTOR={"Available":True,"Score":7.0}
def research(now=NOW):
    return {p:{"value":v,"expires":now+timedelta(hours=1),"retrieved":now}
            for p,v in zip(PARTS,(FUND,NEWS,SECTOR))}

class AutoTests(unittest.TestCase):
    def test_navigation_removed_and_start_wired(self):
        src=Path("app.py").read_text()
        self.assertNotIn("PAGES =",src)
        self.assertNotIn("active_page",src)
        self.assertNotIn("st.tabs(",src)
        self.assertIn("Generate V4 Report",src)
        self.assertIn("service.generate(",src)
        self.assertIn("service.stop()",src)
        self.assertIn("render_master_report(service",src)
    def test_valid_daily_is_live_tick(self):
        f=make_daily(tick(NOW),NOW)
        self.assertEqual(f.Close.iloc[-1],105)
        self.assertEqual(f.index[0],pd.Timestamp(NOW).normalize())
        bad=tick(NOW); bad["ohlc"]={}
        self.assertTrue(make_daily(bad,NOW).empty)
    def test_live_intraday_historical_overlap(self):
        hist=pd.DataFrame([[100,102,99,101,1000]],columns=["Open","High","Low","Close","Volume"],
                          index=[pd.Timestamp(NOW).floor("15min")-pd.Timedelta(minutes=15)])
        live=pd.DataFrame([[101,104,100,103,50],[103,105,102,105,60]],columns=hist.columns,
                         index=[hist.index[0],pd.Timestamp(NOW).floor("min")])
        combined=merge_intraday(hist,live,NOW)
        self.assertEqual(combined.iloc[0].Close,101)
        self.assertEqual(combined.iloc[-1].Close,105)
    def test_shared_score_formulas(self):
        tech={"Score":8.,"Signal":"BUY SETUP"}
        row=score_row(tech,research(),NOW)
        self.assertEqual(row["V3 Integrated /100"],core.integrated_score_v3(tech,FUND,NEWS,SECTOR)["Score"])
        self.assertEqual(row["Common Score /100"],core.master_score_v4(tech,FUND,NEWS,SECTOR)["Score"])
        self.assertTrue(row["_rankable"])
        self.assertFalse(score_row(tech,{},NOW)["_rankable"])
    def test_expired_component_cannot_rank(self):
        entries=research();entries["news"]["expires"]=NOW
        row=score_row({"Score":9,"Signal":"BUY SETUP"},entries,NOW)
        self.assertFalse(row["_rankable"])
        self.assertEqual(row["News Status"],"REFRESH PENDING")
    def test_freshness_revalidated_and_dual_exchange(self):
        r=run_factory()
        for t in r.tokens:
            r.history[t]={"day":NOW.date(),"daily":daily(),"intraday":pd.DataFrame()}
            r.research[t]=research()
            r._technical_one(t)
        frame=r.report()
        self.assertEqual(len(frame),2)
        self.assertEqual(set(frame.Exchange),{"NSE","BSE"})
        self.assertEqual(frame.Rank.notna().sum(),2)
        r.manager.ticks[1]=tick(NOW,age=61)
        frame=r.report()
        self.assertEqual(frame.Rank.notna().sum(),1)
        stale=frame.loc[frame.Token.eq(1)].iloc[0]
        self.assertTrue(pd.isna(stale["Common Score /100"]))
        self.assertEqual(stale["Feed Status"],"STALE / INVALID TICK")
        r.manager.status="DISCONNECTED"
        self.assertFalse(r.report().Rank.notna().any())
    def test_unchanged_ohlc_reuses_technical(self):
        r=run_factory()
        r.history[1]={"day":NOW.date(),"daily":daily(),"intraday":pd.DataFrame()}
        with patch.object(core,"analyze_stock",wraps=core.analyze_stock) as calc:
            r._technical_one(1);r._technical_one(1)
            self.assertEqual(calc.call_count,1)
    def test_technical_score_age_not_quote_age(self):
        r=run_factory()
        r.history[1]={"day":NOW.date(),"daily":daily(),"intraday":pd.DataFrame()}
        r.research[1]=research()
        r._technical_one(1)
        r.tech[1]["Score trade time"]=NOW-timedelta(seconds=61)
        frame=r.report()
        row=frame.loc[frame.Token.eq(1)].iloc[0]
        self.assertEqual(row["Analysis Status"],"SCORE UPDATING / STALE")
        self.assertTrue(pd.isna(row.Rank))
    def test_first_trade_starts_pipeline_and_enriches_both(self):
        m=Fake();m.ticks={}
        r=run_factory(m)
        with patch.object(core,"fundamental_assessment_v3",return_value=FUND),patch.object(core,"fetch_comprehensive_news",return_value=[{"title":"ABC profit rises","source":"Example","Published UTC":NOW.isoformat()}]),patch.object(core,"sector_assessment_for_stock",return_value=SECTOR),patch("mp_v41_research._finbert",return_value=lambda text,**kw:[{"label":"positive","score":.95}]):
            r.start()
            try:
                time.sleep(.15)
                self.assertFalse(r.history)
                m.ticks={1:tick(NOW),2:tick(NOW)}
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    if r.report().Rank.notna().sum()==2: break
                    time.sleep(.1)
                self.assertEqual(r.report().Rank.notna().sum(),2)
            finally:
                r.stop()
                for t in r.threads: t.join(2)
        self.assertFalse(any(t.is_alive() for t in r.threads))
    def test_quiet_constituent_enriched_without_false_rank(self):
        m=Fake();m.ticks={1:tick(NOW)}
        r=run_factory(m)
        with patch.object(core,"fundamental_assessment_v3",return_value=FUND),patch.object(core,"fetch_comprehensive_news",return_value=[{"title":"ABC profit rises","source":"Example","Published UTC":NOW.isoformat()}]),patch.object(core,"sector_assessment_for_stock",return_value=SECTOR),patch("mp_v41_research._finbert",return_value=lambda text,**kw:[{"label":"positive","score":.95}]):
            r.start()
            try:
                deadline=time.monotonic()+8
                while time.monotonic()<deadline:
                    report=r.report()
                    if report["Research attempted components"].eq(3).all() and 2 in r.history: break
                    time.sleep(.1)
                report=r.report()
                self.assertTrue(report["Research attempted components"].eq(3).all())
                self.assertIn(2,r.history)
                self.assertTrue(pd.isna(report.loc[report.Token.eq(2),"Rank"].iloc[0]))
                self.assertEqual(report.loc[report.Token.eq(2),"Feed Status"].iloc[0],"NO TICK")
            finally:
                r.stop()
                for t in r.threads:t.join(2)
    def test_slow_research_does_not_block_technical(self):
        r=run_factory()
        barrier=threading.Event()
        def slow(t): barrier.wait(5); return FUND
        with patch.object(core,"fundamental_assessment_v3",side_effect=slow):
            r.start()
            try:
                deadline=time.monotonic()+5
                while time.monotonic()<deadline and r.report()["Technical /10"].notna().sum()!=2: time.sleep(.1)
                self.assertEqual(r.report()["Technical /10"].notna().sum(),2)
                self.assertEqual(r.report().Rank.notna().sum(),0)
            finally:
                r.stop();barrier.set()
                for t in r.threads:t.join(2)
    def test_controller_replaces_and_stops_run(self):
        r=run_factory(); controller=AutoAnalysisController()
        with patch.object(AutoAnalysisRun,"start"):
            master=r.master
            controller.start(r.manager,"a","b",master,master,"Swing")
            first=controller.current()
            controller.start(r.manager,"a","b",master,master,"Intraday")
            self.assertTrue(first.stop_event.is_set())
            self.assertEqual(controller.current().mode,"Intraday")
            second=controller.current(); controller.stop()
            self.assertTrue(second.stop_event.is_set());self.assertIsNone(controller.current())
    def test_fairness_initial_unattempted(self):
        r=run_factory()
        r.research[1]={"fundamental":{"value":{"Available":False},"expires":NOW-timedelta(seconds=1)}}
        self.assertEqual(r._due_part(1,NOW),"news")
    def test_intraday_uses_live_candle(self):
        r=run_factory(mode="Intraday")
        index=pd.date_range(end=pd.Timestamp(NOW).floor("15min")-pd.Timedelta(minutes=15),periods=100,freq="15min")
        h=daily().copy(); h.index=index
        r.history[1]={"day":NOW.date(),"daily":daily(),"intraday":h}
        live=pd.DataFrame([[100,106,99,105,1000]],columns=h.columns,index=[pd.Timestamp(NOW).floor("min")])
        r.manager.tick_and_candles=lambda t:(r.manager.tick_snapshot(t),live)
        r.research[1]=research()
        r._technical_one(1)
        row=r.report().loc[lambda f:f.Token.eq(1)].iloc[0]
        self.assertEqual(row["Price"],105)
        self.assertTrue(pd.notna(row.Rank))
        r.manager.tick_and_candles=lambda t:(r.manager.tick_snapshot(t),pd.DataFrame())
        r._technical_one(1)
        self.assertTrue(pd.isna(r.report().loc[lambda f:f.Token.eq(1)].iloc[0].Rank))
    def test_archive_is_not_live_fallback_after_disconnect(self):
        r=run_factory()
        r.history[1]={"day":NOW.date(),"daily":daily(),"intraday":pd.DataFrame()}
        r.research[1]=research()
        r._technical_one(1)
        a=r.score_archive()
        self.assertEqual(len(a),1)
        r.manager.status="DISCONNECTED"
        self.assertFalse(r.report().Rank.notna().any())
        pd.testing.assert_frame_equal(a,r.score_archive())
    def test_score_archive_time_real(self):
        r=run_factory()
        r.history[1]={"day":NOW.date(),"daily":daily(),"intraday":pd.DataFrame()}
        r.research[1]=research()
        r._technical_one(1)
        row=r.report().loc[lambda f:f.Token.eq(1)].iloc[0]
        self.assertEqual(datetime.fromisoformat(row["Research scored at"]),NOW)

if __name__=="__main__":unittest.main()
