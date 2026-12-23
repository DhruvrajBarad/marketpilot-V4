import tempfile
import unittest
from datetime import timedelta
from unittest.mock import Mock
import numpy as np
import pandas as pd
from mp_v47_cache import save,read,event_allows,warm_intraday
from mp_v47_research import medium_term,evidence_review
from mp_v47_provider import ProviderGuard
from mp_v4_disk_cache import DiskCache
from mp_v4_auto_analysis import score_row
from mp_v41_research import momentum
from test_auto_analysis import NOW,daily
from test_v43_stable import make_run,ready,tech,CAL,hist,IntradayResearchRun

class ResearchV47(unittest.TestCase):
    def test_relative_momentum_and_stale_benchmark(self):
        s=daily(NOW,270);b=s.copy()
        s["Close"]=np.linspace(100,130,len(s));b["Close"]=np.linspace(100,200,len(b))
        m=medium_term(s,b)
        self.assertEqual(m["Medium Term Evidence"],"RELATIVE WEAKNESS")
        self.assertLess(m["Relative Momentum 6-1M %"],0)
        self.assertIsNotNone(m["Max Drawdown 126D %"])
        self.assertIsNone(momentum(s,b.iloc[:-1])["Relative Momentum 6M %"])
        self.assertEqual(medium_term(s,b.iloc[:-1])["Medium Term Evidence"],"UNAVAILABLE")
        self.assertEqual(medium_term(s,b.drop(b.index[-50]))["Medium Term Evidence"],"UNAVAILABLE")
        # Reversal in the most recent 21 sessions does not alter 6-1 return.
        s.loc[s.index[-21:],"Close"]*=2
        self.assertEqual(medium_term(s,b)["Momentum 6-1M %"],m["Momentum 6-1M %"])

    def test_new_risk_gates(self):
        r=ready();t=tech()
        t["Medium Term Evidence"]="RELATIVE WEAKNESS"
        self.assertIn("RELATIVE WEAKNESS",evidence_review(t,r["fundamental"]["value"],r["news"]["value"],NOW))
        self.assertNotEqual(score_row({**t,"_stable_research":True},r,NOW)["Recommendation"],"STRONG BUY")
        r=ready();r["fundamental"]["value"]["Coverage"]=50
        self.assertIn("COVERAGE LOW",score_row({**tech(),"_stable_research":True},r,NOW)["Research Review"])
        r=ready();r["fundamental"]["value"]["Statement Period"]="2025-10-01";r["fundamental"]["value"]["Statement Basis"]="TTM"
        self.assertIn("FILING PERIOD OLD",score_row({**tech(),"_stable_research":True},r,NOW)["Research Review"])
        r=ready();r["fundamental"]["value"]["Earnings Quality"]="CASH FLOW REVIEW"
        self.assertIn("CASH FLOW REVIEW",score_row({**tech(),"_stable_research":True},r,NOW)["Research Review"])

    def test_cache_absolute_expiry_mode_and_scope(self):
        with tempfile.TemporaryDirectory() as d:
            cache=DiskCache(d)
            entry={"value":{"Available":True,"Score":np.float64(8),"Coverage":80,"Retrieved UTC":NOW.isoformat()},
                   "retrieved":NOW,"expires":NOW+timedelta(hours=6)}
            self.assertTrue(save(cache,"account","NSE:A","fundamental","Swing",entry))
            got=read(DiskCache(d),"account","NSE:A","fundamental","Intraday",NOW+timedelta(hours=1))
            self.assertEqual(got["retrieved"],NOW);self.assertEqual(got["expires"],entry["expires"])
            self.assertIsNone(read(cache,"account","NSE:A","fundamental","Swing",entry["expires"]))
            self.assertIsNone(read(cache,"different","NSE:A","fundamental","Swing",NOW))
            self.assertIsNone(read(cache,"account","NSE:B","fundamental","Swing",NOW))
            self.assertFalse(save(cache,"account","NSE:A","fundamental","Swing",{**entry,"value":{"Available":False,"Score":None}}))
            self.assertFalse(event_allows(got,{"category":"RESULTS","pending":False,"detected":(NOW+timedelta(minutes=1)).isoformat(),"until":(NOW+timedelta(hours=1)).isoformat()},"fundamental",NOW+timedelta(minutes=2)))

    def test_same_session_rest_cache(self):
        with tempfile.TemporaryDirectory() as d:
            run=make_run(IntradayResearchRun,"Intraday");run.cache=DiskCache(d)
            sess=CAL.session(NOW.date())
            start=pd.Timestamp(sess.start)
            prior=hist(pd.date_range(start-pd.Timedelta(days=4),periods=80,freq="15min"))
            today=hist(pd.date_range(start,periods=20,freq="15min"))
            run._fetch=Mock(return_value=pd.concat([prior,today]))
            first=warm_intraday(run,1,NOW,"15minute",90)
            self.assertEqual(run._fetch.call_count,1)
            self.assertLessEqual(first.index[-1]+pd.Timedelta(minutes=15,seconds=60),pd.Timestamp(NOW))
            second=warm_intraday(run,1,NOW,"15minute",90)
            self.assertEqual(run._fetch.call_count,1)
            pd.testing.assert_frame_equal(first,second,check_freq=False,check_dtype=False)
            later=NOW+timedelta(minutes=16)
            run._fetch.return_value=today
            third=warm_intraday(run,1,later,"15minute",90)
            self.assertEqual(run._fetch.call_args.args,(1,1,"15minute"))
            self.assertGreater(third.index[-1],first.index[-1])
            self.assertLessEqual(third.index[-1]+pd.Timedelta(minutes=15,seconds=60),pd.Timestamp(later))

    def test_circuit_breaker(self):
        t=[0.];guard=ProviderGuard(lambda:t[0])
        self.assertTrue(guard.allow())
        guard.failure();self.assertTrue(guard.allow())
        guard.failure();self.assertFalse(guard.allow())
        t[0]=60;self.assertTrue(guard.allow());self.assertFalse(guard.allow())
        guard.success();self.assertTrue(guard.allow())
        guard.failure(rate_limited=True);self.assertFalse(guard.allow())
