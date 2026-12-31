from datetime import datetime,timedelta
from unittest import TestCase
from unittest.mock import patch
from tempfile import TemporaryDirectory
import pandas as pd
import numpy as np
from mp_v4_freshness import IST
from mp_v4_disk_cache import DiskCache
from mp_v42_exchange import (ExchangeSources,normalize_financial,normalize_event,parse_auto_facts,stamp,code,
    NSE_FILINGS,NSE_MASTER,BSE_MASTER,NSE_ACTIONS,NSE_NEWS,BSE_RSS,BSE_NEWS)
from mp_v41_filings import financial_record,event_assessment,adjusted_history
from mp_v41_research import news_assessment
from mp_v42_replay import replay_metrics,replay,completed,load_or_replay,outcome

NOW=datetime(2026,12,19,18,0,tzinfo=IST)
ITEM={"Exchange":"NSE","Symbol":"ABC","ISIN":"INE123A01016"}
URL="https://nsearchives.nseindia.com/corporate/xbrl/test.xml"
XML=b'<xbrl xmlns:i="urn:i"><i:NSESymbol>ABC</i:NSESymbol><context id="c"><entity><identifier>ABC-CIN</identifier></entity><period><startDate>2026-07-01</startDate><endDate>2026-09-30</endDate></period></context><unit id="r"><measure>INR</measure></unit><i:RevenueFromOperations contextRef="c" unitRef="r">1000</i:RevenueFromOperations><i:ProfitLoss contextRef="c" unitRef="r">100</i:ProfitLoss></xbrl>'
ROW={"symbol":"ABC","cmName":"ABC Ltd","qe_Date":"30-Sep-2026","broadcast_Date":"24-Oct-2026 17:30:00","consolidated":"Consolidated","xbrl":URL}
class Upgrade(TestCase):
    def test_published_time_and_revision_guard(self):
        self.assertIsNone(stamp("2026-09-30",NOW))
        self.assertIsNone(normalize_financial(dict(ROW,revised_Date="20-Dec-2026 12:00:00"),NOW))
        self.assertIsNone(normalize_financial(dict(ROW,xbrl="https://bad.example/x.xml"),NOW))
        self.assertEqual(normalize_financial(ROW,NOW)["period"],"2026-09-30")
    def test_document_identity_and_real_quarter_fact(self):
        meta=normalize_financial(ROW,NOW)
        parsed=parse_auto_facts(XML,meta)
        self.assertEqual(parsed["revenue"],1000)
        self.assertEqual(parsed["facts_count"],2)
        self.assertFalse(parse_auto_facts(XML,dict(meta,symbol="WRONG")))
        self.assertFalse(parse_auto_facts(XML,dict(meta,period="2026-06-30")))
    def test_auto_discovery_and_cache_end_to_end(self):
        calls=[]
        def fetch(url,params,kind):
            calls.append(url)
            if url==NSE_MASTER:return b"SYMBOL,ISIN NUMBER\nABC,INE123A01016\n"
            if url==BSE_MASTER:return [{"SCRIP_CD":"500123","ISIN_NUMBER":"INE123A01016"}]
            if url==NSE_FILINGS:return {"data":[ROW],"totalCount":1,"size":100}
            if url==NSE_ACTIONS:return [{"symbol":"ABC","subject":"Stock Split","exDate":"19-Dec-2026"}]
            if url==NSE_NEWS:return [{"symbol":"ABC","subject":"Financial Results","an_dt":"18-Dec-2026 16:00:00"}]
            if url==BSE_RSS:return b"<rss><channel/></rss>"
            if url==BSE_NEWS:return {"Table":[],"Table1":[{"ROWCNT":0}]}
            if url==URL:return XML
            raise AssertionError(url)
        with TemporaryDirectory() as d:
            cache=DiskCache(d);a=ExchangeSources(cache,{1:ITEM},fetch=fetch)
            self.assertTrue(a.refresh(NOW))
            row,state=financial_record(ITEM,NOW,a)
            self.assertEqual(row["revenue"],1000);self.assertEqual(row["basis"],"QUARTERLY")
            self.assertIsNone(row["roe"]);self.assertTrue("AUTO NSE" in row["source_state"])
            bse={"Exchange":"BSE","Symbol":"ABC-B","Exchange Code":"500123"}
            self.assertEqual(financial_record(bse,NOW,a)[0]["revenue"],1000)
            event,events=event_assessment(ITEM,NOW,a)
            self.assertIn("CORPORATE ACTION REVIEW",event["Event Risk"])
            ex=[r for r in events if r["category"]=="SPLIT"][0]
            self.assertFalse(ex["publication_known"]);self.assertEqual(ex["event_date_basis"],"EX-DATE")
            limit=len(calls)
            a2=ExchangeSources(cache,{1:ITEM},fetch=fetch)
            self.assertFalse(a2.refresh(NOW+timedelta(minutes=10)))
            self.assertEqual(financial_record(ITEM,NOW,a2)[0]["revenue"],1000)
            self.assertEqual(len(calls),limit)
    def test_wrong_action_date_not_adjusted(self):
        event=normalize_event({"symbol":"ABC","subject":"Dividend","an_dt":"18-Dec-2026 16:00:00"},NOW,"NSE")
        self.assertEqual(event["event_date_basis"],"ANNOUNCEMENT DATE ONLY")
        self.assertIsNone(normalize_event({"symbol":"ABC","subject":"Fraud"},NOW,"NSE"))
    def test_missing_finbert_conservative_rules(self):
        news=[{"title":"ABC profit rises","Published UTC":NOW.isoformat()}]
        with patch("mp_v41_research._finbert",return_value=None):
            v=news_assessment(news,NOW,"ABC","ABC")
            self.assertTrue(v["Available"]);self.assertGreater(v["Score"],5);self.assertLess(v["Confidence"],45)
            self.assertEqual(v["FinBERT Headlines"],0)
        with patch("mp_v41_research._finbert",return_value=lambda text,**kw:[{"label":"negative","score":.95}]):
            v=news_assessment(news,NOW,"ABC","ABC")
            self.assertTrue(v["Available"]);self.assertLess(v["Score"],5);self.assertEqual(v["FinBERT Headlines"],1)
    def test_replay_small_sample_with_uncertainty(self):
        r=replay_metrics([{"t1":True,"t2":False,"s1":False,"s2":False}])
        self.assertEqual(r["Replay T1 Hit %"],100);self.assertLess(r["Replay T1 95% CI Low"],50)
        self.assertEqual(r["Replay Status"],"LOW SAMPLE / EXPLORATORY")
        self.assertIsNone(replay_metrics([])["Replay T1 Hit %"])
    def test_conservative_same_bar_and_completed_history(self):
        f=pd.DataFrame({"Open":[100,100],"High":[120,120],"Low":[80,80],"Close":[101,101],"Volume":[1000,1000]},index=pd.date_range("2026-12-18",periods=2,tz=IST))
        self.assertEqual(outcome(f,{},110,90),"STOP")
        self.assertEqual(len(completed(f,"Swing",NOW)),1)
        self.assertEqual(replay(f,"Swing",NOW)["Replay Sample Size"],0)
    def test_replay_real_calculation_synthetic_series(self):
        # Synthetic fixture verifies mechanics only, not real market performance.
        idx=pd.bdate_range("2025-01-01",periods=400,tz=IST)
        c=100+np.arange(400)*.16+np.sin(np.arange(400)*.5)*1.6
        f=pd.DataFrame({"Open":np.roll(c,1),"High":np.maximum(c,np.roll(c,1))+.9,"Low":np.minimum(c,np.roll(c,1))-.9,"Close":c,"Volume":10000},index=idx)
        f.iloc[0]=[100,102,98,100,10000]
        r=replay(f,"Swing",NOW)
        self.assertGreater(r["Replay Signals"],0)
        self.assertGreater(r["Replay Sample Size"],0)
        self.assertLessEqual(r["Replay T2 Hit %"],r["Replay T1 Hit %"])
        with TemporaryDirectory() as d:
            cache=DiskCache(d)
            one=load_or_replay(cache,"api",ITEM,"Swing",f,NOW)
            with patch("mp_v42_replay.replay",side_effect=AssertionError("must reuse cache")):
                self.assertEqual(load_or_replay(cache,"api",ITEM,"Swing",f,NOW),one)
