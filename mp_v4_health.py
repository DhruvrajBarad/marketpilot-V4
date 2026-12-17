"""REST monitor independent of Streamlit reruns; worker mode for an always-on host."""
import json
import os
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from token_store import load_kite_session
from kite_live import make_kite

DATA = Path(__file__).resolve().parent / "data"
STATUS = DATA / "rest_health.json"

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def probe(api_key, token_loader=load_kite_session, kite_factory=make_kite):
    start = time.monotonic()
    status = "NOT_CONFIGURED"
    try:
        if api_key:
            session = token_loader(api_key)
            token = session.get("access_token")
            if not token:
                status = "LOGIN_REQUIRED"
            else:
                kite_factory(api_key, token).profile()
                status = "OK"
    except Exception as exc:
        status = "LOGIN_REQUIRED" if type(exc).__name__ == "TokenException" else "FAILED: " + type(exc).__name__
    return {"status":status, "checked":utc_now(), "latency_ms":round((time.monotonic()-start)*1000)}

def write_status(row, path=STATUS):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".health-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(row, out)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def read_status(path=STATUS, now=None):
    try:
        row = json.loads(path.read_text(encoding="utf-8"))
        stamp = datetime.fromisoformat(row["checked"])
        age = ((now or datetime.now(timezone.utc))-stamp).total_seconds()
        if not 0 <= age <= 150:
            row["status"] = "MONITOR_STALE"
        row["report_age_s"] = round(age)
        return row
    except (OSError, ValueError, TypeError, KeyError):
        return {"status":"WAITING_FOR_MONITOR"}

class Monitor:
    def __init__(self, api_key, interval=60):
        self.api_key = api_key
        self.interval = interval
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self.run, name="marketpilot-rest-health", daemon=True)
    def start(self):
        self._thread.start()
        return self
    def run(self):
        while not self._stop.is_set():
            self._wake.clear()
            row = probe(self.api_key)
            try:
                write_status(row)
            except OSError:
                pass
            self._wake.wait(self.interval)
    def check_now(self):
        self._wake.set()
    def stop(self):
        self._stop.set()
        self._wake.set()

if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv(Path(__file__).resolve().parent / ".env")
    Monitor(os.environ.get("KITE_API_KEY", "")).run()
