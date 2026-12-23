import json,os,tempfile,unittest
from datetime import timedelta
from threading import Event,RLock
from types import SimpleNamespace
from unittest.mock import Mock,patch
import numpy as np
import pandas as pd
from mp_v48_calibration import (AdaptiveCalibration,VERSION,KIND,capture_frame,expected_window,outcome,
                                 evaluate_live,weight_candidates,valid_profile)
from mp_v44_calibration import default_profile
from mp_v4_disk_cache import DiskCache
from test_v43_stable import CAL,NOW,seeded,liquid_tick,hist

def sample(mode="Intraday",when=NOW,identity="NSE:ABC",company="ISIN1"):
    return {"identity":identity,"company":company,"mode":mode,"day":str(when.date()),"observed":when.isoformat(),
            "reference":105.,"entry_low":103.,"entry_high":107.,"s1":100.,"s2":95.,"t1":120.,"t2":130.,
            "features":[9.,9.,9.,9.],"coverage":[1.,1.,1.,1.],"confidence_extra":20.,
            "gap":.5,"spread":5.,"actual_entry_confirmed":True,
            "evidence":{"capture_version":VERSION,"source":"ACTUALLY OBSERVED LIVE REPORT"}}

def bars_for(s,mode,price=105.):
    ix,end=expected_window(s,CAL,mode)
    if mode=="Swing":ix=pd.DatetimeIndex(ix).tz_localize("Asia/Kolkata")
    return hist(ix,price),end

class LiveCalibrationV48Tests(unittest.TestCase):
    def test_intraday_complete_path_and_ambiguous_stop(self):
        s=sample();f,end=bars_for(s,"Intraday")
        self.assertIsNone(outcome(s,f,end+timedelta(minutes=1),CAL,"Intraday"))
        self.assertIsNone(outcome(s,f.iloc[:-1],end+timedelta(minutes=2),CAL,"Intraday"))
        f.loc[f.index[0],["High","Low"]]=[131,94]
        r=outcome(s,f,end+timedelta(minutes=2),CAL,"Intraday")
        self.assertEqual(r["status"],"RESOLVED");self.assertEqual(r["t1_hit"],0);self.assertEqual(r["sl2_hit"],1)
        self.assertLess(r["return_pct"],0)
        f,_=bars_for(s,"Intraday",price=108)
        self.assertEqual(outcome(s,f,end+timedelta(minutes=2),CAL,"Intraday")["status"],"NO ENTRY")
    def test_swing_exact_sessions_and_action(self):
        s=sample("Swing");f,end=bars_for(s,"Swing")
        self.assertEqual(len(f),10)
        self.assertIsNone(outcome(s,f.iloc[1:],end+timedelta(minutes=2),CAL,"Swing"))
        self.assertEqual(outcome(s,f,end+timedelta(minutes=2),CAL,"Swing",[f.index[2]])["status"],"EXCLUDED")
        self.assertIsNone(outcome(s,f,end,CAL,"Swing"))
        self.assertEqual(outcome(s,f,end+timedelta(minutes=2),CAL,"Swing")["status"],"RESOLVED")

    def test_actual_report_capture_mode_dedup_and_freshness(self):
        with tempfile.TemporaryDirectory() as d:
            run=seeded();cal=AdaptiveCalibration(DiskCache(d),"key")
            run.calibration=cal
            for t in run.tokens:
                run.items[t]["ISIN"]="INE123A01010"
                run.manager.ticks[t]=liquid_tick()
            f=run.report()
            self.assertEqual(capture_frame(run,f,NOW),1)
            self.assertEqual(capture_frame(run,f,NOW),0)
            rows=cal._rows("Swing",NOW);self.assertEqual(len(rows),1)
            self.assertTrue(rows[0]["actual_entry_confirmed"]);self.assertEqual(rows[0]["status"],"PENDING")
            self.assertEqual(cal._rows("Intraday",NOW),[])
            # A new cache instance must not capture the same company again.
            run.calibration=AdaptiveCalibration(DiskCache(d),"key")
            self.assertEqual(capture_frame(run,f,NOW),0)
            # Same stale quote cannot be promoted to a new observation.
            run.items[1]["ISIN"]="INE124A01010";run.manager.ticks[1]=liquid_tick(61)
            self.assertEqual(capture_frame(run,f,NOW),0)
    def test_capture_quality_risk_exclusion_and_below_threshold(self):
        with tempfile.TemporaryDirectory() as d:
            run=seeded();run.calibration=AdaptiveCalibration(DiskCache(d),"key")
            run.manager.ticks[1]=liquid_tick();run.manager.ticks[2]=liquid_tick()
            f=run.report()
            # A rejected evidence flag cannot become a training sample.
            f.loc[f.Token==1,"Research Review"]="FILING PERIOD OLD"
            # Observe independent of CURRENT strong-score threshold. This
            # candidate is genuine but was displayed as watch-only.
            f.loc[f.Token==2,"Recommendation"]="BUY WATCH"
            f.loc[f.Token==2,"Entry Status"]="WATCH — RESEARCH NOT CONFIRMED"
            self.assertEqual(capture_frame(run,f,NOW),1)
            got=run.calibration._rows("Swing",NOW)[0]
            self.assertFalse(got["actual_entry_confirmed"]);self.assertEqual(got["identity"],"BSE:ABC")

    def test_later_confirmed_setup_preserved_separately(self):
        with tempfile.TemporaryDirectory() as d:
            run=seeded();run.calibration=AdaptiveCalibration(DiskCache(d),"key")
            run.manager.ticks[1]=liquid_tick();run.manager.ticks[2]=liquid_tick(61)
            f=run.report()
            f.loc[f.Token==1,"Recommendation"]="BUY WATCH"
            f.loc[f.Token==1,"Entry Status"]="WATCH — RESEARCH NOT CONFIRMED"
            self.assertEqual(capture_frame(run,f,NOW),1)
            self.assertEqual(run.calibration.monitor("Swing",NOW)["actual_confirmed"],0)
            # Later actual confirmed record is preserved, without replacing
            # the first candidate in the weight-training cohort.
            self.assertEqual(capture_frame(run,run.report(),NOW),0)
            self.assertEqual(run.calibration.monitor("Swing",NOW)["actual_confirmed"],1)
            self.assertFalse(run.calibration._rows("Swing",NOW)[0]["actual_entry_confirmed"])
            self.assertTrue(run.calibration._rows("Swing",NOW,confirmed=True)[0]["actual_entry_confirmed"])
    def test_resolve_retries_and_modes_no_expensive_fetch(self):
        with tempfile.TemporaryDirectory() as d:
            cal=AdaptiveCalibration(DiskCache(d),"k");intr=sample();sw=sample("Swing",NOW-timedelta(days=35))
            cal.record("Intraday",[intr]);cal.record("Swing",[sw])
            intrbars,intrend=bars_for(intr,"Intraday");swbars,swend=bars_for(sw,"Swing")
            now=max(intrend,swend)+timedelta(minutes=3)
            run=SimpleNamespace(items={1:{"Exchange":"NSE","Symbol":"ABC","ISIN":""}},open=CAL,
                   is_post=True,stop_event=Event(),lock=RLock(),
                   history={1:{"intraday":intrbars.iloc[:-1],"daily":swbars,"factors":{}}},
                   exchange_sources=None,mode="Intraday",_completed=Mock(side_effect=AssertionError("unexpected API")))
            with patch("mp_v41_filings.rows_for",return_value=([],"OK")):
                cal.review(run,now,False)
                self.assertEqual(cal.monitor("Intraday",now)["pending"],1)
                self.assertEqual(cal.monitor("Swing",now)["resolved"],1)
                run.history[1]["intraday"]=intrbars
                cal.review(run,now+timedelta(minutes=2),False)
                self.assertEqual(cal.monitor("Intraday",now)["resolved"],1)
            run._completed.assert_not_called()

    def test_evaluate_genuine_policy_gate_synthetic_fixture(self):
        rows=[]
        for d in pd.bdate_range("2024-01-01",periods=160):
            for i in range(12):
                # Baseline Intraday score 80 for weaker setups, 83+ for strong.
                features=[9.,6.,7.,7.] if i<6 else [8.5,9.,8.,8.]
                rows.append({"identity":str(i),"company":str(i),"day":str(d.date()),"observed":(d+pd.Timedelta(hours=10)).isoformat(),
                      "end":(d+pd.Timedelta(hours=15)).isoformat(),"features":features,"coverage":[1.,1.,1.,1.],
                      "confidence_extra":20.,"return_pct":-1 if i<6 else 1,"status":"RESOLVED"})
        self.assertTrue(all(valid_profile("Intraday",p) for p in weight_candidates("Intraday")))
        result=evaluate_live(rows,"Intraday")
        self.assertEqual(result["status"],"WEIGHT CHANGE VALIDATED")
        self.assertGreater(result["lower_90_pct"],0)
        self.assertEqual(sum(result["candidate"]["weights"].values()),100)
        self.assertEqual(evaluate_live(rows,"Intraday",prior_end=result["holdout_end"])["status"],"AWAITING NEW UNSEEN HOLDOUT")
        self.assertEqual(evaluate_live(rows[:100],"Intraday")["status"],"COLLECTING OBSERVATIONS")

    def test_activation_next_day_optout_and_no_false_precision(self):
        with tempfile.TemporaryDirectory() as d:
            c=AdaptiveCalibration(DiskCache(d),"k")
            candidate=next(weight_candidates("Swing"))
            state={"status":"WEIGHT CHANGE VALIDATED","candidate":candidate,"incumbent":default_profile("Swing"),"effective_after":str(NOW.date()),"holdout_end":"2026-12-16"}
            self.assertTrue(c.cache.put(KIND,c.scope+":Swing",json.dumps(state)))
            with patch.dict(os.environ,{"MP_CALIBRATION_AUTO_APPLY":"1"}):
                self.assertEqual(c.profile("Swing",NOW)["id"],"BASELINE")
                self.assertEqual(c.profile("Swing",NOW+timedelta(days=1)),candidate)
                c.update("Swing",NOW+timedelta(days=1))
                self.assertEqual(c.profile("Swing",NOW+timedelta(days=1)),candidate)
            with patch.dict(os.environ,{"MP_CALIBRATION_AUTO_APPLY":"0"}):
                self.assertEqual(c.profile("Swing",NOW+timedelta(days=1))["id"],"BASELINE")
            self.assertIsNone(c.monitor("Swing",NOW)["t1_hit_pct"])
