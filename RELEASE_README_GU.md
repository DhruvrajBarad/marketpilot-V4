# MarketPilot V5.1.1 – Production responsiveness

Primary entry: app.py. See V511_PRODUCTION_FIXES_GU.md for the incremental
changes after live V5.1 testing. Preserve private Streamlit Secrets, the
existing BSE index membership file, and durable research store.
Run: python verify_release.py; python -m unittest discover -s tests -q.
Production deployment and runtime testing of this follow-up must be verified
separately. No order placement or Yahoo price fallback.
