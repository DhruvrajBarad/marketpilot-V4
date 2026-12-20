import unittest
from datetime import datetime, timedelta, date, time
from tempfile import TemporaryDirectory
from unittest.mock import patch
import pandas as pd
import numpy as np
from mp_v4_session import TradingCalendar, IST
from mp_v4_postmarket import PostMarketRun, completed_bars, complete_session
from mp_v4_disk_cache import DiskCache
from mp_v4_auto_analysis import AutoAnalysisController, AutoAnalysisRun
from mp_v4_oneclick import OneClickReport, full_report
from mp_v4_trade_report import build_shortlist, levels
from test_auto_analysis import daily, research, Fake
from test_oneclick import Manager,master,NSE,BSE
CLOSED=datetime(2026,12,18,16,0,tzinfo=IST)
CAL=TradingCalendar(library=False)

def intraday(session,minutes=15):
    idx=pd.DatetimeIndex([pd.Timestamp(d).tz_localize(IST)+pd.Timedelta(hours=9,minutes=15+minutes*n)
                         for d in pd.bdate_range(end=str(session.day),periods=4) for n in range(375//minutes)])
    c=80+np.arange(len(idx))*.2+np.sin(np.arange(len(idx))/3)*.8
    return pd.DataFrame({"Open":c-.2,"High":c+1,"Low":c-1,"Close":c,"Volume":10000+np.arange(len(idx))*10},index=idx)

def factory(mode="Swing",cache=None,now=CLOSED,calls=None):
    m=pd.DataFrame([{"instrument_token":1,"exchange":"NSE","tradingsymbol":"ABC","name":"ABC"}])
    def fetch(a,b,t,days,interval):
        if calls is not None:calls.append(interval)
        return daily(CLOSED+timedelta(days=1)) if interval=="day" else intraday(CAL.completed(CLOSED),5 if interval=="5minute" else 15)
    r=PostMarketRun(Fake(),"key","access",m,m,mode,CAL,now_fn=lambda:now,history_fn=fetch,cache=cache)
    r.research[1]=research(now)
    return r

class PostTests(unittest.TestCase):
    def test_calendar_before_open_after_close_weekend(self):
        self.assertEqual(CAL.completed(CLOSED.replace(hour=8)).day,date(2026,12,17))
        self.assertTrue(CAL(CLOSED.replace(hour=11)))
        self.assertFalse(CAL(CLOSED.replace(hour=15,minute=30)))
        self.assertEqual(CAL.completed(CLOSED).day,CLOSED.date())
        self.assertEqual(CAL.completed(CLOSED+timedelta(days=2)).day,CLOSED.date())
    def test_calendar_holiday_and_special_override(self):
        day=CLOSED.date()
        holiday=TradingCalendar(holidays={day:"Holiday"},library=False)
        self.assertFalse(holiday(CLOSED.replace(hour=11)))
        self.assertEqual(holiday.completed(CLOSED).day,date(2026,12,17))
        special=TradingCalendar({day:("OPEN",time(17),time(18))},holidays={day:"Muhurat"},library=False)
        self.assertTrue(special(CLOSED.replace(hour=17,minute=30)))
        self.assertEqual(special.completed(CLOSED.replace(hour=19)).day,day)
    def test_completed_bars_never_take_future_or_missing_day(self):
        session=CAL.completed(CLOSED); raw=daily(CLOSED+timedelta(days=1))
        future=raw.iloc[[-1]].copy();future.index=[pd.Timestamp(session.day)+pd.Timedelta(days=1)];future.index=future.index.tz_localize(IST)
        f=completed_bars(pd.concat([raw,future]),session,"day")
        self.assertTrue(complete_session(f,session,"day"))
        self.assertFalse(complete_session(f.iloc[:-1],session,"day"))
        self.assertEqual(f.index[-1].date(),session.day)
    def test_intraday_requires_final_completed_bar(self):
        s=CAL.completed(CLOSED);f=intraday(s)
        self.assertTrue(complete_session(completed_bars(f,s,"15minute"),s,"15minute"))
        self.assertFalse(complete_session(completed_bars(f.iloc[:-1],s,"15minute"),s,"15minute"))
    def test_real_post_engine_without_ticks_both_modes(self):
        for mode in ("Swing","Intraday"):
            r=factory(mode);r._post_one(1)
            row=r.report().iloc[0]
            self.assertEqual(row["Feed Status"],"HISTORICAL")
            self.assertEqual(row["Trading Date"],"2026-12-18")
            self.assertEqual(row["Analysis Status"],"COMPLETE")
            self.assertEqual(row.Rank,1)
            self.assertTrue(0<row["Stop Loss 2"]<row["Stop Loss 1"]<row["Entry"])
            self.assertNotIn("Last Trade Time",row)
            self.assertEqual(row["Last Candle Time"].hour,0 if mode=="Swing" else 15)
            self.assertEqual(row.Mode,mode)
    def test_price_cache_read_after_restart_and_mode_reuse(self):
        with TemporaryDirectory() as tmp:
            calls=[];r=factory("Intraday",DiskCache(tmp),calls=calls);r._post_one(1)
            self.assertEqual(calls,["day","15minute","5minute"])
            r=factory("Intraday",DiskCache(tmp),calls=calls);r._post_one(1)
            self.assertEqual(calls,["day","15minute","5minute"])
            r=factory("Swing",DiskCache(tmp),calls=calls);r._post_one(1)
            self.assertEqual(calls,["day","15minute","5minute"])
    def test_missing_session_not_ranked(self):
        r=factory();r.history_fn=lambda *args,**kwargs:daily(CLOSED)
        with self.assertRaises(ValueError):r._post_one(1)
        self.assertTrue(r.report().Rank.isna().all())
    def test_post_shortlist_distinct_and_live_gate(self):
        r=factory();r._post_one(1)
        frame=r.report();frame["Recommendation"]="STRONG BUY"
        inv=pd.DataFrame([{"Token":1,"Exchange":"NSE","Symbol":"ABC","Constituent":"ABC","Mapping Status":"MAPPED"}])
        post=full_report(inv,frame,"Swing",post=True)
        self.assertEqual(post.Rank.iloc[0],1)
        self.assertEqual(len(build_shortlist(post,"Swing",CLOSED,post=True)),1)
        self.assertEqual(build_shortlist(post,"Swing",CLOSED,post=True).iloc[0]["LTP Type"],"LAST CLOSE")
        self.assertTrue(build_shortlist(post,"Swing",CLOSED).empty)
        self.assertTrue(full_report(inv,frame,"Swing").Rank.isna().all())
    def test_report_checkpoint_persists_and_is_scoped(self):
        with TemporaryDirectory() as tmp:
            cache=DiskCache(tmp)
            f=pd.DataFrame({"Rank":[1],"Symbol":["ABC"],"Report Type":["POST MARKET"]})
            s=pd.DataFrame({"Symbol":["ABC"],"LTP Type":["LAST CLOSE"]})
            self.assertTrue(cache.save_report("key","Swing",f,s))
            self.assertEqual(DiskCache(tmp).read_report("key","Swing")[0].Symbol.tolist(),["ABC"])
            self.assertIsNone(cache.read_report("other","Swing"));self.assertIsNone(cache.read_report("key","Intraday"))
    def test_generate_closed_no_socket_and_auto_phase_switch(self):
        m=Manager();c=AutoAnalysisController();now=[CLOSED]
        svc=OneClickReport(m,c,now_fn=lambda:now[0])
        with patch.object(PostMarketRun,"start"),patch.object(AutoAnalysisRun,"start"):
            svc.generate("key","token","Swing",lambda a,b:master(),lambda:NSE,lambda:(BSE,"test"),lambda:CAL)
            self.assertEqual(m.starts,0);self.assertTrue(c.current().is_post)
            old=c.current()
            now[0]=CLOSED+timedelta(days=3);now[0]=now[0].replace(hour=10)
            svc.current("key","token")
            self.assertEqual(m.starts,1);self.assertTrue(old.stop_event.is_set());self.assertFalse(getattr(c.current(),"is_post",False))
            now[0]=now[0].replace(hour=16)
            svc.current("key","token")
            self.assertEqual(m.state,"DISCONNECTED");self.assertTrue(c.current().is_post)
            svc.stop()
    def test_post_research_gate_does_not_need_tick(self):
        r=factory()
        self.assertTrue(r._research_ready(True,CLOSED,{}))
        self.assertFalse(r._research_ready(False,CLOSED,{}))
if __name__=="__main__":unittest.main()
