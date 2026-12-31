from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
from datetime import timedelta
import os
import pandas as pd
import numpy as np
from mp_v44_calibration import Calibration,default_profile,profile_valid,evaluate,next_result,candidates
from mp_v44_news_journal import NewsJournal,parse_rss,build_aliases,match_headline
from mp_v44_events import is_impact
from mp_v4_disk_cache import DiskCache
from mp_v43_stable import SwingResearchRun,IntradayResearchRun
from mp_v4_analysis_core import master_score_v4
from test_auto_analysis import NOW
from test_v43_stable import seeded,liquid_tick,CAL,tech,ready,MASTER,make_run,hist

def event(now=NOW,title="ABC financial results"):
    return {"subject":title,"published_at":(now-timedelta(minutes=1)).isoformat(),"publication_known":True,"category":"RESULTS","source_url":"https://www.nseindia.com/companies-listing/corporate-filings-announcements","exchange":"NSE","symbol":"ABC"}

class UpgradeTests(TestCase):
    def test_news_event_blocks_both_modes_and_dedup(self):
        for cls,mode in ((SwingResearchRun,"Swing"),(IntradayResearchRun,"Intraday")):
            r=seeded(cls,mode);r.manager.ticks[1]=liquid_tick()
            before=r.report().query("Token==1").iloc[0]
            self.assertTrue(r._register_urgent(1,event(),NOW,True))
            immediate=r.report().query("Token==1").iloc[0]
            self.assertEqual(immediate["Recommendation"],"HOLD — NEWS REVIEW")
            self.assertEqual(immediate["Entry Status"],"NEWS RISK REVIEW / BLOCKED")
            self.assertEqual(immediate["Rank Status"],"PARTIAL / RESEARCH ONLY")
            self.assertLess(immediate["Rank Score /100"],before["Rank Score /100"])
            self.assertFalse(r._register_urgent(1,event(),NOW,True))
            self.assertEqual(r.alert_table().iloc[0]["Both entries"],"BLOCKED — NEWS REVIEW")
            self.assertEqual(r._select_research(NOW,r.manager.ticks),(1,"news"))
    def test_restart_retains_pending_event(self):
        with TemporaryDirectory() as tmp:
            c=DiskCache(tmp);r=SwingResearchRun(make_run().manager,"key","access",MASTER,MASTER,"Swing",CAL,now_fn=lambda:NOW,cache=c)
            self.assertTrue(r._register_urgent(1,event(),NOW,True));r._persist_events()
            later=NOW+timedelta(minutes=10)
            r2=IntradayResearchRun(r.manager,"key","access",MASTER,MASTER,"Intraday",CAL,now_fn=lambda:later,cache=c)
            self.assertIn(1,r2.urgent_alerts);self.assertFalse(r2._register_urgent(1,event(),later,True))
    def test_news_journal_dedup_recovery(self):
        with TemporaryDirectory() as tmp:
            c=DiskCache(tmp);j=NewsJournal(c,"key",NOW)
            j.checkpoint("NSE official",NOW,"OK / COMPLETE")
            later=NOW+timedelta(days=2)
            new=NewsJournal(c,"key",later)
            e=event(NOW+timedelta(days=1))
            new.record("NSE official",[e,e],later)
            df=new.read()
            self.assertEqual(len(df),1);self.assertEqual(df.iloc[0]["Status"],"RECOVERED SINCE LAST CHECK")
            self.assertNotEqual(df.iloc[0]["Published IST"],df.iloc[0]["Detected IST"])
    def test_backfill_resume_no_cursor_advance_on_error(self):
        class Mock:
            def _stopped(self):return False
            def _fetch(self,*a,**kw):raise RuntimeError("denied")
        with TemporaryDirectory() as tmp:
            j=NewsJournal(DiskCache(tmp),"k",NOW)
            j.backfill(Mock(),"NSE",NOW,lambda *a,**kw:None)
            self.assertTrue(j.state["NSE official"]["archive_status"].startswith("BACKFILL UNAVAILABLE"))
            self.assertNotIn("checked",j.state["NSE official"])
            j2=NewsJournal(j.cache,"k",NOW+timedelta(days=2))
            self.assertEqual(j2.state["NSE official"]["day"],j.state["NSE official"]["day"])
    def test_backfill_advances_successful_window(self):
        class Mock:
            def _stopped(self):return False
            def _fetch(self,*a,**kw):return []
        with TemporaryDirectory() as tmp:
            j=NewsJournal(DiskCache(tmp),"k",NOW)
            j.backfill(Mock(),"NSE",NOW,lambda *a,**kw:None)
            self.assertEqual(j.state["NSE official"]["day"],str(NOW.date()-timedelta(days=6)))
    def test_rss_title_mapping_and_future(self):
        raw=b'<rss><channel><item><title>ABC Financial results</title><link>https://example.com/a</link><pubDate>Fri, 18 Dec 2026 05:00:00 GMT</pubDate><source>Publisher</source></item><item><title>Future</title><link>https://example.com/b</link><pubDate>Fri, 18 Dec 2026 23:00:00 GMT</pubDate></item></channel></rss>'
        rows=parse_rss(raw,NOW,"test")
        self.assertEqual(len(rows),1)
        aliases=build_aliases({1:{"Symbol":"RELIANCE","Name":"RELIANCE INDUSTRIES LIMITED","ISIN":"X"},2:{"Symbol":"IDEA","Name":"Vodafone Idea","ISIN":"Y"}})
        self.assertEqual(match_headline("Reliance Industries financial results",aliases),{1})
        self.assertEqual(match_headline("new idea for investors",aliases),set())
        self.assertTrue(is_impact({"subject":"Reliance Industries financial results"}))
    def test_fixed_horizon_outcome_and_missing(self):
        session=CAL.session(NOW.date());end=session.end
        begin=pd.Timestamp(session.start)+pd.Timedelta(minutes=15*((NOW-session.start)//timedelta(minutes=15)+1))
        f=hist(pd.date_range(begin,pd.Timestamp(end)-pd.Timedelta(minutes=15),freq="15min"),100)
        f.loc[f.index[-1],"Close"]=101
        obs={"observed":NOW.isoformat(),"reference":100}
        self.assertIsNone(next_result(obs,f,NOW,CAL,"Intraday"))
        val=next_result(obs,f,end+timedelta(minutes=2),CAL,"Intraday");self.assertEqual(val["return_pct"],1)
        self.assertIn("GAP",next_result(obs,f.iloc[:-1],end+timedelta(minutes=2),CAL,"Intraday")["status"])
    def test_calibration_gate_defaults_and_opt_in(self):
        self.assertEqual(evaluate([],"Swing")["status"],"COLLECTING OBSERVATIONS")
        self.assertTrue(all(profile_valid("Swing",p) for p in candidates("Swing")))
        p=default_profile("Swing");p["gap"]=3
        self.assertFalse(profile_valid("Swing",p))
        with TemporaryDirectory() as tmp:
            c=Calibration(DiskCache(tmp),"key")
            self.assertEqual(c.profile("Swing")["id"],"BASELINE")
            candidate=next(p for p in candidates("Swing") if p["gap"]==1.5)
            import json
            c.cache.put("calibration_v44",c.scope+":Swing",json.dumps({"status":"HOLDOUT PASSED / SHADOW","candidate":candidate}))
            with patch.dict(os.environ,{"MP_CALIBRATION_AUTO_APPLY":"0"}):self.assertEqual(c.profile("Swing")["id"],"BASELINE")
            with patch.dict(os.environ,{"MP_CALIBRATION_AUTO_APPLY":"1"}):self.assertEqual(c.profile("Swing"),candidate)
    def test_calibration_chronological_gate(self):
        # Synthetic only: candidate tighter gap avoids systematically losing observations.
        rows=[]
        dates=pd.bdate_range("2024-01-01",periods=160)
        for d in dates:
            for i in range(12):
                obs=(d+pd.Timedelta(hours=10)).isoformat()
                rows.append({"day":d.date().isoformat(),"observed":obs,"end":(d+pd.Timedelta(hours=15)).isoformat(),
                    "identity":str(i),"features":[9.,9.,9.,9.],"coverage":[1.,1.,1.,1.],"confidence_extra":20.,
                    "gap":1.8 if i<6 else .5,"spread":20.,"return_pct":-1 if i<6 else 1.})
        result=evaluate(rows,"Intraday")
        self.assertEqual(result["status"],"HOLDOUT PASSED / SHADOW")
        self.assertEqual(result["candidate"]["gap"],1.5)
        self.assertGreater(result["holdout_start"],dates[79].date().isoformat())
        self.assertEqual(evaluate(rows,"Intraday",result["holdout_end"])["status"],"AWAITING NEW UNSEEN HOLDOUT")

    def test_event_companion_calculates_separate_modes_when_ready(self):
        r=seeded(SwingResearchRun,"Swing")
        from test_postmarket import intraday
        from test_auto_analysis import daily
        r.history[1]["daily"]=daily(NOW,260)
        r.history_fn=lambda *args,**kwargs:intraday(CAL.session(NOW.date()))
        r._register_urgent(1,event(),NOW,True,already_researched=True)
        result_news={**r.research[1]["news"]["value"],"Available":True}
        with patch("mp_v41_research.news_assessment",return_value=result_news),patch("mp_v41_filings.event_assessment",return_value=({"Event Risk":"NO FLAG IN AVAILABLE EVIDENCE"},[])):
            r._recalculate_both(1,r.urgent_alerts[1]["id"])
        modes=r.urgent_alerts[1]["mode_results"]
        self.assertIn("Swing",modes);self.assertIn("Intraday",modes)
        self.assertIsNotNone(modes["Swing"]["score"])
        self.assertIsNotNone(modes["Intraday"]["score"])
        self.assertEqual(r.report().query("Token==1").iloc[0]["Entry Status"],"NEWS RISK REVIEW / BLOCKED")
