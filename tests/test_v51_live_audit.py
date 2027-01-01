"""Focused regressions drawn from anonymized failure patterns of 2027-01-01."""
import unittest
from datetime import timedelta
from unittest.mock import patch
import pandas as pd
from mp_v51_identity import identity_match,alert_severity
from mp_v41_research import news_assessment
from mp_v4_oneclick import build_universe, full_report
from mp_v50_simple import SimpleLiveRun,simple_score
from test_v43_stable import NOW,make_run,tech,ready
from test_v50_simple import sample,full_research
from test_oneclick import master,NSE,BSE

class LiveAudit51Tests(unittest.TestCase):
    def test_wrong_company_name_rejected(self):
        cases=[
            ("Auto Pins FY26 income falls 42%","Bajaj Auto Limited","BAJAJ-AUTO"),
            ("Godrej Industries Share Price Analysis 2027: Q2 Profit Up","Godrej Properties Limited","GODREJPROP"),
            ("Asian Energy Services Limited merger needs petroleum approval","Hitachi Energy India Ltd","POWERINDIA"),
            ("IPCA Laboratories Share Price Analysis 2027","Alkem Laboratories Limited","ALKEM"),
        ]
        for headline,company,symbol in cases:self.assertFalse(identity_match(headline,company,symbol))
    def test_exact_issuer_and_uppercase_ticker(self):
        self.assertTrue(identity_match("Bajaj Auto wins major order","Bajaj Auto Limited","BAJAJ-AUTO"))
        self.assertTrue(identity_match("ALKEM receives a regulatory penalty","Alkem Laboratories Limited","ALKEM"))
        self.assertTrue(identity_match("EMBASSY Q2 results","Embassy Office Parks REIT","EMBASSY-RR"))
    def test_directional_score_does_not_accept_other_issuer(self):
        item={"title":"Auto Pins profit falls 42%","Published UTC":NOW.isoformat(),"source":"Example"}
        result=news_assessment([item],NOW,"Bajaj Auto Limited","BAJAJ-AUTO",allow_model=False,strict_identity=True)
        self.assertFalse(result["Available"]);self.assertEqual(result["Impact Headlines"],[])
    def test_price_commentary_vs_material_news(self):
        self.assertEqual(alert_severity("HEADLINE IMPACT REVIEW","KEI Industries sees sharp open interest surge",False),"REFRESH_ONLY")
        self.assertEqual(alert_severity("HEADLINE IMPACT REVIEW","Company faces GST demand and penalty",False),"MATERIAL_REVIEW")
        self.assertEqual(alert_severity("FRAUD","Exchange filing",True),"MATERIAL_REVIEW")
    def test_wrong_company_cannot_trigger_alert(self):
        r=make_run(SimpleLiveRun)
        r.items[1].update({"Name":"Bajaj Auto Limited","Official Name":"Bajaj Auto Limited","Symbol":"BAJAJ-AUTO"})
        event={"subject":"Auto Pins profit falls","published_at":NOW.isoformat(),"category":"HEADLINE IMPACT REVIEW"}
        self.assertFalse(r._register_urgent(1,event,NOW,False));self.assertNotIn(1,r.urgent_alerts)
    def test_soft_news_does_not_blanket_block(self):
        r=make_run(SimpleLiveRun)
        row={"Recommendation":"BUY WATCH","Entry Status":"WATCH","Risk Alert":""}
        event={"title":"ABC rating upgrade","published":NOW.isoformat(),"evidence":"HEADLINE / NOT FACT VERIFIED","pending":True,"severity":"REFRESH_ONLY","until":(NOW+timedelta(hours=1)).isoformat()}
        r._event_overlay(1,row,NOW,event)
        self.assertEqual(row["Recommendation"],"BUY WATCH");self.assertEqual(row["Risk Alert"],"")
        row["Recommendation"]="STRONG BUY";r._event_overlay(1,row,NOW,event)
        self.assertEqual(row["Recommendation"],"BUY WATCH")
    def test_series_exact_root_unique(self):
        m=master()
        mask=m.exchange.eq("NSE")&m.tradingsymbol.eq(NSE[0])
        m.loc[mask,"tradingsymbol"]=NSE[0]+"-RR"
        u=build_universe(m,NSE,BSE)
        row=u.inventory.loc[u.inventory.Constituent.eq(NSE[0])&u.inventory.Exchange.eq("NSE")].iloc[0]
        self.assertEqual(row["Mapping Status"],"MAPPED");self.assertEqual(row["Instrument Series"],"RR");self.assertEqual(row["Mapping Method"],"EXACT NSE CASH SERIES")
    def test_be_requires_identity_and_delivery_only(self):
        m=master()
        mask=m.exchange.eq("NSE")&m.tradingsymbol.eq(NSE[0])
        m.loc[mask,"tradingsymbol"]=NSE[0]+"-BE";m.loc[mask,"name"]="Example Issuer Ltd"
        u=build_universe(m,NSE,BSE)
        row=u.inventory.loc[u.inventory.Constituent.eq(NSE[0])&u.inventory.Exchange.eq("NSE")].iloc[0]
        self.assertNotEqual(row["Mapping Status"],"MAPPED")
        u=build_universe(m,NSE,BSE,nse_metadata={NSE[0]:{"shortName":"Example Issuer Limited"}})
        row=u.inventory.loc[u.inventory.Constituent.eq(NSE[0])&u.inventory.Exchange.eq("NSE")].iloc[0]
        self.assertEqual(row["Mapping Status"],"MAPPED");self.assertFalse(row["Intraday Eligible"])
        result=simple_score({**sample("Intraday"),"Intraday Eligible":False},full_research(),NOW)
        self.assertNotIn(result["Recommendation"],{"BUY WATCH","STRONG BUY"})
    def test_reit_series_ambiguous_never_guess(self):
        m=master()
        mask=m.exchange.eq("NSE")&m.tradingsymbol.eq(NSE[0])
        x=m.loc[mask].copy();m.loc[mask,"tradingsymbol"]=NSE[0]+"-RR"
        x["tradingsymbol"]=NSE[0]+"-RT";x["instrument_token"]=999999
        u=build_universe(pd.concat([m,x],ignore_index=True),NSE,BSE)
        row=u.inventory.loc[u.inventory.Constituent.eq(NSE[0])&u.inventory.Exchange.eq("NSE")].iloc[0]
        self.assertEqual(row["Mapping Status"],"MAPPING_ERROR: AMBIGUOUS")
    def test_export_defense_against_stale_v5_upstream_rank(self):
        u=build_universe(master(),NSE,BSE);t=int(u.mapped.iloc[0]["instrument_token"])
        scored=pd.DataFrame([{"Token":t,"Mode":"Intraday","Research Engine":"V5 SIMPLE","Rank":1,"Rank Status":"FULL","Analysis Status":"COMPLETE","Feed Status":"FRESH QUOTE / OLD OR MISSING TRADE","LTP":100,"Common Score /100":80,"Recommendation":"STRONG BUY"}])
        f=full_report(u.inventory,scored,"Intraday")
        self.assertTrue(f.Rank.isna().all())
