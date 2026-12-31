import unittest, tempfile, json, io
from datetime import timedelta
from unittest.mock import patch
import pandas as pd
from mp_v4_auto_analysis import score_row
from mp_v4_analysis_core import master_score_v4
from mp_v41_fundamental import assess,upgrade_cached_fundamental
from mp_v47_cache import read,save
from mp_v4_disk_cache import DiskCache
from mp_v49_history import AuditedCalibration, validate_observation, shadow_window,shadow_outcome
from mp_v4_trade_report import build_shortlist
from mp_v4_oneclick import full_report
from test_v43_stable import NOW,CAL,seeded,liquid_tick,hist,ready,tech
from test_v48_calibration import sample,bars_for
from mp_v44_calibration import default_profile
from universe500 import read_constituent_metadata

class V49Tests(unittest.TestCase):
    def test_earned_not_normalized_and_zero_score(self):
        row=master_score_v4({"Mode":"Intraday","Score":8},{"Available":False,"Score":None,"Coverage":0},{"Available":False},{"Available":True,"Score":7})
        self.assertEqual(row["Earned Points"],58)
        self.assertEqual(row["Coverage"],75)
        self.assertAlmostEqual(row["Score"],77.3)
        row=master_score_v4({"Mode":"Intraday","Score":0},{"Available":False},{"Available":False},{"Available":False})
        self.assertEqual(row["Earned Points"],0)
        self.assertEqual(row["Coverage"],55)
    def test_partial_rank_no_shortlist_and_expiry(self):
        r=seeded();r.manager.ticks[1]=liquid_tick()
        r.research[1]["news"]["expires"]=NOW
        r._publish(1,NOW)
        f=r.report();row=f.query("Token==1").iloc[0]
        self.assertEqual(row["Analysis Status"],"PARTIAL RESEARCH")
        self.assertTrue(pd.notna(row.Rank))
        self.assertIn("News: REFRESH PENDING",row["Missing Parameters"])
        inv=pd.DataFrame([{"Token":i,"Exchange":r.items[i]["Exchange"],"Symbol":"ABC","Constituent":"ABC","Mapping Status":"MAPPED"} for i in r.tokens])
        out=full_report(inv,f,"Swing")
        self.assertTrue(pd.notna(out.query("Token==1").iloc[0].Rank))
        self.assertFalse(build_shortlist(out,"Swing",NOW).Exchange.eq(r.items[1]["Exchange"]).any())
    def test_unknown_sector_and_margin_recovered_from_same_period(self):
        raw={"Available":True,"Score":6,"Coverage":60,"Financial Model":"NON-FINANCIAL","Metrics":{"ROE":.2,"Profit YoY":.1,"Profit Margin":None},"Profile":{},"Statements":{"Net Income":20,"Revenue":100,"Statement Period":"2026-09-30"}}
        out=upgrade_cached_fundamental(raw,{"sector":"Industrials","classification_source":"Nifty Indices constituent CSV"})
        self.assertEqual(out["Metrics"]["Profit Margin"],.2)
        self.assertIn("2026-09-30",out["Profit Margin Basis"])
        self.assertEqual(out["Financial Model"],"NON-FINANCIAL")
        self.assertEqual(raw["Metrics"]["Profit Margin"],None)
        unknown=upgrade_cached_fundamental(raw)
        self.assertEqual(unknown["Financial Model"],"UNKNOWN")
        self.assertLess(unknown["Coverage"],40)
        data=b"Company Name,Industry,Symbol,ISIN Code\nABC Bank,Financial Services,ABC,INE123A01010\n"
        self.assertEqual(read_constituent_metadata(data)["ABC"]["isin"],"INE123A01010")
    def test_external_legacy_five_min_cache_reuse_and_expiry(self):
        with tempfile.TemporaryDirectory() as d:
            c=DiskCache(d)
            e={"value":{"Available":True,"Score":8,"Coverage":80,"Data Source":"Yahoo Finance / yfinance (external research)"},"retrieved":NOW,"expires":NOW+timedelta(minutes=5)}
            save(c,"key","NSE:A","fundamental","Swing",e)
            r=read(c,"key","NSE:A","fundamental","Intraday",NOW+timedelta(hours=3))
            self.assertEqual(r["retrieved"],NOW);self.assertEqual(r["expires"],NOW+timedelta(hours=24))
            self.assertIsNone(read(c,"key","NSE:A","fundamental","Intraday",NOW+timedelta(hours=24)))
    def test_real_legacy_gate_compatible_and_invalid(self):
        with tempfile.TemporaryDirectory() as d:
            c=AuditedCalibration(DiskCache(d),"key")
            a=sample();a["evidence"].update(research_scored_at=NOW.isoformat(),technical_candle=(NOW-timedelta(minutes=20)).isoformat(),filing_published=(NOW-timedelta(days=1)).isoformat())
            self.assertEqual(validate_observation(a,"Intraday",NOW),[])
            old={**a,"identity":"NSE:OLD","company":"NSE:OLD","evidence":{"capture_version":"v45","source":"ACTUALLY OBSERVED LIVE V4 REPORT"}}
            with c._db() as db:
                db.executemany("INSERT INTO v44_calibration VALUES(?,?,?,?,?,NULL)",[(c.legacy_scope,"Intraday",r["identity"],r["day"],json.dumps(r)) for r in (old,a)])
            audit=c.audit_history("Intraday",NOW)
            self.assertEqual(audit["legacy"],2);self.assertEqual(audit["legacy_excluded"],1);self.assertEqual(audit["migrated"],1)
            self.assertEqual(len(c._rows("Intraday",NOW)),1)
            self.assertEqual(c._rows("Intraday",NOW)[0]["status"],"PENDING")
            self.assertEqual(c.profile("Intraday",NOW),default_profile("Intraday"))
    def test_observations_separate_and_no_future_leakage(self):
        with tempfile.TemporaryDirectory() as d:
            c=AuditedCalibration(DiskCache(d),"key");r=seeded()
            r.calibration=c
            r.manager.ticks[1]=liquid_tick()
            r.research[1]["news"]["expires"]=NOW;r._publish(1,NOW)
            f=r.report()
            n=c.capture_research(r,f,NOW)
            self.assertGreaterEqual(n,1)
            self.assertEqual(c.capture_research(r,f,NOW),0)
            self.assertEqual(c._rows("Swing",NOW),[])
            audit=c.audit_history("Swing",NOW)
            self.assertGreaterEqual(audit["shadow"],1)
            a=sample("Intraday");a["phase"]="POST MARKET"
            idx,end=shadow_window(a,CAL,"Intraday")
            self.assertGreater(idx[0].date(),NOW.date())
            bars=hist(idx,105)
            self.assertIsNone(shadow_outcome(a,bars,end,CAL,"Intraday"))
            self.assertIsNone(shadow_outcome(a,bars.iloc[:-1],end+timedelta(minutes=2),CAL,"Intraday"))
            self.assertEqual(shadow_outcome(a,bars,end+timedelta(minutes=2),CAL,"Intraday")["status"],"RESOLVED")

class PriorCacheTests(unittest.TestCase):
    def test_prior_post_market_rest_cache_reused_before_first_bar(self):
        from mp_v47_cache import warm_intraday
        from test_v43_stable import make_run,IntradayResearchRun
        from unittest.mock import Mock
        today=CAL.session(NOW.date())
        morning=today.start+timedelta(minutes=4)
        prior=CAL.completed(morning)
        with tempfile.TemporaryDirectory() as d:
            r=make_run(IntradayResearchRun,"Intraday");r.cache=DiskCache(d)
            item=r.items[1]
            key=r.cache.history_key(r.api_key,[1,item["Exchange"],item["Symbol"]],"15minute-v42-90d",prior)
            grid=pd.date_range(prior.start,pd.Timestamp(prior.end)-pd.Timedelta(minutes=15),freq="15min")
            earlier=pd.date_range(prior.start-timedelta(days=4),periods=80,freq="15min")
            r.cache.save_history(key,hist(earlier.append(grid),105))
            r._fetch=Mock(side_effect=AssertionError("no repeated historical download"))
            f=warm_intraday(r,1,morning,"15minute",90)
            self.assertEqual(f.index[-1].date(),prior.day)
            r._fetch.assert_not_called()
