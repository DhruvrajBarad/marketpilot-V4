# MarketPilot V4.5 — Research Calibration અને Persistent Storage

## 1. એક વખત Streamlit Cloud storage setup

Streamlit Cloud પર એપ ફરીથી deploy/restart થાય તો સ્થાનિક SQLite file સુરક્ષિત રીતે જળવાઈ રહે તેવી ગેરંટી નથી. V4.5 managed PostgreSQL database (ઉદાહરણ Neon અથવા Supabase; તમારી જરૂર મુજબ account/plan) સાથે જોડાય છે. DBમાં tables app જાતે બનાવે છે. Zero maintenance અથવા free-forever હોવાની ગેરંટી નથી; provider limits, quota, automated backup અને data retention ચકાસો.

1. તમારા પોતાના managed PostgreSQL database projectમાં MarketPilot માટે dedicated database અને write/create table access ધરાવતો dedicated user બનાવો.
2. Providerનો **private TLS PostgreSQL URI** મેળવો. IPv4/IPv6 connectivity Streamlit host સાથે સુસંગત હોવી જરૂરી છે. Providerની સૂચવેલી direct અથવા pooled connection string લો; certificate અને root CA setup provider અનુસાર કરો. `sslmode=verify-full` પસંદ કરો જ્યાં ઉપલબ્ધ હોય; `sslmode=require` encryption minimum છે, પરંતુ identity verification નથી.
3. Streamlit Community Cloud → Manage app → Settings → Secrets માં હાલના Zerodha secretsને જાળવી આ settings ઉમેરો. નીચેનો URI માત્ર placeholder છે, વાસ્તવિક password અહીં અથવા GitHubમાં ન મૂકો:

```toml
MP_DATABASE_URL = "postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=verify-full"
MP_REQUIRE_DURABLE_STORAGE = "1"
MP_NEWS_RETENTION_DAYS = "0"
MP_CALIBRATION_AUTO_APPLY = "0"
```

4. ZIPના બધા નવા source files GitHub repositoryમાં replace કરો. `requirements.txt` સહિત નવી files commit કરીને Streamlit app reboot કરો. `MP_REQUIRE_DURABLE_STORAGE=1` સાથે DB unavailable હોય તો app ખોટી રીતે local DBમાં લખવાનું શરૂ નહીં કરે. Settings → Research storage & private backup → Verify saved-data storage.
5. જો તે જ server પર અગાઉની `data/runtime_cache/marketpilot_v4.sqlite3` હજી હાજર હોય તો પ્રથમ connection વખતે known tablesમાંથી missing records transactionally migrate થાય છે. Destination records overwrite નહીં થાય; મૂળ SQLite file untouched. જૂનું ephemeral server data અગાઉ જ ખોવાયું હોય તો તે આપમેળે પુનઃપ્રાપ્ત થઈ શકતું નથી.
6. App ને private રાખો. Backupમાં personal research અને saved reports છે; Zerodha API secret/access token અથવા DB password સામેલ નથી. Daily Zerodha authentication યથાવત્.

VPS/Docker માટે `docker-compose.yml` ના named volumeથી local SQLite ચાલુ રહેશે. `MP_CACHE_PERSISTENT=1` ફક્ત વાસ્તવિક durable volume માટે જ વાપરો. Streamlit Cloud પર આ flag મૂકી દેવાથી persistence મળતી નથી.

## 2. Backup અને restore

Sidebar → Research storage & private backup → Prepare private research backup → Download. Restore માટે current report Stop કરો, તમારા પોતાના trusted MarketPilot SQLite backupને upload કરો, Merge missing records. Existing rows overwrite નહીં થાય. UI limit 100 MB. મોટા DB માટે providerનું backup અથવા CLI:

```bash
python storage_v45.py backup my_private_backup.sqlite3
python storage_v45.py restore my_private_backup.sqlite3
```

CLIમાં private `.env` અથવા environment `MP_DATABASE_URL` વાપરે છે; local modeમાં `MP_CACHE_DIR`. Backupમાં archive, news cursor, urgent events, captured observations/outcomes, calibration reports, technical experiment checkpoint, saved BSE CSV અને report state આવે છે. Large rolling historical candles local cacheમાં જ રહે છે (restart પછી Zerodha પરથી ફરી મેળવે છે). Default news retention indefinite; positive MP_NEWS_RETENTION_DAYS આપી explicit prune policy પસંદ કરી શકો. Storage quotas monitor કરવી. Backup plaintext research records ધરાવે છે; private storage અને encryption-at-rest policy પસંદ કરો. Older archives before V4.5 that were pruned cannot be reconstructed.

Persistent DB sleeping Streamlit processને જાગતો રાખતો નથી. News while app running અને previous cursor પરથી finite RSS/official archive catch-up યથાવત્; provider દરેક missed headline પરત આપે તે જરૂરી નથી. True continuous news ingestion requires always-on deployment; named volume or PostgreSQL preserves progress, neither generates news while server stopped.

## 3. Zerodha historical technical experiment

Generate V4 Report, market close બાદ initial historical warm-up થવા દો. Reportમાં **Long-term Zerodha technical calibration** → Show / run historical calibration → sample size → Start / resume. Swing/Intraday માટે અલગ experiment; 30 / 60 / 120 / 250 / 1000 mapped listings સુધી, known shared ISIN dedup અને exchange-balanced deterministic sample. Default 60. Actual API coverage/mapping limitsને કારણે requested sample કરતાં ઓછા valid data થઈ શકે. બધા sharesનો normal V4 report પૂર્વવત્.

- Swing: 3 વર્ષ સુધી daily candles; signal prior completed session, next open hypothetical entry, 10-session close return.
- Intraday: 1 વર્ષ સુધી 15m candles; regular 09:45 bar completes 10:00, hypothetical entry 10:15, same-day final completed 15m close. Complete 25-bar grids only.
- Baseline trend/momentum/volume = 40/35/25 (separate experimental model). Candidate weight shifts ±10 points, technical threshold 60/65/70/75, ATR% cap and entry gap threshold tested. This is **not** the app's Technical / Fundamental / Sector / News Common Score optimization.
- Completed candles only. Features computed using information through signal candle. Gap/ATR risk filter, detected price discontinuities >35%, available known corporate-action dates and missing session grids exclude unreliable observations. Actual prices idealized opening fill, no slippage, brokerage/tax, target/SL modeling or portfolio equity curve in this experiment.
- Training 50%, validation 25%, holdout 25% by distinct trading dates; boundary-crossing labels purged. At least 600 observations, 120 dates over ≥180 days, sufficient selected entries/dates per partition. Validation chooses one candidate; holdout locked, minimum +0.10 percentage points paired difference and positive 90% block lower bound. Otherwise baseline retained.
- Checkpoint each listing separately; resume the fixed experiment after restart/market opens. Missing listings retry, completed listings not downloaded again. Historical job stops at market open or Stop Report/mode switch; reselect mode and Resume after close. No auto-run or extra background API health monitor. Uses shared historical request rate limiter. Large samples take time.
- Longer historical candles can repair unresolved, genuinely captured live multi-factor observations with missing rolling price windows; no new fake feature observations. Known corporate actions exclude repairs.
- Output explicitly SHADOW ONLY. No historical technical candidate is written into live Common Score or automatic trading. No second optimization against the same completed holdout.

## 4. Full multi-factor research weightage calibration

Prior V4.4 live collector remains: actual qualified live observations, timestamped evidence, future fixed-horizon returns from Zerodha, independent chronological train/validation/holdout. Baseline remains until genuine observations pass safeguards. In V4.5 all collected evidence persists in managed DB. Candidate activation remains off by default. If actual historical point-in-time Technical, Fundamental, Sector, News and Risk observations with source/time evidence already exist, use the bundled `calibrate_history_v44.py` offline script described in V44_NEWS_CALIBRATION_GU.md. Never attach current news/fundamentals to past dates. Supplied data not independently verified; offline shadow results are not applied. To persist the supplied study and resolved observations, add `--persist-shadow` to the existing CLI command with private database and KITE_API_KEY environment configured. This writes a separate unverified shadow namespace; it does not alter the live calibration profile.

## 5. Real-world limitations

Historical candles are available through authenticated Zerodha historical API, but cap/coverage depend on subscription and instrument. No user's live account or managed PostgreSQL credentials were available to validate the real connection in this build environment. Tests use synthetic/mocked candles and local SQLite; no investment performance claim. Unknown past delistings, changing membership, unadjusted corporate actions, market depth/spread history and point-in-time filings/news mean complete historical multi-factor calibration cannot be invented. Need genuine vintage archive or months of forward observations. Today's current constituents imply survivorship/selection bias. Library/official exchange calendar coverage may be incomplete; provisional holidays can exclude samples. No guaranteed future success.

References:
- Zerodha historical candle API: https://www.kite.trade/docs/connect/v3/historical/
- Neon TLS connection guidance: https://neon.com/docs/connect/connect-securely
