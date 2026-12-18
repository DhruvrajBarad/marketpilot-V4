import ast
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from mp_v4_freshness import evaluate_tick, candle_matches_fresh_trade
from kite_live import LiveTickerManager

IST = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026,12,18,11,1,45,tzinfo=IST)
def make_tick(age, trade_age=None, receive_age=None, now=NOW):
    return {"last_price":100.0,"received_at":now-timedelta(seconds=age if receive_age is None else receive_age),
            "exchange_timestamp":now-timedelta(seconds=age),
            "last_trade_time":now-timedelta(seconds=age if trade_age is None else trade_age),
            "volume_traded":1000}
class FreshnessTests(unittest.TestCase):
    def test_inclusive_60_second_limit(self):
        for age in (0,30,59,60):
            with self.subTest(age=age):
                status=evaluate_tick(make_tick(age),NOW)
                self.assertTrue(status["quote_fresh"])
                self.assertTrue(status["trade_fresh"])
        self.assertFalse(evaluate_tick(make_tick(61),NOW)["quote_fresh"])
    def test_valid_prior_minute_candle(self):
        tick=make_tick(55)
        candle=tick["last_trade_time"].replace(second=0,microsecond=0)
        self.assertGreater((NOW-candle).total_seconds(),60)
        self.assertTrue(candle_matches_fresh_trade(candle,tick,NOW))
        self.assertFalse(candle_matches_fresh_trade(candle-timedelta(minutes=1),tick,NOW))
    def test_old_trade_not_false_no_tick(self):
        quality=evaluate_tick(make_tick(3,trade_age=90),NOW)
        self.assertTrue(quality["quote_fresh"])
        self.assertFalse(quality["trade_fresh"])
        self.assertEqual(quality["status"],"FRESH QUOTE / OLD OR MISSING TRADE")
    def test_missing_trade_not_fabricated(self):
        tick=make_tick(3);tick.pop("last_trade_time")
        self.assertTrue(evaluate_tick(tick,NOW)["quote_fresh"])
        self.assertFalse(evaluate_tick(tick,NOW)["trade_fresh"])
    def test_stale_even_when_received_now(self):
        self.assertFalse(evaluate_tick(make_tick(16*3600,receive_age=0),NOW)["quote_fresh"])
    def test_closed_and_bad_price(self):
        self.assertFalse(evaluate_tick(make_tick(5),NOW,False)["quote_fresh"])
        tick=make_tick(5);tick["last_price"]=float("inf")
        self.assertFalse(evaluate_tick(tick,NOW)["quote_fresh"])
    def test_manager_uses_trade_time_and_quote_validation(self):
        now=datetime.now(IST)
        mgr=LiveTickerManager()
        tick=make_tick(45,now=now)
        mgr._update_one_minute_candle(1,tick)
        self.assertEqual(mgr.candle_count(1),1)
        self.assertTrue(candle_matches_fresh_trade(mgr.candle_snapshot(1).index[-1],tick,now))
        mgr._update_one_minute_candle(2,make_tick(2,trade_age=85,now=now))
        self.assertEqual(mgr.candle_count(2),0)
        mgr._update_one_minute_candle(3,make_tick(100,trade_age=3,now=now))
        self.assertEqual(mgr.candle_count(3),0)
    def test_inactive_pages_and_no_health_monitor(self):
        src=Path("app.py").read_text()
        tree=ast.parse(src)
        self.assertNotIn("st.tabs(",src)
        self.assertNotIn("from mp_v4_health",src)
        self.assertNotIn("_background_monitor(",src)
        self.assertNotIn("health-monitor:",Path("docker-compose.yml").read_text())
        pages=[n for n in tree.body if isinstance(n,ast.If) and isinstance(n.test,ast.Compare) and isinstance(n.test.left,ast.Name) and n.test.left.id=="active_page"]
        self.assertEqual(len(pages),10)
        self.assertIn('st.checkbox("Automatic Common Score ranking (slower)", value=False',src)
        self.assertIn('st.checkbox("Show selected stock chart / AI", value=False',src)
if __name__=="__main__":unittest.main()
