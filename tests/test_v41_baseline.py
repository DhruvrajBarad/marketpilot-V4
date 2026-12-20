import tempfile, unittest
from datetime import datetime
import pandas as pd
from mp_v4_disk_cache import DiskCache
from mp_v4_freshness import IST
from mp_v41_technical_baseline import technical_records,cached_baseline

class TechnicalBaselineTests(unittest.TestCase):
    def test_no_cache_no_result(self):
        with tempfile.TemporaryDirectory() as d:
            result=cached_baseline(DiskCache(d),"test","Swing")
            self.assertEqual(result["series"],0)
            self.assertEqual(result["metrics"]["Historical Sample Size"],0)
            self.assertIsNone(result["metrics"]["Historical T1 Hit %"])
    def test_too_short_no_signal(self):
        idx=pd.date_range("2026-01-01",periods=10,tz=IST)
        f=pd.DataFrame({"Open":100,"High":101,"Low":99,"Close":100},index=idx)
        self.assertEqual(technical_records(f,"NSE:TEST","Swing",idx[-1]),[])
