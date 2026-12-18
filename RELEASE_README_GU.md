# MarketPilot V4 — Performance & Fresh Tick (18-12-2026)

## 1. Streamlit ImportError સુધારવા
સ્ક્રીનશૉટમાં app.py line 29 પર `from quality import ... corroboration` નિષ્ફળ છે.
મૂળ ZIPમાં function હાજર હતું. Deploy થયેલી quality.py જૂની અથવા module mismatch
હોવાની શક્યતા છે. નવી app.py હવે unique `mp_v4_quality.py` વાપરે છે.
બધા ZIP files એક જ releaseમાંથી copy કરો; ફક્ત app.py બદલશો નહીં.

- GitHub repositoryના app.py સાથે kite_live.py, mp_v4_quality.py,
  mp_v4_market.py, mp_v4_freshness.py, mp_v4_evidence.py, token_store.py,
  official_sources.py, universe500.py, requirements.txt અને data/config copy કરો.
- Existing secrets.toml, .env, બિનજાહેર token data, watchlist અને journal સાચવો;
  ખાલી templateથી existing data/bse500.csv, instrument_aliases.json કે filing_register.csv overwrite ન કરો.
- GitHub માં commit અને Streamlit Manage app → Reboot. Live Data tabમાં
  “Release: V4 Performance 2026-12-18” જુઓ. Import error ફરી આવે તો Manage app logs
  મોકલો; token/API secrets redact કરો.
- Local preflight: `python verify_release.py`; unit tests:
  `python -m unittest discover -s tests -v`.

## 2. Strict Zerodha prices
સત્ર માન્ય હોય ત્યારે instrument master automatically load થાય છે.
Cash/index master, exact symbols, BSE scrip codes, explicit index aliases અને
`data/instrument_aliases.json` support છે. ઉદાહરણ (તમારા Kite masterમાં
વાસ્તવિક symbol તપાસ્યા પછી જ): {"^MYINDEX":"NSE:NIFTY 50"}.
ખોટા indexના બદલે proxy ન આપશો; અર્થસરખું ન હોય તે alias પણ ન બનાવશો.
Unknown/ambiguous mapping અને API failure diagnosticsમાં આવે છે.
Current instrument masterમાં ન હોય તો Zerodha history શક્ય નથી; no Yahoo price fallback.
History requests ISTમાં window પ્રમાણે split થાય છે, 3 req/sec કરતાં ઓછી start rate
રાખવામાં આવે છે (એક process). Price history is not WebSocket live.
SDK timestamps convert host local time to IST at tick ingestion.

Nifty 500+BSE 500 જ subscribe થાય છે; BSE constituent CSV હજુ actual official
snapshot આપવી જરૂરી છે. 500 અથવા 501 securities supported. Index masterમાં
benchmarks હોવા છતાં આપમેળે additional index live subscriptions નથી.

## 3. Fundamental evidence
Profile અને statement retrieval timestamp અલગ છે. Financial statement reporting
period અને provider quarter/fiscal-year dates અલગ. Yahoo provider's original
update time આપતું નથી તો NOT DISCLOSED લખાય છે.
Optional data/filing_register.csv: ticker,period,published_at,source_url.
Ticker example ABC.NS, reporting period ISO date, published_at ISO-8601 with +05:30,
and actual NSE/BSE HTTPS source URL. V3 Fundamental sectionમાં metadata અને filing
register દેખાય છે; user supplied filing time મૂળ provider update time નથી.
Blank template includes no fabricated filing.

## 4. News
V3 Company News table shows published UTC, publisher, cross-source information.
Original article metadata verification: select a headline and paste the direct HTTPS
article URL from a supported publisher. Title, publication metadata, publisher match,
RSS publication time difference and explicit fact-verification status are shown.
No redirects/anti-bot bypass; unsupported/paywalled/unavailable sources remain unverified.
Matching metadata or headlines do not establish factual truth. Verify against actual
corporate filings and independent reliable sources before consequential decisions.

## 5. Performance / freshness
API Health Background Monitor and separate Docker worker removed. Old VPS worker may still run
as orphan; execute `docker compose down --remove-orphans` (do not use -v) then
`docker compose up -d --build`. Streamlit: Reboot app after all release files copied.
The manual Verify Access Token and actual WebSocket status are retained.
Select only one section from sidebar; inactive pages run no UI or scanner work.
Live quotes refresh 5s; automatic Common Score is opt-in (15s refresh, bounded batches).
Scanner works only on Market Scanner page; default 10s refresh, 20 stocks maximum per batch.
After approximately 3s the scanner yields between stocks; a single slow request can still take longer.
Detailed quote CSV, scanner diagnostics, skipped stocks and one selected chart are optional.
Daily historical candles cached 1 hour; intraday historical cache remains 180s.
Market calendar cached per minute; actual receive and exchange times are checked against real time.
0–60 seconds inclusive is fresh. Fresh quote and fresh actual traded price are separate.
If trade >60s or unavailable, display fresh quote but block live price scoring; no invented trade.
Candle validity checks the actual trade timestamp and matching minute bucket, not the bar start age.
The scanner reacquires current ticks after network calls. Closed market/disconnected feeds are not live.
Scores retain analysis timestamp; scanner Live LTP and last computed Price are separate.
No Yahoo price fallback; NSE/BSE subscribed scope unchanged.
Streamlit Community Cloud sleep behavior unchanged.

## 6. Validation
The packaged tests check the new helper import, exact/ambiguous mapping, IST conversion,
16-hour stale candle rejection, history chunking, missing dates, source metadata,
nullable ranks, 60-second boundary, previous-minute bars and hidden-page execution guards. No real account, internet article, exchange,
Docker deployment or Streamlit runtime test was performed in this environment.
