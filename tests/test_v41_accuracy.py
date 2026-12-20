import json, tempfile, unittest
from datetime import datetime,timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import numpy as np,pandas as pd
from mp_v41_research import WEIGHTS,rvol,liquidity,momentum,news_assessment
from mp_v41_fundamental import snapshot,growth,assess,ttm
from mp_v41_filings import parse_xbrl,financial_record,company_id,adjusted_history,event_assessment
from mp_v41_signal_validation import simulate,metrics,SignalArchive,walk_forward
from mp_v4_disk_cache import DiskCache
from mp_v4_trade_report import levels
from mp_v4_analysis_core import master_score_v4
from mp_v4_auto_analysis import score_row
from test_auto_analysis import research,NOW
IST=ZoneInfo("Asia/Kolkata")
def bars(index,price=100):
    return pd.DataFrame({"Open":price,"High":price+1,"Low":price-1,"Close":price,"Volume":100000},index=index)
class V41Tests(unittest.TestCase):
    def test_weights_no_repeated_ai(self):
        f={"Available":True,"Score":2,"Coverage":100};n={"Available":True,"Score":6};s={"Available":True,"Score":7}
        a=master_score_v4({"Mode":"Intraday","Score":9},f,n,s)
        b=master_score_v4({"Mode":"Swing","Score":9},f,n,s)
        self.assertAlmostEqual(a["Score"],9*5.5+2+7*2+6*1.5)
        self.assertAlmostEqual(b["Score"],9*3+2*3.5+7*2.5+6)
        self.assertNotIn("AI consistency",a["Components"])
        self.assertTrue(all(sum(w.values())==100 for w in WEIGHTS.values()))
    def test_volume_compares_clock_slots_not_forming_bar(self):
        idx=pd.DatetimeIndex([pd.Timestamp("2026-12-14",tz=IST)+pd.Timedelta(days=i,hours=10,minutes=m) for i in range(5) for m in (0,15)])
        f=bars(idx);f.loc[f.index.minute==15,"Volume"]=1000000
        f.iloc[-2,f.columns.get_loc("Volume")]=200000
        f.iloc[-1,f.columns.get_loc("Volume")]=1
        rv,basis=rvol(f,"Intraday",idx[-1]+pd.Timedelta(minutes=2))
        self.assertEqual(rv,2)
        self.assertIn("forming",basis)
    def test_depth_missing_and_real_bps(self):
        d=bars(pd.date_range("2026-11-01",periods=25,tz=IST))
        self.assertEqual(liquidity({},d)["Liquidity Status"],"UNAVAILABLE")
        t={"depth":{"buy":[{"price":99.9,"quantity":100}],"sell":[{"price":100.1,"quantity":50}]}}
        result=liquidity(t,d)
        self.assertEqual(result["Bid Ask Spread (bps)"],20)
        self.assertAlmostEqual(result["Depth Imbalance"],.333,places=3)
        self.assertEqual(result["Liquidity Status"],"OK")
        self.assertIn("HISTORICAL",liquidity({},d,post=True)["Liquidity Status"])
    def test_momentum_requires_both_horizons(self):
        d=bars(pd.bdate_range("2025-01-01",periods=260,tz=IST))
        d.Close=np.linspace(90,150,len(d))+np.sin(np.arange(len(d)))
        self.assertIsNotNone(momentum(d)["Risk Adjusted Momentum"])
        self.assertIsNone(momentum(d.iloc[-100:])["Risk Adjusted Momentum"])
    def test_quarterly_ttm_and_yoy_not_qoq(self):
        dates=pd.to_datetime(["2026-09-30","2026-06-30","2026-03-31","2025-12-31"])
        inc=pd.DataFrame([list(range(40,0,-10)),[4,3,2,1],[6,5,4,3]],index=["Total Revenue","Net Income","Operating Income"],columns=dates)
        bal=pd.DataFrame([[100]*4,[20]*4,[10]*4],index=["Stockholders Equity","Total Debt","Cash And Cash Equivalents"],columns=dates)
        s=snapshot(inc,pd.DataFrame(),bal,pd.DataFrame(),pd.DataFrame(),pd.DataFrame())
        self.assertIsNone(s["Statement Revenue Growth"])
        self.assertAlmostEqual(s["QoQ Revenue Growth"],40/30-1)
        self.assertAlmostEqual(s["ROCE Estimate"],18/110)
        self.assertIsNone(growth(2,-5))
        self.assertEqual(ttm(inc,["Net Income"],dates[0]),10)
    def test_negative_equity_debt_not_rewarded_bank_model(self):
        m,_,coverage,model=assess({"sector":"Financial Services","industry":"Banks","debtToEquity":-100},{})
        self.assertEqual(model,"BANK");self.assertEqual(coverage,0)
        _,_,coverage2,_=assess({"sector":"Industrials","debtToEquity":-100},{})
        self.assertEqual(coverage2,0)
    def test_news_dedup_identity_time_and_negation(self):
        news=[{"title":"ABC profit rises","Published UTC":NOW.isoformat()},
              {"title":"ABC profit rises","Published UTC":NOW.isoformat()},
              {"title":"other stock fraud","Published UTC":NOW.isoformat()},
              {"title":"ABC default","Published UTC":(NOW+timedelta(days=1)).isoformat()}]
        with patch("mp_v41_research._finbert",return_value=lambda text,**kw:[{"label":"positive","score":.95}]):
            r=news_assessment(news,NOW,"ABC","ABC")
        self.assertEqual(r["Unique Relevant News"],1);self.assertGreater(r["Score"],5)
        self.assertFalse(news_assessment([{"title":"ABC profit rises","published":"x"}],NOW,"ABC","ABC")["Available"])
    def test_xbrl_entity_period_and_units(self):
        xml=b'<xbrl xmlns:i="urn:i"><context id="c"><entity><identifier>ABC</identifier></entity><period><startDate>2025-04-01</startDate><endDate>2026-03-31</endDate></period></context><unit id="r"><measure>INR</measure></unit><i:RevenueFromOperations contextRef="c" unitRef="r">1000</i:RevenueFromOperations></xbrl>'
        self.assertEqual(parse_xbrl(xml,"2026-03-31","ABC")["revenue"],1000)
        self.assertEqual(parse_xbrl(xml,"2026-03-31","OTHER"),{})
        with self.assertRaises(ValueError):parse_xbrl(b'<!DOCTYPE x><x/>',"2026-03-31","ABC")
    def test_verified_manifest_only_explicit_adjustment(self):
        idx=pd.date_range("2026-12-15",periods=3,tz=IST);f=bars(idx)
        row={"category":"SPLIT","event_date":"2026-12-17","price_factor":"0.5","price_basis":"UNADJUSTED"}
        item={"Exchange":"NSE","Symbol":"ABC"}
        with patch("mp_v41_filings.rows_for",return_value=([row],"LOCAL IMPORT")):
            x,status=adjusted_history(f,item,NOW);self.assertEqual(x.Close.tolist(),[50,50,100]);self.assertEqual(x.Volume.iloc[0],200000)
            self.assertEqual(f.Close.iloc[0],100)
        with patch("mp_v41_filings.rows_for",return_value=([dict(row,price_basis="UNKNOWN")],"LOCAL IMPORT")):
            x,status=adjusted_history(f,item,NOW);self.assertIn("REVIEW",status);self.assertEqual(x.Close.tolist(),[100]*3)
        self.assertEqual(company_id({"Exchange":"BSE","Symbol":"ABC","ISIN":"INE000A01018"}),"INE000A01018")
    def test_official_period_does_not_mix_unpublished_or_stale(self):
        row={"period":"2026-09-30","basis":"TTM","published_at":"2026-10-30T12:00:00+05:30","roe":"0.18","source_state":"LOCAL IMPORT"}
        with patch("mp_v41_filings.rows_for",return_value=([row],"LOCAL IMPORT")):
            result,state=financial_record({"Exchange":"NSE","Symbol":"A"},NOW)
            self.assertEqual(result["roe"],.18)
    def test_target_resistance_changes_reference_levels(self):
        p=levels(100,2,99,"Swing",resistance=106)
        self.assertLess(p["Target 1"],106)
        self.assertLess(p["Risk Reward"],2)
        self.assertTrue(p["Target Method"].startswith("T1 BELOW"))
    def test_liquidity_and_event_risk_remove_buy(self):
        t={"Score":10,"Signal":"BUY SETUP","Mode":"Swing","Liquidity Status":"WIDE SPREAD"}
        r=score_row(t,research(),NOW)
        self.assertNotIn(r["Recommendation"],["STRONG BUY","BUY WATCH"])
        self.assertEqual(r["Trade Confirmation"],"RISK FILTER")
    def test_forward_no_lookahead_stop_first(self):
        sig={"observed":"2026-12-17T16:00:00+05:30","mode":"Swing","phase":"LIVE","entry":100,"t1":104,"t2":106,"s1":98,"s2":96,"atr":4}
        idx=pd.DatetimeIndex([pd.Timestamp("2026-12-17",tz=IST),pd.Timestamp("2026-12-18",tz=IST)])
        f=bars(idx);f.loc[f.index[0],["High","Low"]]=[150,50];f.loc[f.index[1],["High","Low"]]=[110,95]
        r=simulate(sig,f,NOW.replace(hour=16))
        self.assertEqual(r["status"],"RESOLVED");self.assertEqual(r["t1_hit"],0);self.assertEqual(r["sl2_hit"],1);self.assertEqual(r["return_pct"],-4)
    def test_archive_future_timestamp_rejection_and_persistence(self):
        row={"Exchange":"NSE","Symbol":"ABC","Mode":"Swing","Rank":1,"Feed Status":"LIVE","Recommendation":"BUY WATCH","Trade Confirmation":"REVIEW",
             "Trading Date":str(NOW.date()),"Entry":100,"Target 1":104,"Target 2":106,"Stop Loss 1":98,"Stop Loss 2":96,"ATR":4,
             "Last Trade Time":NOW,"Last Tick Time":NOW,"Receive Time":NOW}
        with tempfile.TemporaryDirectory() as tmp:
            archive=SignalArchive(DiskCache(tmp),"key")
            archive.record(pd.DataFrame([dict(row,**{"Last Trade Time":NOW-timedelta(seconds=61)})]),NOW)
            archive.record(pd.DataFrame([row]),NOW)
            archive.record(pd.DataFrame([row]),NOW+timedelta(seconds=2))
            db=archive._db()
            self.assertEqual(db.execute("SELECT count(*) FROM v41_signals").fetchone()[0],1)
            db.close()
    def test_sample_size_and_chronological_validation(self):
        self.assertIsNone(metrics([])["Historical T1 Hit %"])
        row={"t1_hit":1,"t2_hit":0,"sl2_hit":1,"sl1_hit":0,"return_pct":-2,"holding_bars":2,"observed":NOW.isoformat()}
        self.assertIsNone(metrics([row]*19)["Historical T1 Hit %"])
        self.assertEqual(metrics([row]*20)["Historical T1 Hit %"],100)
        self.assertEqual(walk_forward([row]*20),[])
if __name__=="__main__":unittest.main()
