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
missing = [m for m in ("pandas","numpy","streamlit","kiteconnect","requests","yfinance","openpyxl","cryptography","dotenv","exchange_calendars","onnxruntime","tokenizers","huggingface_hub","psycopg","psycopg_pool") if importlib.util.find_spec(m) is None]
if missing:
    print("Runtime dependencies not installed:", ", ".join(missing))
    print("Install requirements.txt before running Streamlit.")
    sys.exit(2)
from mp_private_access import make_verifier, verify_password, session_is_valid
from mp_v4_quality import utc_now, news_metadata, tick_ages, corroboration
from mp_v4_market import resolve_instrument
from mp_v4_evidence import provider_dates
from mp_v4_freshness import evaluate_tick, candle_matches_fresh_trade
from mp_v4_oneclick import OneClickReport, build_universe, full_report
from mp_v4_auto_analysis import AutoAnalysisController, AutoAnalysisRun
from mp_v4_analysis_core import integrated_score_v3, master_score_v4, sector_index_for
from mp_v4_trade_report import levels, build_shortlist, historical_shortlist, make_excel
from mp_v4_session import TradingCalendar
from mp_v4_disk_cache import DiskCache
from mp_v4_postmarket import PostMarketRun
from mp_v4_auto_ui import render_master_report
from mp_v41_research import enrich_technical, news_assessment
from mp_v41_fundamental import assess
from mp_v41_filings import financial_record, parse_xbrl
from mp_v41_signal_validation import SignalArchive, walk_forward
from mp_v41_technical_baseline import technical_records, cached_baseline
from mp_v42_exchange import ExchangeSources
from mp_v42_finbert import load_finbert
from mp_v42_replay import replay
from mp_v43_stable import SwingResearchRun, IntradayResearchRun, StablePostRun, finalized_bars
from mp_v44_calibration import Calibration, evaluate
from mp_v44_news_journal import NewsJournal, parse_rss
from mp_v44_events import EventMixin
from mp_v45_storage import Backend,merge_backup,export_backup
from mp_v45_historical import observations,start_job
from mp_v47_research import medium_term, evidence_review
from mp_v47_cache import warm_intraday, read, save
from mp_v47_provider import ProviderGuard
from mp_v48_calibration import AdaptiveCalibration, evaluate_live, outcome, capture_frame
from mp_v49_history import AuditedCalibration, validate_observation, shadow_outcome, validate_shadow_record
from mp_v50_simple import SimpleLiveRun, SimplePostRun, simple_score, simple_technical
from mp_v50_ui import render
from mp_v51_identity import identity_match,alert_severity,series_of
print("Helper imports: OK")
