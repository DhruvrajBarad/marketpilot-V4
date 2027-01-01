"""Local, restart-safe JSON/SQLite cache. No tokens, passwords, pickle or portfolio data."""
import hashlib
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
import pandas as pd
import io
from mp_v45_storage import Backend, UPSERT, merge_backup, export_backup

def scope(key):
    return hashlib.sha256(str(key).encode()).hexdigest()
class DiskCache:
    def __init__(self,directory,database_url=""):
        self.path=Path(directory)/"marketpilot_v4.sqlite3"
        self.local=Backend(self.path)
        self.backend=Backend(self.path,database_url) if database_url else self.local
    @property
    def remote(self):return self.backend.remote
    def _db(self):return self.backend.db()
    def history_db(self):return self.local.db()
    def check(self):self.backend.check()
    def migrate_local(self):
        if not self.remote or not self.path.is_file():return {}
        found=self.get_strict("migration_v45","local_sqlite_v44")
        if found:return {}
        result=merge_backup(self.path,self.backend)
        if not self.put("migration_v45","local_sqlite_v44",json.dumps(result)):
            raise sqlite3.OperationalError("Migration checkpoint unavailable")
        return result
    def backup(self,path):return export_backup(self.backend,path)
    def restore(self,path):return merge_backup(path,self.backend)
    def put(self,kind,key,payload):
        try:
            with (self.history_db() if kind=="history" else self._db()) as db:
                db.execute(UPSERT,(kind,key,payload,datetime.now(timezone.utc).isoformat()))
            db.close()
            return True
        except (OSError,sqlite3.Error,ValueError): return False
    def get_strict(self,kind,key):
        with (self.history_db() if kind=="history" else self._db()) as db:
            return db.execute("SELECT payload,saved FROM objects WHERE kind=? AND key=?",(kind,key)).fetchone()
    def get(self,kind,key):
        try:return self.get_strict(kind,key)
        except (OSError,sqlite3.Error):return None
    def history_key(self,key,identity,interval,session):
        return json.dumps([scope(key),identity,interval,session.end.isoformat()],separators=(",",":"))
    def save_history(self,key,frame):
        # keep just the most recent completed session per instrument/interval
        try:
            identity=json.loads(key)[:-1]
            prefix=json.dumps(identity,separators=(",",":"))[:-1]+","
            with self.history_db() as db:
                db.execute("DELETE FROM objects WHERE kind='history' AND substr(key,1,?)=? AND key!=?",(len(prefix),prefix,key))
                db.execute(UPSERT,("history",key,frame.to_json(orient="split",date_format="iso"),datetime.now(timezone.utc).isoformat()))
            db.close()
            return True
        except (OSError,sqlite3.Error,ValueError): return False
    def read_history(self,key):
        found=self.get("history",key)
        if not found: return None
        try: return pd.read_json(io.StringIO(found[0]),orient="split",convert_dates=False)
        except (ValueError,TypeError): return None
    def latest_history(self,account,identity,interval):
        """Latest exact instrument/interval raw cache; no cross-exchange reuse."""
        prefix=json.dumps([scope(account),identity,interval],separators=(",",":"))[:-1]+","
        try:
            with self.history_db() as db:
                row=db.execute("SELECT payload FROM objects WHERE kind='history' AND substr(key,1,?)=? ORDER BY saved DESC LIMIT 1",(len(prefix),prefix)).fetchone()
            if row:return pd.read_json(io.StringIO(row[0]),orient="split",convert_dates=False)
        except (OSError,sqlite3.Error,ValueError,TypeError):pass
        return None
    def save_report(self,key,mode,frame,shortlist):
        payload=json.dumps({"frame":frame.to_json(orient="split",date_format="iso"),
                            "shortlist":shortlist.to_json(orient="split",date_format="iso")})
        return self.put("report",scope(key)+":"+mode,payload)
    def read_report(self,key,mode):
        found=self.get("report",scope(key)+":"+mode)
        if not found: return None
        try:
            data=json.loads(found[0])
            return (pd.read_json(io.StringIO(data["frame"]),orient="split",convert_dates=False),
                    pd.read_json(io.StringIO(data["shortlist"]),orient="split",convert_dates=False),found[1])
        except (ValueError,KeyError,TypeError): return None
