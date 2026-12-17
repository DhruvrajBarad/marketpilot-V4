import unittest
import pandas as pd
from mp_v4_quality import tick_ages, news_metadata
class QualityTests(unittest.TestCase):
    def test_stale_tick(self):
        now=pd.Timestamp("2026-12-16 10:00:00",tz="Asia/Kolkata")
        tick={"received_at":now.isoformat(),"exchange_timestamp":(now-pd.Timedelta(hours=16)).isoformat()}
        self.assertEqual(tick_ages(tick,now)["Exchange Age (s)"],57600)
    def test_missing(self):
        self.assertIsNone(tick_ages({},pd.Timestamp.now(tz="UTC"))["Feed Latency (s)"])
    def test_news(self):
        r=news_metadata({"published":"Wed, 16 Dec 2026 05:00:00 GMT","source":"Example"},"https://example.com")
        self.assertEqual(r["Published UTC"],"2026-12-16T05:00:00+00:00")
        self.assertIn("not independently verified",r["Source Status"])
    def test_invalid_date(self):
        self.assertIsNone(news_metadata({"published":"invalid"})["Published UTC"])
