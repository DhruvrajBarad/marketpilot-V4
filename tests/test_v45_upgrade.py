import json,sqlite3
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch,MagicMock
import pandas as pd
import numpy as np
from mp_v4_disk_cache import DiskCache
from mp_v45_storage import Backend,Connection,StorageError,validate_url
from mp_v45_historical import observations,evaluate,universe_sample,job_key,_worker,job_status
from mp_v44_calibration import Calibration,next_result
from mp_v44_news_journal import NewsJournal
from mp_v4_session import TradingCalendar
from test_auto_analysis import NOW
from test_v43_stable import CAL

class StorageTests(TestCase):
    def test_private_backup_merge_restart(self):
        with TemporaryDirectory() as a,TemporaryDirectory() as b:
            src=DiskCache(a);dst=DiskCache(b)
            src.put("news_cursor_v44","cursor","old")
            src.put("calibration_v44","profile","cal")
            src.put("history","price","not transferred")
            Calibration(src,"key").record("Swing",[{"identity":"NSE:X","day":"2026-12-01"}])
            j=NewsJournal(src,"key",NOW)
            j.record("NSE official",[{"subject":"X report","published_at":NOW.isoformat(),"symbol":"X"}],NOW)
            backup=src.backup(Path(a)/"backup.sqlite3")
            dst.put("news_cursor_v44","cursor","new")
            dst.restore(backup);dst.restore(backup)
            restarted=DiskCache(b)
            self.assertEqual(restarted.get("news_cursor_v44","cursor")[0],"new")
            self.assertEqual(restarted.get("calibration_v44","profile")[0],"cal")
            self.assertIsNone(restarted.get("history","price"))
            self.assertEqual(len(NewsJournal(restarted,"key",NOW).read()),1)
            with restarted._db() as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM v44_calibration").fetchone()[0],1)
    def test_rollback_and_fail_closed(self):
        with TemporaryDirectory() as a:
            c=DiskCache(a)
            with self.assertRaises(StorageError):
                with c._db() as db:
                    db.execute("INSERT INTO objects VALUES(?,?,?,?)",("x","x","x","x"))
                    db.execute("INSERT INTO missing VALUES(?)",("x",))
            self.assertIsNone(c.get("x","x"))
            with self.assertRaises(StorageError):DiskCache(a,"postgresql://user:password@example.com/db?sslmode=disable")
    def test_postgres_sql_portability_and_failure_no_fallback(self):
        backend=MagicMock();backend.remote=True
        raw=MagicMock()
        with Connection(backend,raw) as db:db.execute("SELECT payload FROM objects WHERE kind=? AND key=?",("a","b"))
        raw.execute.assert_called_once_with("SELECT payload FROM objects WHERE kind=%s AND key=%s",("a","b"))
        raw.commit.assert_called_once();backend.pool.putconn.assert_called_once_with(raw)
        self.assertRaises(StorageError,validate_url,"postgresql://secret@host/db")
        validate_url("postgresql://user:pw@host/db?sslmode=verify-full")
        with TemporaryDirectory() as a:
            c=DiskCache(a);c.backend=MagicMock();c.backend.remote=True;c.backend.db.side_effect=StorageError("offline")
            self.assertFalse(c.put("k","s","a"));self.assertIsNone(c.get("k","s"))
            self.assertFalse(c.path.exists())
            with self.assertRaises(StorageError):c.get_strict("k","s")

def bars(ix):
    c=100+np.arange(len(ix))*.04+np.sin(np.arange(len(ix))*.21)
    return pd.DataFrame({"Open":c-.1,"High":c+.5,"Low":c-.5,"Close":c,"Volume":1000+np.arange(len(ix))%20*50},index=ix)
class HistoricalTests(TestCase):
    def setUp(self):
        self.cal=TradingCalendar(library=False)
        dates=pd.bdate_range("2023-01-02",periods=400,tz="Asia/Kolkata")
        self.daily=bars(dates)
    def test_causal_completed_features(self):
        cutoff=self.daily.index[-1].date()
        rows=observations(self.daily,"Swing",cutoff,self.cal)
        self.assertGreater(len(rows),200)
        row=rows[10]
        modified=self.daily.copy()
        f=modified.index.date>pd.Timestamp(row[0]).date()
        modified.loc[f,["Open","High","Low","Close"]]*=1.05
        other={r[0]:r for r in observations(modified,"Swing",cutoff,self.cal)}[row[0]]
        self.assertEqual(row[2:6],other[2:6]) # future open cannot change past features
        self.assertNotEqual(row[6],other[6])
        excluded=observations(self.daily,"Swing",cutoff,self.cal,[row[0]])
        self.assertNotIn(row[0],{r[0] for r in excluded})
    def test_intraday_fixed_entry_and_missing_grid(self):
        dates=pd.bdate_range("2025-01-01",periods=65,tz="Asia/Kolkata")
        ix=pd.DatetimeIndex([d+pd.Timedelta(hours=9,minutes=15+15*i) for d in dates for i in range(25)])
        f=bars(ix);cut=dates[-1].date()
        rows=observations(f,"Intraday",cut,self.cal)
        self.assertGreater(len(rows),30)
        day=rows[-1][0]
        self.assertNotIn(day,{r[0] for r in observations(f.drop(f.index[-1]),"Intraday",cut,self.cal)})
    def test_sample_gate_and_shadow(self):
        self.assertEqual(evaluate([],"Swing")["status"],"INSUFFICIENT OBSERVATIONS")
        rows=[]
        for day in pd.bdate_range("2024-01-01",periods=180):
            for i in range(12):
                rows.append([str(day.date()),str(day.date()),100,80,80,1,1.8 if i<6 else .5,-1 if i<6 else 1])
        r=evaluate(rows,"Intraday")
        self.assertEqual(r["status"],"TECHNICAL HOLDOUT PASSED / SHADOW")
        self.assertEqual(r["candidate"]["max_entry_gap_pct"],1.5)
        self.assertIn("NOT A V4",r["activation"])
    def test_company_sample(self):
        items={1:{"Exchange":"NSE","Symbol":"A","ISIN":"IND1"},2:{"Exchange":"BSE","Symbol":"A","ISIN":"IND1"},3:{"Exchange":"BSE","Symbol":"C","ISIN":"IND2"}}
        x=universe_sample(items,10)
        self.assertEqual(len(x),2)
    def test_resume_checkpoint_no_fake_completion(self):
        from threading import Event
        from types import SimpleNamespace
        with TemporaryDirectory() as a:
            cache=DiskCache(a);cut=self.daily.index[-1].date().isoformat()
            state={"version":"v45-technical-1","mode":"Swing","cutoff":cut,"days":1095,"sample":[[1,"NSE:X","NSE:X"],[2,"BSE:Y","BSE:Y"]],"status":"READY","processed":0}
            now=self.daily.index[-1].to_pydatetime()+timedelta(days=1,hours=18)
            run=SimpleNamespace(cache=cache,api_key="key",mode="Swing",items={1:{"Exchange":"NSE","Symbol":"X"},2:{"Exchange":"BSE","Symbol":"Y"}},
                now=lambda:now,stop_event=Event(),open=self.cal,exchange_sources=None,calibration=None)
            run._fetch=MagicMock(side_effect=[self.daily,RuntimeError("unavailable")])
            key=job_key("key","Swing")
            with patch("mp_v41_filings.rows_for",return_value=([],"")):_worker(run,key,state)
            self.assertEqual(job_status(cache,"key","Swing")["status"],"PAUSED / RETRY MISSING SYMBOLS")
            self.assertEqual(job_status(cache,"key","Swing")["processed"],1)
            run.cache=DiskCache(a);run._fetch=MagicMock(return_value=self.daily)
            with patch("mp_v41_filings.rows_for",return_value=([],"")):_worker(run,key,job_status(run.cache,"key","Swing"))
            self.assertEqual(run._fetch.call_count,1)
            self.assertEqual(job_status(run.cache,"key","Swing")["status"],"FINISHED / SHADOW ONLY")
