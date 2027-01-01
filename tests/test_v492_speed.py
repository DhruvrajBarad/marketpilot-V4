from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import pandas as pd
from test_v43_stable import seeded,make_run,ready,tech,CAL,NOW,hist,liquid_tick,IntradayResearchRun
from test_auto_analysis import daily
from mp_v4_disk_cache import DiskCache
from mp_v44_news_journal import NewsJournal
from mp_v47_cache import extend_daily
from mp_v4_auto_analysis import score_row
from mp_v41_filings import company_id
from mp_v47_provider import ProviderGuard
import mp_v4_analysis_core as core

class Speed492Tests(TestCase):
    def test_separate_factor_lanes_same_stock_unblocked(self):
        r=make_run()
        r.history[1]={"daily":daily(NOW),"day":NOW.date()}
        self.assertEqual(r._select_lane(NOW,"fundamental"),(1,"fundamental"))
        self.assertEqual(r._select_lane(NOW,"news"),(1,"news"))
        self.assertEqual(r._select_lane(NOW,"sector"),(1,"sector"))
        self.assertEqual(len(r.research_part_claimed),3)

    def test_local_news_first_pass_and_target_priority(self):
        r=make_run()
        r.research[1]={"news":{**ready()["news"],"value":{**ready()["news"]["value"],"Targeted Check Pending":True}}}
        self.assertEqual(r._select_lane(NOW,"news"),(2,"news"))
        r.research_part_claimed.clear();r.research_claimed.clear();r.company_claimed.clear()
        r.research[2]={"news":r.research[1]["news"]}
        self.assertEqual(r._select_lane(NOW,"news"),(1,"news"))

    def test_pending_news_score_partial_and_no_entry(self):
        r=seeded();r.manager.ticks[1]=liquid_tick()
        v=r.research[1]["news"]["value"]
        r.research[1]["news"]["value"]={**v,"Targeted Check Pending":True,"News Coverage Method":"JOURNAL + BULK / TARGETED PENDING"}
        r._publish(1,NOW)
        row=r.report().query("Token==1").iloc[0]
        self.assertEqual(row["Rank Status"],"PARTIAL / RESEARCH ONLY")
        self.assertNotEqual(row["Entry Status"],"LIVE ENTRY CONFIRMED")
        r.research[1]["news"]["value"]={**v,"Targeted Check Pending":False}
        r._publish(1,NOW)
        self.assertEqual(r.report().query("Token==1").iloc[0]["Rank Status"],"FULL")

    def test_journal_scope_publication_listing_and_official_separation(self):
        with TemporaryDirectory() as d:
            cache=DiskCache(d);r=make_run()
            j=NewsJournal(cache,"key",NOW)
            sample={"title":"ABC wins major order","source":"Publisher","link":"https://example.com/a","Matched Symbols":"NSE:ABC","published_at":(NOW-timedelta(hours=2)).isoformat()}
            j.record("Market", [sample,{**sample,"title":"Too old","published_at":(NOW-timedelta(days=15)).isoformat()},{**sample,"title":"Future","published_at":(NOW+timedelta(minutes=1)).isoformat()},{**sample,"title":"Unmatched","Matched Symbols":"NSE:OTHER"}],NOW)
            j.record("NSE official",[{**sample,"title":"Official"}],NOW)
            NewsJournal(cache,"another",NOW).record("Market",[{**sample,"title":"Other account"}],NOW)
            items=j.recent_headlines(r.items,NOW,3)
            self.assertEqual(list(items),[1]);self.assertEqual([x["title"] for x in items[1]],["ABC wins major order"])

    def test_daily_incremental_session_grid_and_no_forming(self):
        with TemporaryDirectory() as d:
            r=make_run();r.cache=DiskCache(d)
            session=CAL.completed(NOW);prior=CAL.completed(session.start)
            ident=[1,"NSE","ABC"]
            older=hist(pd.date_range(end=pd.Timestamp(prior.day).tz_localize("Asia/Kolkata"),periods=260,freq="B"))
            r.cache.save_history(r.cache.history_key(r.api_key,ident,"day",prior),older)
            current=hist(pd.DatetimeIndex([pd.Timestamp(session.day).tz_localize("Asia/Kolkata"),pd.Timestamp(NOW).normalize().tz_convert("Asia/Kolkata")]))
            with patch.object(r,"_fetch",return_value=current) as fetch:
                result=extend_daily(r,1,ident,session,NOW)
                self.assertEqual(result.index[-1].date(),session.day)
                self.assertLess(fetch.call_args.args[1],12)
            with patch.object(r,"_fetch",return_value=current.iloc[-1:]):
                self.assertIsNone(extend_daily(r,1,ident,session,NOW))

    def test_daily_confirmation_equivalent_ema(self):
        c=daily(NOW,260);d=core.add_indicators(c).iloc[-1]
        direct=c.Close.iloc[-1]>c.Close.ewm(span=20,adjust=False).mean().iloc[-1]>c.Close.ewm(span=50,adjust=False).mean().iloc[-1]
        self.assertEqual(direct,d.Close>d.EMA20>d.EMA50)

    def test_explicit_rate_limit_skips_extra_calls_and_does_not_fake_score(self):
        guard=ProviderGuard()
        with patch.object(core,"FUNDAMENTAL_PROVIDER",guard),patch.object(core,"get_fundamental_profile",return_value={"_transport_failure":"RATE_LIMIT"}) as p,patch.object(core,"get_financial_statement_snapshot") as statements:
            first=core.fundamental_assessment_v3("ABC.NS")
            second=core.fundamental_assessment_v3("DEF.NS")
            self.assertEqual(p.call_count,1);statements.assert_not_called()
            self.assertFalse(first["Available"]);self.assertFalse(second["Available"])

    def test_urgent_priority_over_local_sweep(self):
        r=make_run();e={"subject":"ABC financial results","category":"RESULTS","published_at":NOW.isoformat(),"source_url":"https://example.com","publication_known":True}
        r._register_urgent(2,e,NOW,True)
        self.assertEqual(r._select_lane(NOW,"news"),(2,"news"))


    def test_local_news_does_not_load_model_but_retains_actual_context(self):
        from mp_v41_research import news_assessment
        news=[{"title":"ABC profit rises","source":"Publisher","Published UTC":NOW.isoformat()}]
        with patch("mp_v41_research._finbert",side_effect=AssertionError("local sweep must not load model")):
            result=news_assessment(news,NOW,"ABC","ABC",allow_model=False)
        self.assertTrue(result["Available"])
        self.assertEqual(result["FinBERT Headlines"],0)


    def test_failed_targeted_source_never_full_even_with_archive_score(self):
        r=seeded();r.manager.ticks[1]=liquid_tick()
        v=r.research[1]["news"]["value"]
        r.research[1]["news"]["value"]={**v,"Targeted Source Unavailable":True}
        r._publish(1,NOW)
        row=r.report().query("Token==1").iloc[0]
        self.assertEqual(row["Rank Status"],"PARTIAL / RESEARCH ONLY")
        self.assertIn("targeted source unavailable",row["Missing Parameters"])

    def test_local_and_target_coverage_status_updates_even_if_news_unavailable(self):
        r=seeded()
        for flag,method in [(True,"JOURNAL + BULK / TARGETED PENDING"),(False,"TARGETED SOURCE UNAVAILABLE / LOCAL EVIDENCE")]:
            r.research[1]["news"]["value"]={"Available":False,"Score":None,"Targeted Check Pending":flag,"Targeted Source Unavailable":not flag,"News Coverage Method":method}
            r._publish(1,NOW)
            row=r.report().query("Token==1").iloc[0]
            self.assertEqual(row["News Coverage Method"],method)
            self.assertEqual(row["Rank Status"],"PARTIAL / RESEARCH ONLY")


    def test_cached_targeted_news_reused_only_before_new_publication(self):
        from mp_v47_cache import save
        with TemporaryDirectory() as d:
            r=make_run();r.cache=DiskCache(d)
            val={**ready()["news"]["value"],"News Coverage Method":"JOURNAL + BULK + TARGETED RSS RESPONSE"}
            for token,item in r.items.items():
                save(r.cache,r.api_key,company_id(item),"news",r.mode,{"value":val,"retrieved":NOW-timedelta(minutes=10),"expires":NOW+timedelta(minutes=20)})
            r.bulk_headlines[2]=[{"Published UTC":(NOW-timedelta(minutes=1)).isoformat()}]
            with patch("mp_v41_filings.event_assessment",return_value=({"Event Risk":val["Event Risk"]},[])):
                r._prime_cached_news(NOW)
            self.assertIn("news",r.research[1])
            self.assertNotIn(2,r.research)
            self.assertEqual(r.research[1]["news"]["expires"],NOW+timedelta(minutes=20))
            self.assertIn("CACHE",r.research[1]["news"]["value"]["News Coverage Method"])
