import unittest
from datetime import datetime,timedelta
from zoneinfo import ZoneInfo
from io import BytesIO
from types import SimpleNamespace
import pandas as pd
from mp_v4_trade_report import levels,build_shortlist,historical_shortlist,make_excel,SHORTLIST_COLUMNS
from mp_v4_oneclick import OneClickReport,full_report
from test_auto_analysis import run_factory, daily, research, NOW

def row(mode="Swing",exchange="NSE",rec="STRONG BUY",age=0,rank=1,**updates):
    time=NOW-timedelta(seconds=age)
    result={"Mode":mode,"Feed Status":"LIVE","Analysis Status":"COMPLETE","Rank":rank,
            "Recommendation":rec,"Symbol":"ABC","Exchange":exchange,"LTP":100,"Common Score /100":85,
            "Last Tick Time":time,"Last Trade Time":time,"Receive Time":time,"ATR":2,"Daily Confirmation":"BULLISH",
            **levels(100,2,99,mode)}
    result.update(updates);return result

class TradeTests(unittest.TestCase):
    def test_selected_mode_changes_levels(self):
        intr=levels(100,2,99,"Intraday"); swing=levels(100,2,99,"Swing")
        self.assertEqual((intr["Stop Loss 1"],intr["Stop Loss 2"],intr["Target 1"],intr["Target 2"]),(98,97,106,109))
        self.assertEqual((swing["Stop Loss 1"],swing["Stop Loss 2"],swing["Target 1"],swing["Target 2"]),(97,96,108,112))
        self.assertEqual(intr["Risk Reward"],2)
        self.assertEqual(swing["Risk Reward"],2)
    def test_support_buffer_and_wider_stop(self):
        p=levels(100,3,80,"Swing")
        self.assertLess(p["Stop Loss 2"],80)
        self.assertLess(p["Stop Loss 2"],p["Stop Loss 1"])
        self.assertEqual(p["Risk Reward"],2)
    def test_missing_or_invalid_levels(self):
        for args in ((0,2,1,"Swing"),(100,0,99,"Swing"),(100,float("nan"),99,"Swing"),(1,2,.5,"Swing"),(100,.0001,100,"Intraday"),(100,2,99,"Other")):
            self.assertEqual(levels(*args),{})
    def test_filter_only_exact_actions_and_correct_mode(self):
        frame=pd.DataFrame([row(),row(exchange="BSE",rec="BUY WATCH",rank=2),row(rec="HOLD"),row(rec="AVOID"),
                            row(rec="EXIT REVIEW"),row(rec="BUY WATCH – DATA INCOMPLETE"),
                            row(mode="Intraday"),row(rec="BUY WATCH",rank=None),
                            row(**{"Feed Status":"STALE"}),row(**{"Analysis Status":"PENDING"})])
        report=build_shortlist(frame,"Swing",NOW)
        self.assertEqual(report.Exchange.tolist(),["NSE","BSE"])
        self.assertEqual(report.Recommendation.tolist(),["STRONG BUY","BUY WATCH"])
        self.assertEqual(report.columns.tolist(),SHORTLIST_COLUMNS)
        self.assertTrue(report.Mode.eq("Swing").all())
        self.assertEqual(report.iloc[1]["Plan Status"],"WATCH — confirmation pending")
        self.assertEqual(report.iloc[0]["R:R T2"],3)
        self.assertEqual(len(build_shortlist(frame,"Intraday",NOW)),1)
    def test_inclusive_sixty_seconds_and_missing_time(self):
        base=[row(age=60),row(age=61),row(**{"Last Trade Time":None}),row(age=-6)]
        self.assertEqual(len(build_shortlist(pd.DataFrame(base),"Swing",NOW)),1)
    def test_plan_flags_moved_and_invalid_levels(self):
        for price,prefix in ((104,"PRICE MOVED"),(99,"PRICE MOVED"),(96,"STOP REGION"),(108,"TARGET REGION")):
            r=build_shortlist(pd.DataFrame([row(LTP=price)]),"Swing",NOW).iloc[0]
            self.assertTrue(r["Plan Status"].startswith(prefix),r["Plan Status"])
        r=build_shortlist(pd.DataFrame([row(**{"Stop Loss 2":-1})]),"Swing",NOW).iloc[0]
        self.assertTrue(pd.isna(r["Buy Price"]))
        self.assertTrue(r["Plan Status"].startswith("LEVELS UNAVAILABLE"))
    def test_historical_label_preserves_original_trade_and_report_time(self):
        live=build_shortlist(pd.DataFrame([row()]),"Swing",NOW)
        past=historical_shortlist(live)
        self.assertEqual(past.iloc[0]["LTP Type"],"LAST VALIDATED")
        self.assertEqual(past.iloc[0]["Report IST"],live.iloc[0]["Report IST"])
        self.assertEqual(past.iloc[0]["Last Trade IST"],live.iloc[0]["Last Trade IST"])
        self.assertEqual(live.iloc[0]["LTP Type"],"LIVE")
    def test_no_snapshot_fallback_during_connected_pending(self):
        clock=SimpleNamespace(open=True)
        m=SimpleNamespace(state="CONNECTED");m.snapshot=lambda:(m.state,"",{},[])
        run=SimpleNamespace(api_key="key",access="token",mode="Swing",now=lambda:NOW,open=lambda now:clock.open)
        controller=SimpleNamespace(current=lambda:run)
        service=OneClickReport(m,controller)
        live=pd.DataFrame([row()])
        pending=pd.DataFrame([row(rank=None,**{"Feed Status":"NO TICK"})])
        get=lambda frame:service.shortlist("key","token","Swing",frame,run)
        self.assertEqual(len(get(live)),1)
        self.assertTrue(get(pending).empty)
        clock.open=False
        self.assertEqual(get(pending).iloc[0]["LTP Type"],"LAST VALIDATED")
        self.assertTrue(service.shortlist("key","other","Swing",pending,run).empty)
        self.assertTrue(service.shortlist("key","token","Intraday",pending,run).empty)
        clock.open=True
        self.assertTrue(get(pd.DataFrame([row(rec="HOLD")])).empty)
        m.state="DISCONNECTED"
        self.assertTrue(get(pending).empty)
    def test_selection_gates_entire_report(self):
        r=SimpleNamespace(api_key="key",access="token",mode="Swing")
        svc=OneClickReport(None,SimpleNamespace(current=lambda:r)); svc.universe=object()
        self.assertIsNone(svc.current("key","token",mode="Intraday")[0])
        inv=pd.DataFrame({"Token":pd.Series([1,None],dtype="Int64"),"Symbol":["A","B"],"Exchange":["NSE","BSE"],"Constituent":["A","B"],"Mapping Status":["MAPPED","MAPPING_ERROR"]})
        frame=full_report(inv,pd.DataFrame(),"Intraday")
        self.assertTrue(frame.Mode.eq("Intraday").all())
    def test_excel_two_sheets_and_shortlist_subset(self):
        frame=pd.DataFrame([row(),row(rec="HOLD",rank=2)])
        short=build_shortlist(frame,"Swing",NOW)
        with pd.ExcelFile(BytesIO(make_excel(frame,short))) as workbook:
            self.assertEqual(workbook.sheet_names,["V4 Master Report","Buy Shortlist"])
            self.assertEqual(len(pd.read_excel(workbook,sheet_name=0)),2)
            result=pd.read_excel(workbook,sheet_name=1)
            self.assertEqual(len(result),1)
            self.assertEqual(result.iloc[0].Recommendation,"STRONG BUY")
    def test_real_technical_pipeline_propagates_plan(self):
        r=run_factory()
        r.history[1]={"day":NOW.date(),"daily":daily(),"intraday":pd.DataFrame()}
        r.research[1]=research()
        r._technical_one(1)
        result=r.report().loc[lambda f:f.Token.eq(1)].iloc[0]
        self.assertTrue(0<result["Stop Loss 2"]<result["Stop Loss 1"]<result["Entry"]<result["Target 1"]<result["Target 2"])
        self.assertGreater(result["ATR"],0)

if __name__=="__main__":unittest.main()
