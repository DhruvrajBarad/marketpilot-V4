import unittest
from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock
import pandas as pd
from mp_v4_auto_analysis import research_at,score_row
from mp_v4_analysis_core import sector_index_for,sector_assessment_for_stock
from mp_v41_fundamental import upgrade_cached_fundamental
from mp_v47_cache import save
from mp_v4_disk_cache import DiskCache
from mp_v41_filings import company_id
from mp_v49_history import (validate_result,validate_shadow_record,WINDOW_RULE,shadow_window,
                             SHADOW_VERSION,AuditedCalibration)
from mp_v4_oneclick import build_universe,full_report
from test_oneclick import master,NSE,BSE
from test_v43_stable import seeded,make_run,ready,tech,CAL,NOW,hist,liquid_tick
from test_auto_analysis import daily
from test_v48_calibration import sample

class V491Tests(unittest.TestCase):
    def test_cached_recovery_preserves_old_values_and_source(self):
        orig={"Available":True,"Score":6,"Coverage":50,"Financial Model":"NON-FINANCIAL",
            "Profile":{"sector":"Industrials"},"Retrieved UTC":NOW.isoformat(),
            "Statements":{"Statement Period":"2026-09-30","Net Income":20,"Revenue":100,"ROCE Estimate":.15,
                "ROE Estimate":.3,"Total Debt":25,"Equity":50,"Statement Profit Growth":.11,
                "Current Ratio Statement":1.1,"Piotroski Criteria":8,"Piotroski F-Score":7,
                "Operating Cash Flow":100,"Statement Revenue Growth":0},
            "Metrics":{"ROE":.14,"Profit Margin":None,"Debt Equity":None}}
        result=upgrade_cached_fundamental(orig)
        self.assertEqual(result["Metrics"]["ROE"],.14)
        self.assertEqual(result["Metrics"]["Profit Margin"],.2)
        self.assertEqual(result["Metrics"]["Debt Equity"],.5)
        self.assertEqual(result["Metrics"]["Profit YoY"],.11)
        self.assertEqual(result["Metrics"]["Revenue YoY"],0)
        self.assertNotIn("Free Cash Flow",result["Metrics"])
        self.assertNotIn("Piotroski F-Score",result["Metrics"])
        self.assertIn("Debt Equity",result["Recovered Financial Metrics"])
        self.assertEqual(result["Retrieved UTC"],orig["Retrieved UTC"])
        self.assertIsNone(orig["Metrics"]["Profit Margin"])
        self.assertNotIn("Pledged %",result["Metrics"])
        no_period={**orig,"Statements":{"Net Income":20,"Revenue":100}}
        self.assertIsNone(upgrade_cached_fundamental(no_period)["Metrics"]["Profit Margin"])

    def test_future_or_invalid_factor_earns_no_points(self):
        re=ready()
        re["fundamental"]={**re["fundamental"],"retrieved":NOW+timedelta(seconds=1)}
        re["sector"]={**re["sector"],"value":{**re["sector"]["value"],"Coverage":150}}
        row=score_row(tech(),re,NOW)
        self.assertEqual(row["Fundamental Status"],"UNAVAILABLE")
        self.assertEqual(row["Sector Status"],"UNAVAILABLE")
        self.assertNotIn("Fundamental",row["Points breakdown"])
        self.assertEqual(row["Rank Status"],"PARTIAL / RESEARCH ONLY")

    def test_sector_keywords_not_substring(self):
        self.assertIsNone(sector_index_for("Capital Goods"))
        self.assertIsNone(sector_index_for("Utilities"))
        self.assertEqual(sector_index_for("PSU Bank"),"^CNXPSUBANK")
        self.assertEqual(sector_index_for("Information Technology"),"^CNXIT")
        self.assertEqual(sector_index_for("Fast Moving Consumer Goods"),"^CNXFMCG")

    def test_sector_stale_benchmark_falls_back_or_unavailable(self):
        stock=daily(NOW,270);stale=stock.iloc[:-1]
        data={"A":stock,"NIFTY 500":stale,"^NSEI":stock,"^CNXIT":stale}
        got=sector_assessment_for_stock("A","IT","NSE",history_provider=lambda t,*a:data.get(t,pd.DataFrame()))
        self.assertTrue(got["Available"])
        self.assertEqual(got["Coverage"],50)
        self.assertIn("^NSEI",got["Method"])
        data["^NSEI"]=stock.drop(stock.index[-4])
        got=sector_assessment_for_stock("A","IT","NSE",history_provider=lambda t,*a:data.get(t,pd.DataFrame()))
        self.assertFalse(got["Available"])
        self.assertIsNone(got["Score"])

    def test_whole_universe_cache_hydration_before_slow_news(self):
        with TemporaryDirectory() as d:
            r=make_run();r.cache=DiskCache(d)
            for t in r.tokens:
                v={"Available":True,"Score":8,"Coverage":65,"Profile":{"sector":"Industry"},"Retrieved UTC":NOW.isoformat()}
                self.assertTrue(save(r.cache,r.api_key,company_id(r.items[t]),"fundamental",r.mode,{"value":v,"retrieved":NOW,"expires":NOW+timedelta(hours=2)}))
                r.tech[t]=tech()
            with patch("mp_v4_auto_analysis.rows_for",return_value=([],"TEST")):
                r._prime_cached_fundamentals(NOW)
            for t in r.tokens:
                self.assertIn("fundamental",r.research[t])
                self.assertEqual(r.rows[t]["Fundamental /10"],8)
                self.assertEqual(r.rows[t]["News Status"],"PENDING")
            self.assertTrue(r.cache_primed)
            # no provider request needed; second invocation is idempotent
            with patch("mp_v4_auto_analysis.prefetch_fundamental",side_effect=AssertionError("duplicate database request")):
                r._prime_cached_fundamentals(NOW)

    def test_prime_rejects_newer_filing_and_urgent_event(self):
        with TemporaryDirectory() as d:
            r=make_run();r.cache=DiskCache(d)
            for t in r.tokens:
                v={"Available":True,"Score":8,"Coverage":65}
                save(r.cache,r.api_key,company_id(r.items[t]),"fundamental",r.mode,{"value":v,"retrieved":NOW-timedelta(hours=1),"expires":NOW+timedelta(hours=2)})
            with patch("mp_v4_auto_analysis.rows_for",return_value=([{"published_at":NOW.isoformat()}],"TEST")):
                r._prime_cached_fundamentals(NOW)
            self.assertFalse(r.research)

    def test_sector_lane_not_blocked_by_pending_news(self):
        r=make_run()
        r.history[2]={"day":NOW.date(),"daily":daily(NOW)}
        self.assertEqual(r._select_research(NOW,{},prefer_sector=True),(2,"sector"))
        self.assertEqual(r._select_research(NOW,{}),(1,"fundamental"))
        r.research[2]={"sector":{"value":{"Available":True,"Score":5,"Coverage":50},"expires":NOW+timedelta(hours=1),"retrieved":NOW}}
        with r.lock:
            r._install_research_entry(2,"fundamental",{"value":{"Profile":{"sector":"IT"}},"retrieved":NOW,"expires":NOW+timedelta(hours=24)},NOW)
        self.assertEqual(r.research[2]["sector"]["expires"],NOW)

    def test_expiry_only_rescores_once_not_every_refresh(self):
        r=seeded()
        r.research[1]["news"]={**r.research[1]["news"],"expires":NOW}
        with patch("mp_v43_stable.score_row",wraps=score_row) as scored:
            a=r.report();b=r.report()
        self.assertEqual(scored.call_count,1)
        self.assertEqual(a.loc[a.Token.eq(1),"Rank Score /100"].iloc[0],b.loc[b.Token.eq(1),"Rank Score /100"].iloc[0])

    def test_coverage_change_same_sector_score_updates_plan(self):
        r=seeded()
        r.research[1]["sector"]={"value":{**r.research[1]["sector"]["value"],"Coverage":50},"retrieved":NOW,"expires":NOW+timedelta(hours=1)}
        r._publish(1,NOW)
        self.assertEqual(r.rows[1]["Rank Status"],"PARTIAL / RESEARCH ONLY")
        r.research[1]["sector"]["value"]["Coverage"]=100
        rev=r.revision;r._publish(1,NOW)
        self.assertGreater(r.revision,rev)
        self.assertEqual(r.rows[1]["Rank Status"],"FULL")

    def test_same_exchange_exact_master_isin_alias_only(self):
        m=master();m["isin"]=None
        m.loc[m.instrument_token.eq(1),["tradingsymbol","isin"]]=["RENAMED","INE123A01010"]
        meta={NSE[0]:{"isin":"INE123A01010","sector":"IT"}}
        u=build_universe(m,NSE,BSE,nse_metadata=meta)
        row=u.inventory.loc[u.inventory.Exchange.eq("NSE")&u.inventory.Constituent.eq(NSE[0])].iloc[0]
        self.assertEqual(row.Symbol,"RENAMED")
        self.assertEqual(row.Token,1)
        m.loc[m.instrument_token.eq(1),["tradingsymbol","isin"]]=[NSE[0],"INE999A01010"]
        u=build_universe(m,NSE,BSE,nse_metadata=meta)
        row=u.inventory.loc[u.inventory.Exchange.eq("NSE")&u.inventory.Constituent.eq(NSE[0])].iloc[0]
        self.assertIn("ISIN CONFLICT",row["Mapping Status"])
        self.assertTrue(pd.isna(row.Token))

    def test_benchmark_mapping_cached_including_negative_results(self):
        r=make_run()
        with patch("mp_v4_auto_analysis.resolve_instrument",side_effect=[(42,"MAPPED"),(None,"MAPPING_UNAVAILABLE")]) as resolve:
            with patch.object(r,"_daily",return_value=daily(NOW)) as fetch:
                for _ in range(1000):
                    self.assertFalse(r._read_index("NIFTY 500").empty)
                    self.assertTrue(r._read_index("UNAVAILABLE").empty)
            self.assertEqual(resolve.call_count,2)
            fetch.assert_called_once()

    def test_preopen_research_uses_first_future_session(self):
        session=CAL.session(NOW.date())
        a=sample("Intraday")
        a.update(phase="POST MARKET",observed=(session.start-timedelta(minutes=15)).isoformat(),window_rule=WINDOW_RULE)
        idx,end=shadow_window(a,CAL,"Intraday")
        self.assertEqual(idx[0],pd.Timestamp(session.start))
        sessions,_=shadow_window(a,CAL,"Swing")
        self.assertEqual(sessions[0],session.day)
        del a["window_rule"]
        idx,_=shadow_window(a,CAL,"Intraday")
        self.assertGreater(idx[0].date(),session.day)

    def test_old_inconsistent_target_outcome_excluded(self):
        obs=sample("Intraday")
        result={"status":"RESOLVED","end":(NOW+timedelta(hours=1)).isoformat(),
            "return_pct":2,"horizon_return_pct":2,"entry_price":obs["reference"],
            "t1_hit":0,"t2_hit":1,"sl1_hit":0,"sl2_hit":0,"exit_reason":"TARGET"}
        self.assertIn("T2 cannot precede T1",validate_result(obs,result,NOW+timedelta(hours=2)))
        result["t1_hit"]=1
        self.assertEqual(validate_result(obs,result,NOW+timedelta(hours=2)),[])

    def test_shadow_audit_validates_and_preserves_rows(self):
        with TemporaryDirectory() as d:
            c=AuditedCalibration(DiskCache(d),"key");r=seeded()
            r.calibration=c;r.manager.ticks[1]=liquid_tick()
            self.assertGreater(c.capture_research(r,r.report(),NOW),0)
            good=c.audit_history("Swing",NOW)
            self.assertGreater(good["shadow"],0)
            self.assertEqual(good["shadow_invalid"],0)
            # A fabricated/invalid outcome is rejected, not counted as a win.
            import json
            with c._db() as db:
                x=db.execute("SELECT scope,identity,day FROM v44_calibration WHERE scope=?",(c.shadow_scopes[("LIVE","FULL")],)).fetchone()
                self.assertIsNotNone(x)
                db.execute("UPDATE v44_calibration SET outcome=? WHERE scope=? AND mode=? AND identity=? AND day=?",(
                    json.dumps({"status":"RESOLVED","end":NOW.isoformat(),"return_pct":50,"label":SHADOW_VERSION}),x[0],"Swing",x[1],x[2]))
            bad=c.audit_history("Swing",NOW)
            self.assertGreater(bad["shadow_invalid"],0)
            self.assertEqual(bad["shadow_resolved"],0)
            self.assertEqual(good["shadow"],bad["shadow"])
            self.assertEqual(c._rows("Swing",NOW),[])

    def test_unranked_report_explains_other_missing_inputs(self):
        u=build_universe(master(),NSE,BSE)
        a=full_report(u.inventory,pd.DataFrame([{"Token":1,"Feed Status":"LIVE","Analysis Status":"WAITING FIRST COMPLETED 15m","Calculation Detail":"First candle at 09:31 IST","Fundamental Status":"READY","News Status":"PENDING","Sector Status":"UNAVAILABLE"}]))
        row=a.loc[a.Token.eq(1)].iloc[0]
        self.assertIn("09:31",row["Missing Parameters"])
        self.assertIn("News: PENDING",row["Missing Parameters"])
        self.assertIn("Sector: UNAVAILABLE",row["Missing Parameters"])
        self.assertNotIn("Fundamental: ",row["Missing Parameters"])

if __name__=="__main__":unittest.main()
