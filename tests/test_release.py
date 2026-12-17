import ast
import os
import tempfile
import time
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
from zoneinfo import ZoneInfo
import pandas as pd
from mp_v4_quality import corroboration, utc_now, news_metadata, tick_ages
from mp_v4_market import resolve_instrument
from mp_v4_evidence import provider_dates, compare_article_metadata, valid_source_url, filing_rows
from mp_v4_health import read_status, write_status, probe
from kite_live import normalize_sdk_timestamp, fetch_historical_candles, LiveTickerManager

class ReleaseTests(unittest.TestCase):
    def test_corroboration_import_and_use(self):
        result = corroboration([{"title":"Test report", "Publisher Domain":"example.com", "Published UTC":"2025-01-01"}])
        self.assertEqual(result[0]["Matching headline publishers"],1)
    def test_import_order(self):
        tree = ast.parse(Path("app.py").read_text())
        helper = next(n.lineno for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_cached_kite_history")
        history = next(n.lineno for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="get_history")
        self.assertLess(helper, history)
        self.assertNotIn("from quality import",Path("app.py").read_text())
    def test_master_resolution(self):
        master = pd.DataFrame([{"exchange":"NSE","tradingsymbol":"NIFTY 50","segment":"INDICES","instrument_token":1,"exchange_token":1},
                               {"exchange":"BSE","tradingsymbol":"TEST","segment":"BSE","instrument_token":2,"exchange_token":500123}])
        self.assertEqual(resolve_instrument(master,"^NSEI"),(1,"MAPPED"))
        self.assertEqual(resolve_instrument(master,"500123.BO"),(2,"MAPPED"))
        self.assertEqual(resolve_instrument(master,"^UNKNOWN",{"^UNKNOWN":"NSE:NIFTY 50"}),(1,"MAPPED"))
        self.assertIsNone(resolve_instrument(master,"^UNKNOWN")[0])
    def test_ambiguous(self):
        master=pd.DataFrame([{"exchange":"NSE","tradingsymbol":"X","instrument_token":1},{"exchange":"NSE","tradingsymbol":"X","instrument_token":2}])
        self.assertEqual(resolve_instrument(master,"X.NS"),(None,"AMBIGUOUS_MAPPING"))
    @unittest.skipUnless(hasattr(time,"tzset"),"requires POSIX timezone")
    def test_sdk_naive_timestamp_utc_server(self):
        prior=os.environ.get("TZ")
        try:
            os.environ["TZ"]="UTC";time.tzset()
            stamp=datetime.fromtimestamp(1765780200)
            expected=datetime.fromtimestamp(1765780200,ZoneInfo("Asia/Kolkata"))
            self.assertEqual(normalize_sdk_timestamp(stamp),expected)
        finally:
            if prior is None:os.environ.pop("TZ",None)
            else:os.environ["TZ"]=prior
            time.tzset()
    def test_stale_candle_rejected(self):
        mgr=LiveTickerManager()
        stamp=datetime.now(ZoneInfo("Asia/Kolkata"))-timedelta(hours=16)
        mgr._update_one_minute_candle(1,{"last_trade_time":stamp,"last_price":10})
        self.assertTrue(mgr.candle_snapshot(1).empty)
    def test_chunked_history(self):
        calls=[]
        class Mock:
            def historical_data(self, token, start,end, interval, **kw):
                calls.append((start,end))
                return [{"date":start,"open":10,"high":11,"low":9,"close":10,"volume":100}]
        with patch("kite_live.make_kite",return_value=Mock()),patch("kite_live.time.sleep"):
            frame=fetch_historical_candles("a","b",1,days=730,interval="day")
        self.assertEqual(len(calls),2)
        self.assertEqual(len(frame),2)
        self.assertEqual(str(frame.index.tz),"Asia/Kolkata")
    def test_source_timestamp_not_fabricated(self):
        data=provider_dates({"Retrieved UTC":"2025-01-02","mostRecentQuarter":1735689600},{"Retrieved UTC":"2025-01-03"})
        self.assertIsNone(data["Provider update timestamp"])
        self.assertEqual(data["Statements retrieved UTC"],"2025-01-03")
    def test_article_metadata(self):
        result=compare_article_metadata('<meta property="og:title" content="Company reports earnings"><meta property="article:published_time" content="2025-01-01T10:00:00+05:30">',"Company reports earnings")
        self.assertEqual(result["Article evidence"],"METADATA MATCH")
        self.assertEqual(result["Fact verification"],"NOT ESTABLISHED")
        self.assertFalse(valid_source_url("https://www.nseindia.com@127.0.0.1/"))
        self.assertFalse(valid_source_url("https://www.nseindia.com.evil.example/"))
    def test_filing_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"filings.csv"
            p.write_text("ticker,period,published_at,source_url\nABC.NS,2025-01-01,2025-01-02T10:00:00+05:30,https://www.nseindia.com/example\n")
            self.assertIn("NOT INDEPENDENTLY VERIFIED",filing_rows(p,"ABC.NS")[0]["Evidence status"])
            self.assertEqual(filing_rows(p,"XYZ.NS"),[])
    def test_monitor_health(self):
        class Mock:
            def profile(self):return {"secret":"not recorded"}
        status=probe("a",lambda k:{"access_token":"secret"},lambda a,b:Mock())
        self.assertEqual(status["status"],"OK")
        self.assertNotIn("secret",str(status))
        self.assertEqual(probe("a",lambda k:{})["status"],"LOGIN_REQUIRED")
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"health.json";write_status(status,p)
            self.assertEqual(read_status(p)["status"],"OK")
            self.assertEqual(read_status(p,datetime.now(timezone.utc)+timedelta(minutes=5))["status"],"MONITOR_STALE")
    def test_rank_nullable(self):
        frame = pd.DataFrame({"Common Score /100":[80,None,65]})
        valid=frame["Common Score /100"].notna()
        frame["Rank"]=pd.Series(pd.NA,index=frame.index,dtype="Int64")
        frame.loc[valid,"Rank"]=range(1,int(valid.sum())+1)
        self.assertTrue(pd.isna(frame["Rank"].iloc[1]))

if __name__ == "__main__": unittest.main()
