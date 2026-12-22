"""Portable research store. A configured remote database NEVER falls back to SQLite."""
from __future__ import annotations
import sqlite3
from pathlib import Path
from threading import RLock
from urllib.parse import urlsplit,parse_qs

TABLES = {
    "objects": ("kind","key","payload","saved"),
    "v41_signals": ("scope","identity","mode","day","phase","observed","payload","result"),
    "v44_calibration": ("scope","mode","identity","day","observation","outcome"),
    "v44_news_journal": ("scope","provider","id","published","detected","payload"),
}
SCHEMA = (
    "CREATE TABLE IF NOT EXISTS objects (kind TEXT, key TEXT, payload TEXT, saved TEXT, PRIMARY KEY(kind,key))",
    "CREATE TABLE IF NOT EXISTS v41_signals (scope TEXT, identity TEXT, mode TEXT, day TEXT, phase TEXT, observed TEXT, payload TEXT, result TEXT, PRIMARY KEY(scope,identity,mode,day,phase))",
    "CREATE TABLE IF NOT EXISTS v44_calibration(scope TEXT,mode TEXT,identity TEXT,day TEXT,observation TEXT,outcome TEXT,PRIMARY KEY(scope,mode,identity,day))",
    "CREATE TABLE IF NOT EXISTS v44_news_journal(scope TEXT,provider TEXT,id TEXT,published TEXT,detected TEXT,payload TEXT,PRIMARY KEY(scope,provider,id))",
    "CREATE INDEX IF NOT EXISTS v44_news_time ON v44_news_journal(scope,published)",
    "CREATE INDEX IF NOT EXISTS v44_calibration_date ON v44_calibration(scope,mode,day)",
)
UPSERT = "INSERT INTO objects(kind,key,payload,saved) VALUES(?,?,?,?) ON CONFLICT(kind,key) DO UPDATE SET payload=excluded.payload,saved=excluded.saved"

class StorageError(sqlite3.OperationalError):
    """Credential-free exception; never expose DSN or driver exception text."""

def validate_url(url):
    try:p=urlsplit(url)
    except ValueError:raise StorageError("Invalid PostgreSQL URI") from None
    if p.scheme not in {"postgres","postgresql"} or not p.hostname or parse_qs(p.query).get("sslmode",[]) not in (["require"],["verify-ca"],["verify-full"]):
        raise StorageError("MP_DATABASE_URL must be a PostgreSQL URI with sslmode=require, verify-ca or verify-full.")

class Connection:
    def __init__(self,backend,conn):
        self.backend=backend;self.conn=conn;self.closed=False
    def _sql(self,sql):
        return sql.replace("?","%s") if self.backend.remote else sql
    def execute(self,sql,params=()):
        try:return self.conn.execute(self._sql(sql),params)
        except Exception:
            self.backend.failed=True
            self.close()
            raise StorageError("Research database operation failed") from None
    def executemany(self,sql,params):
        try:return self.conn.cursor().executemany(self._sql(sql),params)
        except Exception:
            self.backend.failed=True;self.close()
            raise StorageError("Research database operation failed") from None
    def __enter__(self):return self
    def __exit__(self,typ,value,tb):
        if self.closed:return False
        try:
            if typ is None:self.conn.commit()
            else:self.conn.rollback()
        except Exception:
            self.backend.failed=True
            raise StorageError("Research database commit failed") from None
        finally:self.close()
        return False
    def close(self):
        if self.closed:return
        self.closed=True
        try:
            if self.backend.remote:self.backend.pool.putconn(self.conn)
            else:self.conn.close()
        except Exception:self.backend.failed=True

class Backend:
    def __init__(self,path,url=""):
        self.path=Path(path);self.remote=bool(url);self.pool=None;self.ready=False;self.failed=False;self.lock=RLock()
        if url:
            validate_url(url)
            try:
                from psycopg_pool import ConnectionPool
                self.pool=ConnectionPool(url,min_size=0,max_size=4,timeout=8,
                    kwargs={"connect_timeout":5,"prepare_threshold":None},open=True)
            except Exception:raise StorageError("PostgreSQL pool unavailable; check requirements and private database configuration") from None
    def _connect(self):
        try:
            if self.remote:return self.pool.getconn(timeout=8)
            self.path.parent.mkdir(parents=True,exist_ok=True)
            return sqlite3.connect(self.path,timeout=10)
        except Exception:
            self.failed=True
            raise StorageError("Research database connection unavailable") from None
    def db(self):
        with self.lock:
            if not self.ready:
                with Connection(self,self._connect()) as db:
                    if not self.remote:db.execute("PRAGMA journal_mode=WAL")
                    for sql in SCHEMA:db.execute(sql)
                self.ready=True
        return Connection(self,self._connect())
    def close(self):
        if self.pool is not None:self.pool.close()
    def check(self):
        with self.db() as db:db.execute("SELECT 1").fetchone()
        self.failed=False

def merge_backup(source,backend):
    """Import known tables only, transactionally; existing destination rows win.
    Use only private, trusted backups. Never import credentials or price cache."""
    source=Path(source)
    if not source.is_file():raise StorageError("Backup file missing")
    if source.resolve()==backend.path.resolve() and not backend.remote:raise StorageError("Source equals destination")
    counts={}
    src=sqlite3.connect(source.resolve().as_uri()+"?mode=ro",uri=True)
    try:
        src.execute("PRAGMA trusted_schema=OFF")
        src.execute("BEGIN")
        existing={r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        with backend.db() as dst:
            for table,cols in TABLES.items():
                if table not in existing:continue
                fields=",".join(cols)
                cursor=src.execute(f"SELECT {fields} FROM {table}"+(" WHERE kind!='history'" if table=="objects" else ""))
                count=0
                while rows:=cursor.fetchmany(250):
                    dst.executemany(f"INSERT INTO {table}({fields}) VALUES({','.join('?' for _ in cols)}) ON CONFLICT DO NOTHING",rows)
                    count+=len(rows)
                counts[table]=count
    finally:src.close()
    return counts

def export_backup(backend,destination):
    """Consistent transaction snapshot of critical research records, not prices/tokens."""
    destination=Path(destination)
    if destination.exists():raise StorageError("Backup destination already exists")
    dst=sqlite3.connect(destination)
    try:
        with dst:
            for sql in SCHEMA:dst.execute(sql)
            with backend.db() as src:
                src.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY" if backend.remote else "BEGIN")
                for table,cols in TABLES.items():
                    fields=",".join(cols)
                    cursor=src.execute(f"SELECT {fields} FROM {table}"+(" WHERE kind!='history'" if table=="objects" else ""))
                    while rows:=cursor.fetchmany(250):
                        dst.executemany(f"INSERT INTO {table}({fields}) VALUES({','.join('?' for _ in cols)})",rows)
    except Exception:
        dst.close();destination.unlink(missing_ok=True);raise
    finally:dst.close()
    return destination
