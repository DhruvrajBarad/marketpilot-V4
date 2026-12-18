"""Pre-deployment consistency checker; does not connect or start the app."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

root = Path(__file__).resolve().parent
manifest = json.loads((root/"RELEASE_MANIFEST.json").read_text())
failures = []
for name, digest in manifest["sha256"].items():
    path = root/name
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        failures.append(name)
if failures:
    print("Missing or mixed release files:", ", ".join(failures))
    sys.exit(1)
print("Release:", manifest["release"], "— source checksums match.")
missing = [m for m in ("pandas","numpy","streamlit","kiteconnect","requests","yfinance","openpyxl","cryptography","dotenv","exchange_calendars") if importlib.util.find_spec(m) is None]
if missing:
    print("Runtime dependencies not installed:", ", ".join(missing))
    print("Install requirements.txt before running Streamlit.")
    sys.exit(2)
from mp_v4_quality import utc_now, news_metadata, tick_ages, corroboration
from mp_v4_market import resolve_instrument
from mp_v4_evidence import provider_dates
from mp_v4_freshness import evaluate_tick, candle_matches_fresh_trade
from mp_v4_oneclick import OneClickReport, build_universe, full_report
from mp_v4_auto_analysis import AutoAnalysisController, AutoAnalysisRun
from mp_v4_analysis_core import integrated_score_v3, master_score_v4
from mp_v4_trade_report import levels, build_shortlist, historical_shortlist, make_excel
from mp_v4_session import TradingCalendar
from mp_v4_disk_cache import DiskCache
from mp_v4_postmarket import PostMarketRun
from mp_v4_auto_ui import render_master_report
print("Helper imports: OK")
