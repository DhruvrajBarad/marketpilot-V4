import unittest
from unittest.mock import patch
from datetime import datetime
from zoneinfo import ZoneInfo
import pandas as pd
from mp_v4_oneclick import OneClickReport,SetupError,normalized_members,build_universe,full_report,read_bse_csv
from mp_v4_auto_analysis import AutoAnalysisController,AutoAnalysisRun

NSE=[f"STOCK{i:03d}" for i in range(500)]
BSE=[str(500000+i) for i in range(500)]
IST=ZoneInfo("Asia/Kolkata")

def master():
    return pd.DataFrame(
       [{"exchange":"NSE","tradingsymbol":s,"instrument_token":i+1,"exchange_token":1000+i,"instrument_type":"EQ","segment":"NSE"} for i,s in enumerate(NSE)]+
       [{"exchange":"BSE","tradingsymbol":s,"instrument_token":1001+i,"exchange_token":BSE[i],"instrument_type":"EQ","segment":"BSE"} for i,s in enumerate(NSE)]+
       [{"exchange":"NSE","tradingsymbol":"EXTRA","instrument_token":5000,"instrument_type":"EQ"}])

class Manager:
    def __init__(self): self.starts=0;self.stops=0;self.tokens=[];self.state="DISCONNECTED";self.ticks={}
    def start(self,key,access,tokens): self.starts+=1;self.tokens=list(tokens);self.state="CONNECTED_NO_TICKS"
    def stop(self): self.stops+=1;self.tokens=[];self.state="DISCONNECTED";self.ticks={}
    def snapshot(self): return self.state,"",self.ticks,list(self.tokens)
    def tick_snapshot(self,token): return self.ticks.get(token,{})

class OneClickTests(unittest.TestCase):
    def test_all_1000_exact_tokens_and_interleaved(self):
        result=build_universe(master(),NSE,BSE)
        self.assertEqual(len(result.inventory),1000)
        self.assertEqual(len(result.mapped),1000)
        self.assertEqual(result.inventory.Token.nunique(),1000)
        self.assertEqual(result.mapped.exchange.iloc[:4].tolist(),["NSE","BSE","NSE","BSE"])
        self.assertNotIn(5000,result.mapped.instrument_token.to_list())
        self.assertEqual(result.inventory.groupby("Exchange").size().to_dict(),{"BSE":500,"NSE":500})
    def test_unmapped_kept_as_row(self):
        u=build_universe(master().iloc[1:],NSE,BSE)
        self.assertEqual(len(u.inventory),1000);self.assertEqual(len(u.mapped),999)
        r=full_report(u.inventory,pd.DataFrame())
        self.assertEqual(len(r),1000)
        row=r.loc[r.Constituent.eq(NSE[0]) & r.Exchange.eq("NSE")].iloc[0]
        self.assertIn("MAPPING_ERROR",row["Analysis Status"]);self.assertTrue(pd.isna(row.Rank))
    def test_duplicate_symbol_mapping_ambiguous(self):
        m=master()
        row=m.iloc[0].copy();row.instrument_token=999999
        m=pd.concat([m,pd.DataFrame([row])],ignore_index=True)
        u=build_universe(m,NSE,BSE)
        self.assertEqual(len(u.mapped),999)
        self.assertEqual(u.inventory.loc[u.inventory.Exchange.eq("NSE")&u.inventory.Constituent.eq(NSE[0]),"Mapping Status"].iloc[0],"MAPPING_ERROR: AMBIGUOUS")
    def test_same_token_across_exchanges_not_silently_collapsed(self):
        m=master()
        m.loc[m.exchange.eq("BSE")&m.tradingsymbol.eq(NSE[0]),"instrument_token"]=1
        u=build_universe(m,NSE,BSE)
        self.assertEqual(len(u.mapped),998)
        self.assertEqual(u.inventory["Mapping Status"].eq("MAPPING_ERROR: DUPLICATE TOKEN").sum(),2)
    def test_invalid_or_partial_index_rejected(self):
        with self.assertRaises(SetupError): build_universe(master(),NSE[:499],BSE)
        with self.assertRaises(SetupError): build_universe(master(),NSE,BSE[:100])
        with self.assertRaises(SetupError): build_universe(master(),NSE+["EXTRA"],BSE)
    def test_bse_501_distinct_allowed_labeled_actual_count(self):
        bse=BSE+["ABCNEW"]
        u=build_universe(master(),NSE,bse)
        self.assertEqual(len(u.inventory),1001);self.assertEqual(len(u.mapped),1000)
    def test_read_bse_csv_real_cardinality(self):
        csv=("Scrip Code\n"+"\n".join(BSE)).encode()
        self.assertEqual(read_bse_csv(csv),BSE)
        with self.assertRaises(SetupError):read_bse_csv(b"Symbol\nONE\nTWO")
    def test_incomplete_and_stale_v4_scores_hidden(self):
        u=build_universe(master(),NSE,BSE)
        scored=pd.DataFrame([
          {"Token":1,"Feed Status":"LIVE","Analysis Status":"COMPLETE","Rank":1,"LTP":101,"Common Score /100":85,"Recommendation":"STRONG BUY","V3 Integrated /100":80},
          {"Token":2,"Feed Status":"STALE / INVALID TICK","Analysis Status":"COMPLETE","Rank":2,"LTP":102,"Common Score /100":80,"Recommendation":"BUY WATCH"},
          {"Token":3,"Feed Status":"LIVE","Analysis Status":"TECHNICAL READY / RESEARCH PENDING","Rank":None,"LTP":103,"Common Score /100":99,"Recommendation":"AVOID – DATA INCOMPLETE"}])
        r=full_report(u.inventory,scored)
        self.assertEqual(len(r),1000)
        self.assertEqual(r.Rank.notna().sum(),1)
        self.assertNotIn("V3 Integrated /100",r.columns)
        stale=r.loc[r.Token.eq(2)].iloc[0]
        self.assertTrue(pd.isna(stale.LTP));self.assertEqual(stale["Last received LTP"],102)
        for token in (2,3):
            row=r.loc[r.Token.eq(token)].iloc[0]
            self.assertTrue(pd.isna(row["Common Score /100"]));self.assertEqual(row.Recommendation,"DATA INCOMPLETE")
    def test_full_1000_ranked_report_has_one_row_per_constituent(self):
        universe=build_universe(master(),NSE,BSE)
        scored=pd.DataFrame([{"Token":int(token),"Rank":i+1,"Feed Status":"LIVE","Analysis Status":"COMPLETE","Common Score /100":85,"LTP":100+i,"Recommendation":"HOLD"} for i,token in enumerate(universe.mapped.instrument_token)])
        frame=full_report(universe.inventory,scored)
        self.assertEqual(len(frame),1000)
        self.assertEqual(frame.Rank.notna().sum(),1000)
        self.assertEqual(frame.Rank.tolist(),list(range(1,1001)))
        self.assertEqual(frame.groupby("Exchange").size().to_dict(),{"NSE":500,"BSE":500})
        self.assertTrue(frame["Common Score /100"].eq(85).all())
        self.assertEqual(len(pd.read_csv(__import__("io").StringIO(frame.to_csv(index=False)))),1000)
    def test_bse_excel_style_numeric_codes_normalized(self):
        self.assertEqual(normalized_members("BSE",[code+".0" for code in BSE]),BSE)
    def test_single_click_launches_both_then_idempotent_regenerate(self):
        m=Manager();c=AutoAnalysisController();service=OneClickReport(m,c)
        def generate(mode="Swing"):
            return service.generate("key","token",mode,lambda a,b:master(),lambda:NSE,lambda:(BSE,"test"),lambda:lambda now:True)
        with patch.object(AutoAnalysisRun,"start") as started:
            generate()
            self.assertEqual(m.starts,1);self.assertEqual(len(m.tokens),1000);self.assertEqual(started.call_count,1)
            run,frame,_,_=service.current("key","token")
            self.assertEqual(len(frame),1000);self.assertEqual(frame.Rank.notna().sum(),0)
            self.assertIsNone(service.current("other","token")[0])
            generate();self.assertEqual(m.starts,1);self.assertEqual(started.call_count,1)
            generate("Intraday");self.assertEqual(m.starts,1);self.assertEqual(started.call_count,2)
            self.assertTrue(run.stop_event.is_set())
            service.stop();self.assertIsNone(c.current());self.assertEqual(m.state,"DISCONNECTED")
    def test_invalid_bse_source_never_starts_socket(self):
        m=Manager();c=AutoAnalysisController();service=OneClickReport(m,c)
        with self.assertRaises(SetupError):
            service.generate("a","b","Swing",lambda a,b:master(),lambda:NSE,lambda:(BSE[:20],"partial"),lambda:lambda now:True)
        self.assertEqual(m.starts,0)
    def test_socket_failure_cleans_up(self):
        m=Manager();c=AutoAnalysisController();service=OneClickReport(m,c)
        with patch.object(m,"start",side_effect=RuntimeError("failure")):
            with self.assertRaises(RuntimeError): service.generate("a","b","Swing",lambda a,b:master(),lambda:NSE,lambda:(BSE,"test"),lambda:lambda now:True)
        self.assertIsNone(c.current());self.assertIsNone(service.universe)
        self.assertEqual(m.state,"DISCONNECTED")

if __name__=="__main__":unittest.main()
