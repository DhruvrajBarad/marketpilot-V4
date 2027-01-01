"""Regressions for observed 2027-01-01 live production issues."""
import unittest
from unittest.mock import patch
from datetime import timedelta
import pandas as pd
from mp_v4_auto_analysis import AutoAnalysisController
from mp_v50_simple import SimpleLiveRun
from test_v43_stable import make_run,MASTER,CAL,NOW,hist,liquid_tick
from test_auto_analysis import daily

class ProductionTests(unittest.TestCase):
    def test_daily_only_seed_not_intraday_ready(self):
        r=make_run(SimpleLiveRun,"Intraday")
        r.history[1]={"day":NOW.date(),"daily":daily(NOW,250),"intraday":pd.DataFrame()}
        r.manager.ticks[1]=liquid_tick(1)
        row=r.report().query("Token==1").iloc[0]
        self.assertEqual(row["History Status"],"PENDING")
        self.assertTrue(pd.isna(row.Rank))
    def test_loaded_history_without_latest_candle_disclosed(self):
        r=make_run(SimpleLiveRun,"Intraday")
        r.history[1]={"day":NOW.date(),"daily":daily(NOW,250),"intraday":hist(pd.date_range(pd.Timestamp(NOW)-timedelta(days=2),periods=100,freq="15min"))}
        r.manager.ticks[1]=liquid_tick(1)
        row=r.report().query("Token==1").iloc[0]
        self.assertEqual(row["History Status"],"READY")
        self.assertEqual(row["Analysis Status"],"LATEST COMPLETED CANDLE PENDING")
        self.assertTrue(pd.isna(row.Rank))
    def test_switch_roundtrip_reuses_intraday_history_without_scoring(self):
        c=AutoAnalysisController(simple=True);r=make_run(SimpleLiveRun,"Intraday")
        c.run=r;bars=hist(pd.date_range(pd.Timestamp(NOW)-timedelta(days=2),periods=100,freq="15min"))
        r.history[1]={"day":NOW.date(),"daily":daily(NOW,250),"intraday":bars,"five":bars}
        with patch.object(SimpleLiveRun,"start"):
            c.start(r.manager,"key","access",MASTER,MASTER,"Swing",CAL,now_fn=lambda:NOW)
            self.assertIs(c.current().history[1]["intraday"],bars)
            c.start(r.manager,"key","access",MASTER,MASTER,"Intraday",CAL,now_fn=lambda:NOW)
            self.assertIs(c.current().history[1]["intraday"],bars)
            self.assertFalse(c.current().tech)
            self.assertTrue(c.current().report().Rank.isna().all())
            c.start(r.manager,"key","different-access",MASTER,MASTER,"Swing",CAL,now_fn=lambda:NOW)
            self.assertFalse(c.current().history)
    def test_same_candle_retry_is_paced(self):
        r=make_run(SimpleLiveRun,"Intraday")
        r.history[1]={"day":NOW.date(),"daily":daily(NOW,250),"intraday":pd.DataFrame()}
        with patch.object(r,"_fetch",side_effect=RuntimeError("temporarily unavailable")) as fetch:
            self.assertTrue(r._catch_up(NOW))
            self.assertFalse(r._catch_up(NOW+timedelta(seconds=2)))
            # Stay within the same candle slot and confirm retry becomes eligible.
            self.assertTrue(r._catch_up(NOW+timedelta(seconds=91)))
            self.assertEqual(fetch.call_count,2)
if __name__=="__main__":unittest.main()
