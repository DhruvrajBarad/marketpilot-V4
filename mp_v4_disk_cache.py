"""Local, restart-safe JSON/SQLite cache. No tokens, passwords, pickle or portfolio data."""
import hashlib
import json
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
import pandas as pd
import io

def scope(key):
    return hashlib.sha256(str(key).encode()).hexdigest()
class DiskCache:
    def __init__(self,directory):
        self.path=Path(directory)/"marketpilot_v4.sqlite3"
    def _db(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(self.path,timeout=10)
        db.execute("CREATE TABLE IF NOT EXISTS objects (kind TEXT, key TEXT, payload TEXT, saved TEXT, PRIMARY KEY(kind,key))")
        return db
    def put(self,kind,key,payload):
        try:
            with self._db() as db:
                db.execute("INSERT OR REPLACE INTO objects VALUES(?,?,?,?)",(kind,key,payload,datetime.now(timezone.utc).isoformat()))
            db.close()
            return True
        except (OSError,sqlite3.Error,ValueError): return False
    def get(self,kind,key):
        try:
            with self._db() as db:
                found=db.execute("SELECT payload,saved FROM objects WHERE kind=? AND key=?",(kind,key)).fetchone()
            db.close()
            return found
        except (OSError,sqlite3.Error): return None
    def history_key(self,key,identity,interval,session):
        return json.dumps([scope(key),identity,interval,session.end.isoformat()],separators=(",",":"))
    def save_history(self,key,frame):
        # keep just the most recent completed session per instrument/interval
        try:
            identity=json.loads(key)[:-1]
            prefix=json.dumps(identity,separators=(",",":"))[:-1]+","
            with self._db() as db:
                db.execute("DELETE FROM objects WHERE kind='history' AND substr(key,1,?)=? AND key!=?",(len(prefix),prefix,key))
                db.execute("INSERT OR REPLACE INTO objects VALUES(?,?,?,?)",("history",key,frame.to_json(orient="split",date_format="iso"),datetime.now(timezone.utc).isoformat()))
            db.close()
            return True
        except (OSError,sqlite3.Error,ValueError): return False
    def read_history(self,key):
        found=self.get("history",key)
        if not found: return None
        try: return pd.read_json(io.StringIO(found[0]),orient="split",convert_dates=False)
        except (ValueError,TypeError): return None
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
