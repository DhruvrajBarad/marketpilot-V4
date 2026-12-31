import unittest
from datetime import timedelta
from unittest.mock import patch
import pandas as pd
from mp_v43_stable import (SwingResearchRun,IntradayResearchRun,StablePostRun,expected_bar,finalized_bars,overlay,long_factors,ENGINE)
from mp_v4_auto_analysis import AutoAnalysisController
from mp_v4_session import TradingCalendar
from mp_v4_freshness import evaluate_tick
from mp_v4_oneclick import full_report
from mp_v4_trade_report import build_shortlist
from test_auto_analysis import Fake,NOW,tick,daily,research
from test_postmarket import CLOSED,factory as post_factory,intraday

CAL=TradingCalendar(library=False)
MASTER=pd.DataFrame([{"instrument_token":1,"exchange":"NSE","tradingsymbol":"ABC","name":"A"},{"instrument_token":2,"exchange":"BSE","tradingsymbol":"ABC","name":"A"}])
def hist(index,price=105):
    return pd.DataFrame({"Open":price,"High":price+1,"Low":price-1,"Close":price,"Volume":1000.},index=index)
def make_run(cls=SwingResearchRun,mode="Swing",time=NOW):
    return cls(Fake(),"key","access",MASTER,MASTER,mode,CAL,now_fn=lambda:time)
def ready(now=NOW):
    r=research(now)
    r["fundamental"]["value"]={**r["fundamental"]["value"],"Score":9,"Filing Published":"2026-10-15","Filing Facts Count":7}
    r["news"]["value"]={**r["news"]["value"],"Score":9,"Confidence":65,"Event Risk":"NO FLAG IN AVAILABLE EVIDENCE"}
    r["sector"]["value"]={**r["sector"]["value"],"Score":9,"Sector":"Tech"}
    return r

def tech(mode="Swing",now=NOW):
    when=pd.Timestamp(CAL.completed(now).day).tz_localize("Asia/Kolkata") if mode=="Swing" else expected_bar(CAL.session(now.date()),now,15)
    return {"Mode":mode,"Score":9.5,"Signal":"BUY SETUP","Price":105,"ATR":4,"Entry":105,"Entry Low":104,"Entry High":106,
        "Target 1":120,"Target 2":130,"Stop Loss 1":100,"Stop Loss 2":95,"Timeframe Confirmation":"ALIGNED",
        "Liquidity Status":"HISTORICAL TURNOVER OK / DEPTH NOT LIVE","Average Traded Value":1e8,
        "Level Status":"STRUCTURE SUPPORTS T1","Market Regime":"BULLISH","Long Trend":"BULLISH","Relative Momentum 6M %":5,
        "Candle time":when,"Previous Close":105,"Session Close Price":105,"Corporate Action Status":"NO RECENT ACTION IN SOURCE"}

def seeded(cls=SwingResearchRun,mode="Swing"):
    r=make_run(cls,mode)
    for t in r.tokens:
        r.tech[t]=tech(mode);r.research[t]=ready();r.history[t]={"day":NOW.date(),"daily":hist(daily(NOW,260).index,104),"intraday":pd.DataFrame()}
        r._publish(t,NOW)
    return r
def liquid_tick(age=0,price=105):
    return {**tick(NOW,age,price),"ohlc":{"open":105},"depth":{"buy":[{"price":price-.01,"quantity":100}],"sell":[{"price":price+.01,"quantity":100}]}}
class StableTests(unittest.TestCase):
    def test_completed_and_gap(self):
        s=CAL.session(NOW.date())
        now=s.start+timedelta(minutes=32)
        stamp=pd.Timestamp(s.start)
        live=hist(pd.date_range(stamp,stamp+pd.Timedelta(minutes=32),freq="min"))
        result=finalized_bars(pd.DataFrame(),live,s,now,15)
        self.assertEqual(list(result.index),[stamp+pd.Timedelta(minutes=15)])
        self.assertEqual(result.Volume.iloc[-1],15000)
        gap=live.drop(stamp+pd.Timedelta(minutes=18))
        self.assertTrue(finalized_bars(pd.DataFrame(),gap,s,now,15).empty)
        self.assertIsNone(expected_bar(s,s.start+timedelta(minutes=15,seconds=59),15))
        self.assertEqual(expected_bar(s,s.start+timedelta(minutes=16),15),stamp)
    def test_hist_wins_and_forming_excluded(self):
        s=CAL.session(NOW.date());start=pd.Timestamp(s.start)
        now=s.start+timedelta(minutes=32)
        old=hist(pd.date_range(start,start+pd.Timedelta(minutes=30),freq="15min"),111)
        live=hist(pd.date_range(start,start+pd.Timedelta(minutes=32),freq="min"))
        result=finalized_bars(old,live,s,now,15)
        self.assertEqual(len(result),2);self.assertEqual(result.Close.iloc[-1],111)
    def test_swing_score_and_levels_stay_frozen(self):
        r=seeded()
        r.manager.ticks[1]=liquid_tick(60)
        before=r.report().query("Token==1").iloc[0]
        self.assertEqual(before["Recommendation"],"STRONG BUY")
        self.assertEqual(before["Entry Status"],"LIVE ENTRY CONFIRMED")
        r.manager.ticks[1]=liquid_tick(0,price=108)
        after=r.report().query("Token==1").iloc[0]
        for k in ("Rank","Common Score /100","Entry","Target 1","Target 2","Stop Loss 1","Recommendation","Research scored at"):self.assertEqual(before[k],after[k])
        self.assertEqual(after["LTP"],108);self.assertEqual(after["Entry Status"],"PRICE OUTSIDE ENTRY ZONE")
        r.manager.ticks[1]=liquid_tick(61)
        stale=r.report().query("Token==1").iloc[0]
        self.assertEqual(stale.Rank,before.Rank);self.assertTrue(pd.isna(stale.LTP))
        self.assertEqual(stale["Entry Status"],"WAITING FOR FRESH TICK")
        inv=pd.DataFrame([{"Token":i,"Exchange":r.items[i]["Exchange"],"Symbol":"ABC","Constituent":"ABC","Mapping Status":"MAPPED"} for i in r.tokens])
        f=full_report(inv,r.report(),"Swing")
        short=build_shortlist(f,"Swing",NOW)
        row=short.query("Exchange=='NSE'").iloc[0]
        self.assertTrue(pd.isna(row.LTP));self.assertEqual(row["Buy Price"],105);self.assertEqual(row["LTP Type"],"UNAVAILABLE")
    def test_latch_and_renewal(self):
        r=seeded()
        r.manager.ticks[1]=liquid_tick(price=98)
        self.assertIn("STOP REGION",r.report().query("Token==1").iloc[0]["Risk Alert"])
        r.manager.ticks[1]=liquid_tick()
        self.assertEqual(r.report().query("Token==1").iloc[0]["Entry Status"],"RISK REVIEW / BLOCKED")
        r.research[1]["news"]["value"]={**r.research[1]["news"]["value"],"Score":8.9}
        revision=r.revision;r._publish(1,NOW);self.assertEqual(r.revision,revision)
    def test_intraday_needs_latest_five(self):
        r=seeded(IntradayResearchRun,"Intraday")
        r.manager.ticks[1]=liquid_tick()
        self.assertEqual(r.report().query("Token==1").iloc[0]["Entry Status"],"WAITING FOR 5m CONFIRMATION")
        r.entry5[1]=("BULLISH",expected_bar(CAL.session(NOW.date()),NOW,5))
        self.assertEqual(r.report().query("Token==1").iloc[0]["Entry Status"],"LIVE ENTRY CONFIRMED")
    def test_expired_research_becomes_partial(self):
        r=seeded();r.manager.ticks[1]=liquid_tick()
        r.research[1]["news"]["expires"]=NOW
        r._publish(1,NOW)
        row=r.report().query("Token==1").iloc[0]
        self.assertEqual(row["Recommendation"],"AVOID – DATA INCOMPLETE")
        self.assertEqual(row["Rank Status"],"PARTIAL / RESEARCH ONLY")
        self.assertTrue(pd.notna(row.Rank))
        self.assertEqual(row["Entry Status"],"NO BUY SETUP")
    def test_actual_swing_analysis_does_not_recompute_on_tick(self):
        r=make_run();r.history[1]={"day":NOW.date(),"daily":daily(NOW,260),"intraday":pd.DataFrame(),"factors":{"Relative Momentum 6M %":5}}
        r.research[1]=ready()
        r._technical_one(1)
        self.assertIn(1,r.tech);old=r.tech[1]
        self.assertEqual(old["Candle Finality"],"COMPLETED")
        r.manager.ticks[1]=liquid_tick(price=112)
        r._technical_one(1);self.assertIs(r.tech[1],old)
        self.assertIsNotNone(old["52W High"])
    def test_post_engine_and_controller(self):
        old=post_factory()
        r=StablePostRun(old.manager,"key","access",MASTER,MASTER,"Swing",CAL,now_fn=lambda:CLOSED,history_fn=old.history_fn)
        r.research[1]=ready(CLOSED);r._post_one(1)
        row=r.report().query("Token==1").iloc[0]
        self.assertEqual(row["LTP Type"],"LAST CLOSE")
        self.assertEqual(row["Feed Status"],"HISTORICAL")
        self.assertEqual(row["Research Engine"],ENGINE)
        c=AutoAnalysisController()
        with patch.object(SwingResearchRun,"start"),patch.object(IntradayResearchRun,"start"),patch.object(StablePostRun,"start"):
            for mode,post,cls in (("Swing",False,SwingResearchRun),("Intraday",False,IntradayResearchRun),("Swing",True,StablePostRun)):
                c.start(Fake(),"key","access",MASTER,MASTER,mode,CAL,post=post,now_fn=lambda:NOW)
                self.assertIsInstance(c.current(),cls)
            c.stop()

    def test_actual_intraday_research_ignores_forming_candle(self):
        r=make_run(IntradayResearchRun,"Intraday")
        session=CAL.session(NOW.date())
        f=intraday(session)
        five=intraday(session,5)
        # Simulate provider history with future bars; finalized_bars must exclude them.
        r.history[1]={"day":NOW.date(),"daily":daily(NOW,260),"intraday":f,"five":five}
        r.research[1]=ready()
        r.manager.tick_and_candles=lambda t:(r.manager.tick_snapshot(t),pd.DataFrame())
        r._technical_one(1)
        self.assertIn(1,r.tech)
        self.assertEqual(r.tech[1]["Candle time"],expected_bar(session,NOW,15))
        self.assertEqual(r.tech[1]["Candle Finality"],"COMPLETED")
        self.assertEqual(r.entry5[1][1],expected_bar(session,NOW,5))

    def test_missing_daily_retried(self):
        r=make_run()
        r.history_fn=lambda *a,**k:daily(NOW).iloc[:-1]
        with self.assertRaisesRegex(ValueError,"Latest completed daily"):r._daily(1,NOW)

    def test_session_sector_coverage_applied_once(self):
        master=pd.DataFrame([{"instrument_token":i,"exchange":"NSE","tradingsymbol":str(i),"name":str(i)} for i in range(1,9)])
        r=IntradayResearchRun(Fake(),"key","access",master,master,"Intraday",CAL,now_fn=lambda:NOW)
        for t in r.tokens:
            r.tech[t]={**tech("Intraday"),"Session Return %":2.0 if t<=5 else -1.0}
            r.research[t]=ready()
            r.research[t]["sector"]["value"]={**r.research[t]["sector"]["value"],"Sector":"Tech" if t<=5 else "Other"}
            r._publish(t,NOW)
        r._refresh_sectors(NOW)
        self.assertEqual(r.tech[1]["Sector Peer Coverage"],5)
        self.assertNotIn("Sector Peer Coverage",r.tech[8])
        revision=r.revision;r._refresh_sectors(NOW);self.assertEqual(r.revision,revision)
