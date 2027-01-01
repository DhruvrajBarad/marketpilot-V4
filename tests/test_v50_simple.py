import unittest
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch
import pandas as pd
from test_v43_stable import make_run,tech,ready,liquid_tick,CAL,NOW,MASTER
from test_auto_analysis import daily,Fake
from test_postmarket import CLOSED,intraday
from mp_v50_simple import SimpleLiveRun,SimplePostRun,simple_score,simple_technical
from mp_v4_trade_report import build_shortlist
from mp_v4_disk_cache import DiskCache
from mp_v4_auto_analysis import AutoAnalysisController

def sample(mode="Swing"):
    return {**tech(mode),"Technical Coverage %":100,"Breakout Confirmed":True,"RVOL":1.8}
def full_research():
    r=ready();r["news"]["value"]={**r["news"]["value"],"News Coverage Method":"JOURNAL + BULK + TARGETED RSS RESPONSE"}
    return r

class V50Tests(unittest.TestCase):
    def test_points_not_normalized(self):
        t=sample("Intraday")
        row=simple_score(t,{},NOW)
        self.assertAlmostEqual(row["Common Score /100"],71.25)
        self.assertEqual(row["Common Score /100"],row["Rank Score /100"])
        self.assertEqual(row["Recommendation"],"BUY WATCH")
        self.assertEqual(row["Data Coverage %"],75)
        self.assertFalse(row["_rankable"])
    def test_complete_only_strong(self):
        row=simple_score(sample(),full_research(),NOW)
        self.assertEqual(row["Recommendation"],"STRONG BUY")
        self.assertTrue(row["_rankable"])
        self.assertGreaterEqual(row["Common Score /100"],70)
    def test_risk_blocks_and_missing_levels(self):
        for t in ({**sample(),"Level Status":"WIDE RISK DISTANCE"},{**sample(),"Liquidity Status":"LOW TURNOVER"}):
            self.assertNotIn(simple_score(t,full_research(),NOW)["Recommendation"],{"STRONG BUY","BUY WATCH"})
        r=full_research();r["news"]["value"]["Event Risk"]="MATERIAL RISK REVIEW"
        self.assertEqual(simple_score(sample(),r,NOW)["Recommendation"],"HOLD")
    def test_expired_news_does_not_confirm(self):
        r=full_research();r["news"]["expires"]=NOW
        self.assertEqual(simple_score(sample(),r,NOW)["Recommendation"],"BUY WATCH")
    def test_zero_news_score_not_required_for_event_check(self):
        r=full_research(); r["news"]["value"]={**r["news"]["value"],"Score":None,"Available":False}
        a=simple_score(sample(),r,NOW)
        self.assertEqual(a["Event Risk"],"NO FLAG IN AVAILABLE EVIDENCE")
        self.assertIsNone(a["News /10"])
    def test_live_boundary_and_shortlist(self):
        r=make_run(SimpleLiveRun)
        for t in r.tokens:r.tech[t]=sample();r._publish(t,NOW)
        r.manager.ticks[1]=liquid_tick(60);r.manager.ticks[2]=liquid_tick(61)
        frame=r.report()
        self.assertEqual(frame.Rank.notna().sum(),1)
        short=build_shortlist(frame,"Swing",NOW)
        self.assertEqual(list(short.Exchange),["NSE"])
        self.assertEqual(list(short.Recommendation),["BUY WATCH"])
        self.assertEqual(short.LTP.iloc[0],105)
        r.manager.ticks[1]=liquid_tick(61)
        self.assertTrue(build_shortlist(r.report(),"Swing",NOW).empty)
    def test_previous_intraday_candle_not_ranked(self):
        r=make_run(SimpleLiveRun,"Intraday")
        r.tech[1]={**sample("Intraday"),"Candle time":sample("Intraday")["Candle time"]-timedelta(minutes=15)}
        r._publish(1,NOW)
        self.assertTrue(r.report().Rank.isna().all())
    def test_non_candidate_no_targeted_request(self):
        r=make_run(SimpleLiveRun)
        for t in r.tokens:r.research[t]={"news":{**ready()["news"],"value":{**ready()["news"]["value"],"Targeted Check Pending":True}}}
        self.assertIsNone(r._select_lane(NOW,"news"))
        r.tech[1]=sample();r._publish(1,NOW)
        self.assertEqual(r._select_lane(NOW,"news"),(1,"news"))
    def test_daily_and_intraday_post_no_five_minute_request(self):
        calls=[]
        def fetch(a,b,t,days,interval):
            calls.append((days,interval))
            return daily(CLOSED+timedelta(days=1),240) if interval=="day" else intraday(CAL.completed(CLOSED))
        r=SimplePostRun(Fake(),"key","access",MASTER,MASTER,"Intraday",CAL,now_fn=lambda:CLOSED,history_fn=fetch)
        r._post_one(1)
        self.assertEqual([i for _,i in calls],["day","15minute"])
        self.assertLessEqual(calls[0][0],365)
        a=r.report().query("Token==1").iloc[0]
        self.assertEqual(a["Feed Status"],"HISTORICAL")
        self.assertEqual(a["LTP Type"],"LAST CLOSE")
        self.assertEqual(a["Trading Date"],str(CLOSED.date()))
    def test_forward_research_scoped_and_recordable(self):
        with TemporaryDirectory() as d:
            r=SimpleLiveRun(Fake(),"key","access",MASTER,MASTER,"Swing",CAL,now_fn=lambda:NOW,cache=DiskCache(d))
            r.tech[1]=sample();r._publish(1,NOW);r.manager.ticks[1]=liquid_tick(1)
            self.assertEqual(r.calibration.capture_research(r,r.report(),NOW),1)
            self.assertEqual(r.calibration.capture_research(r,r.report(),NOW),0)
    def test_technical_score_bounded_and_no_future(self):
        f=daily(n=240)
        a=simple_technical(f,f,"Swing",NOW)
        self.assertTrue(0<=a["Score"]<=10)
        self.assertEqual(a["Candle time"],f.index[-1])
        self.assertLessEqual(a["Score"]*10,a["Technical Coverage %"])
