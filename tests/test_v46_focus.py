"""Regression coverage for the report-first V4.6 workflow (no external credentials)."""
import importlib.util
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock,patch
import pandas as pd
from mp_v4_auto_analysis import AutoAnalysisController
from mp_v4_disk_cache import DiskCache
from mp_v4_oneclick import OneClickReport,full_report
from mp_v4_trade_report import build_shortlist
from mp_v44_news_journal import NewsJournal
from mp_v43_stable import StableMixin
from test_v43_stable import seeded,liquid_tick,CAL,MASTER
from test_v44_upgrade import event
from test_auto_analysis import NOW

def frame_for(run):
    inv=pd.DataFrame([{"Exchange":it["Exchange"],"Symbol":it["Symbol"],"Constituent":it["Symbol"],
                       "Token":t,"Mapping Status":"MAPPED"} for t,it in run.items.items()])
    return inv,full_report(inv,run.report(),run.mode)

class FakeUI:
    """Minimal Streamlit spy: assert actual rendering paths, without a browser."""
    def __init__(self):
        self.session_state={};self.tables=[];self.downloads=[];self.column_config=SimpleNamespace(NumberColumn=lambda *a,**k:None,TextColumn=lambda *a,**k:None)
    def __enter__(self):return self
    def __exit__(self,*a):return False
    def columns(self,n):return [self]*(n if isinstance(n,int) else len(n))
    def selectbox(self,label,options,**kw):return options[0]
    def text_input(self,*a,**kw):return ""
    def radio(self,label,options,**kw):return options[0]
    def checkbox(self,*a,**kw):return False
    def button(self,*a,**kw):return False
    def expander(self,*a,**kw):return self
    def dataframe(self,frame,**kw):self.tables.append(frame)
    def download_button(self,*a,**kw):self.downloads.append(a)
    def __getattr__(self,name):
        if name in {"caption","metric","progress","warning","info","error","subheader","write","markdown"}:return lambda *a,**kw:None
        raise AttributeError(name)

class FocusTests(TestCase):
    def test_core_render_only_two_tables_and_no_eager_export(self):
        run=seeded();run.manager.ticks[1]=liquid_tick()
        run._register_urgent(1,event(),NOW,True)
        inv,frame=frame_for(run)
        service=SimpleNamespace(controller=SimpleNamespace(current=lambda:run),transition_error=None,config=None,manager=run.manager,
                                current=lambda *a,**k:(run,frame,{},NOW),
                                shortlist=lambda *a,**k:build_shortlist(frame,run.mode,NOW))
        ui=FakeUI()
        spec=importlib.util.spec_from_file_location("focus_test_ui",Path(__file__).resolve().parents[1]/"mp_v4_auto_ui.py")
        mod=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,{"streamlit":ui}):
            spec.loader.exec_module(mod)
            with patch.object(run,"alert_table",side_effect=AssertionError("separate news table")),patch.object(run.news_journal,"read",side_effect=AssertionError("archive query")),patch.object(mod,"make_excel",side_effect=AssertionError("eager Excel")),patch.object(pd.DataFrame,"to_csv",side_effect=AssertionError("eager CSV")):
                mod.render_master_report(service,run.api_key,run.access,run.mode)
        self.assertEqual(len(ui.tables),2)
        self.assertEqual(ui.downloads,[])
        self.assertIn("News /10",ui.tables[0].columns)
        alert=ui.tables[0].query("Exchange=='NSE'").iloc[0]
        self.assertIn("NEWS",alert["Risk Alert"])
        self.assertEqual(alert["Recommendation"],"HOLD — NEWS REVIEW")
        self.assertFalse(ui.tables[1].Exchange.eq("NSE").any())

    def test_checkpoint_queued_then_background_written(self):
        run=seeded();run.manager.ticks[1]=liquid_tick()
        inv,frame=frame_for(run)
        cache=Mock();cache.save_report.return_value=True
        service=OneClickReport(run.manager,SimpleNamespace(current=lambda:run),cache,auto_transition=True)
        service.universe=SimpleNamespace(inventory=inv)
        shortlist=service.shortlist(run.api_key,run.access,run.mode,frame,run)
        self.assertFalse(shortlist.empty)
        cache.save_report.assert_not_called()
        self.assertIsNotNone(service.pending_snapshot)
        service._checkpoint_background()
        cache.save_report.assert_called_once()
        self.assertIsNone(service.pending_snapshot)
        service._checkpoint_background()
        cache.save_report.assert_called_once()

    def test_render_metrics_never_queries_archive(self):
        run=seeded();run.signal_archive=Mock()
        run.signal_archive.metrics.side_effect=AssertionError("synchronous DB query")
        run.report()
        run.signal_archive.metrics.assert_not_called()

    def test_optional_companion_not_started_by_default(self):
        run=seeded()
        with patch.dict(os.environ,{"MP_COMPANION_NEWS_RESEARCH":"0"}),patch("mp_v44_events.Thread") as thread:
            run._start_events()
        names=[c.kwargs["name"] for c in thread.call_args_list]
        self.assertEqual(names,["MarketPilot-urgent-news","MarketPilot-market-rss"])
        with patch.dict(os.environ,{"MP_COMPANION_NEWS_RESEARCH":"1"}),patch("mp_v44_events.Thread") as thread:
            run._start_events()
        self.assertIn("MarketPilot-urgent-research",[c.kwargs["name"] for c in thread.call_args_list])

    def test_failed_urgent_news_backoff_keeps_risk(self):
        run=seeded();run.manager.ticks[1]=liquid_tick()
        run._register_urgent(1,event(),NOW,True)
        eid=run.urgent_alerts[1]["id"]
        run._urgent_news_done(1,eid,NOW,{"Available":False,"Score":None})
        self.assertTrue(run.urgent_alerts[1]["pending"])
        self.assertGreater(run.urgent_news_retry[1],NOW)
        self.assertNotEqual(run._select_research(NOW,run.manager.ticks),(1,"news"))
        self.assertEqual(run.report().query("Token==1").iloc[0]["Entry Status"],"NEWS RISK REVIEW / BLOCKED")

    def test_mode_switch_carries_active_in_memory_news(self):
        controller=AutoAnalysisController();source=seeded()
        with patch.object(StableMixin,"start"):
            controller.start(source.manager,source.api_key,source.access,MASTER,MASTER,"Swing",CAL,now_fn=lambda:NOW)
            before=controller.current();before._register_urgent(1,event(),NOW,True)
            controller.start(source.manager,source.api_key,source.access,MASTER,MASTER,"Intraday",CAL,now_fn=lambda:NOW)
            new=controller.current()
        self.assertTrue(before.stop_event.is_set())
        self.assertTrue(new.urgent_alerts[1]["pending"])
        self.assertEqual(new.urgent_alerts[1]["id"],before.urgent_alerts[1]["id"])

    def test_news_archive_skips_only_committed_duplicates(self):
        with TemporaryDirectory() as temp:
            cache=DiskCache(temp);journal=NewsJournal(cache,"key",NOW)
            row=event();journal.record("NSE official",[row],NOW)
            with patch.object(journal,"_db",side_effect=RuntimeError("outage")):
                journal.record("NSE official",[row],NOW)
                different={**row,"subject":"Different news"}
                with self.assertRaises(RuntimeError):journal.record("NSE official",[different],NOW)
            journal.record("NSE official",[different],NOW)
            self.assertEqual(len(journal.read()),2)

    def test_core_warmup_requires_every_component_attempted(self):
        run=seeded()
        self.assertTrue(run.core_warmup_complete())
        run.research[1].pop("news")
        self.assertFalse(run.core_warmup_complete())

    def test_urgent_queue_leaves_capacity_for_other_components(self):
        run=seeded()
        run._register_urgent(1,event(),NOW,True)
        run._register_urgent(2,event(),NOW,True)
        first=run._select_research(NOW,{})
        self.assertEqual(first,(1,"news"))
        # Fundamental work for the second stock is eligible; a second urgent
        # news fetch must not occupy both routine research workers.
        run.research[2].pop("fundamental")
        self.assertEqual(run._select_research(NOW,{}),(2,"fundamental"))
