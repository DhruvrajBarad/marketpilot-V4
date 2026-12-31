# V4.9.1 Owner-only Security Edition

**Deploy કરતાં પહેલાં [V491_OWNER_SECURITY_GU.md](V491_OWNER_SECURITY_GU.md) વાંચીને MP_APP_PASSWORD_HASH સેટ કરો. Hash વગર એપ ખુલશે નહીં.**

# V4.9.1 update

નવા version માટે પહેલા [V491_QUALITY_SPEED_GU.md](V491_QUALITY_SPEED_GU.md) જુઓ. મૂળ audit: [V49_RESEARCH_AUDIT_GU.md](V49_RESEARCH_AUDIT_GU.md). અગાઉની V4.8 અને મૂળ setup સૂચનાઓ નીચે જાળવેલી છે.

# MarketPilot V4.8 — Forward Outcome Monitoring & Adaptive Weightage

**પ્રથમ [V48_FORWARD_MONITORING_GU.md](V48_FORWARD_MONITORING_GU.md) વાંચો.** V4.8ના validated adaptive weightage નિયમો અગાઉની guidesના calibration defaultsને supersede કરે છે. V4.7 research માટે [V47_RESEARCH_QUALITY_GU.md](V47_RESEARCH_QUALITY_GU.md).

**નવી આવૃત્તિ માટે પ્રથમ [V46_REPORT_FIRST_GU.md](V46_REPORT_FIRST_GU.md) વાંચો.** Persistent storage માટે [V45_STORAGE_CALIBRATION_GU.md](V45_STORAGE_CALIBRATION_GU.md). V4.4 news setup માટે [V44_NEWS_CALIBRATION_GU.md](V44_NEWS_CALIBRATION_GU.md). નીચેની જૂની આવૃત્તિની setup સૂચનાઓ હજુ લાગુ પડે છે; V4.4માં news catch-up અને validationનાં ફેરફારોને પ્રાથમિકતા.

# MarketPilot V4.3 — Completed-Candle Mode-wise Master Report

**V4.3: પ્રથમ [V43_MODE_RESEARCH_GU.md](V43_MODE_RESEARCH_GU.md) વાંચો.** નીચેની જૂની V4.2 scoring/refresh/entry સૂચનાઓ કરતાં V4.3 દસ્તાવેજને પ્રાથમિકતા આપો.

**V4.2:** [V42_AUTOMATIC_RESEARCH_GU.md](V42_AUTOMATIC_RESEARCH_GU.md) માં automatic NSE/BSE evidence, default FinBERT ONNX અને historical replay સમજાવ્યાં છે. જૂની V4.1 સૂચનાઓ કરતાં V4.2 માર્ગદર્શન પ્રાથમિક છે.

**નવી આવૃત્તિ:** નવા evidence gates, mode-specific score, તમામ research factors અને offline validation માટે [V41_RESEARCH_GU.md](V41_RESEARCH_GU.md) વાંચો. નીચેની setup અને Live/Post Market workflow યથાવત્ છે.

આ releaseમાં **ફક્ત એક V4 Master Report સ્ક્રીન** છે. અગાઉના Market Scanner, V3 Integrated Analysis, Live Data, Single Stock + AI, Sector Strength, Risk Calculator, Backtesting, Trading Journal અને Guide tabs કાઢી નાખવામાં આવ્યા છે. Technical, Fundamental, News, Sector, rule-based AI consistency તથા internal integrated-coverage calculation backendમાં ચાલુ છે. જૂની આવૃત્તિની ZIP અલગ રાખવામાં આવી છે.

## એક વખતનો setup

- ZIP extract કરીને અંદરની MarketPilot_V4 directoryની તમામ files GitHub repository rootમાં મૂકો. Streamlit entry point app.py રાખો. Requirements install થવા દો અને Reboot કરો.
- Streamlit Secrets અથવા private .envમાં KITE_API_KEY, KITE_API_SECRET અને KITE_TOKEN_ENCRYPTION_KEY રાખો. Key એક વખત બનાવવા:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
- BSE 500 માટે **ખરેખર BSE 500ની constituent CSV** જરૂરી છે. Configured BSE500_CSV_URL (official/vendor-maintained trusted snapshot; supported URL domains as before), repoમાં data/bse500.csv, અથવા sidebarમાં CSV uploadમાંથી એક પસંદ કરો. Fileમાં 500 (અથવા index snapshot પ્રમાણે 501) distinct Symbol / Scrip Code / Security Code જોઈએ. Uploaded validated file server પર data/bse500_uploaded.csv તરીકે save કરવાનો પ્રયાસ થાય છે. Streamlit storage persistent હોવાની ખાતરી નથી; server reset પછી upload ફરી કરવો પડી શકે. Repository file/URL configured હોય તો સામાન્ય રીતે ફરી upload જરૂરી નથી. NSE 500 official Nifty Indices CSVથી મળે છે. Nifty listને BSE list તરીકે વાપરવામાં આવતી નથી.
- Optional EXCHANGE_CALENDAR_CSV_URL સેટ કરી શકાય છે. Normal calendar fallback provisional છે; special sessions માટે official calendar જરૂરી હોઈ શકે.

## Automatic Live / Post Market — નવું

- Market status automatic: configured exchange calendar CSV (local `data/exchange_calendar.csv` અથવા `EXCHANGE_CALENDAR_CSV_URL`) overrides, ત્યારબાદ NSE cash holiday list તથા XBOM exchange calendar. CSV columns: `date,status,open,close` (YYYY-MM-DD, OPEN/CLOSED, HH:MM, HH:MM). Special sessions માટે explicit official hours દાખલ કરો. Holiday API / library unavailable હોય ત્યારે weekday hours provisional છે, અને source reportમાં જણાવાય છે. Unknown special sessions ને regular live session તરીકે માનવામાં આવતાં નથી.
- Market closed (including pre-open / weekend / holiday): latest completed session પસંદ થાય છે. Daily OHLC અથવા last completed 15-minute candle + daily confirmation પરથી new technical analysis અને V4 score. Post Market LTP = that session's Zerodha daily close; not a live trade or indicative next-session opening price. Intraday reference 15-minute close અલગ હોઈ શકે. Session date / end IST / candle timestamp / report time દર્શાવાય છે. Last date missing, last 15-minute candle missing અથવા research unavailable હોય તો no final rank. No Yahoo price fallback.
- Session close પછી 2 minutes provider finalization માટે રાહ રાખવામાં આવે છે. Cacheમાં completed historical data only. Full universe initial download માટે Zerodha API calls (rate limited) અને external fundamentals/news માટે સમય જરૂરી છે. App ચાલુ રહે અને token valid હોય ત્યારે progress થાય છે.
- Lightweight local session clock checks every 15 seconds: market close થતાં WebSocket બંધ, automatic post-market worker; next open live worker, strict 60-second validation. No API health background monitoring. UI refresh Live Swing 30 s, Intraday 5 s, Post Market 30 s loading, 120 s settled (necessary to detect later phase / updated report). Background external research requires server process awake.
- SQLite cache: default `data/runtime_cache/marketpilot_v4.sqlite3`. Optional `MP_CACHE_DIR` in Secrets/.env for mounted durable disk. Per API-key hash / instrument / interval / completed session cache; latest valid daily history reused in live and post analysis. Cached history is revalidated against expected session. Latest completed-date cache replaces older records per instrument/interval. No token / API secret / portfolio holdings in report cache.
- Snapshot stored at intervals while ranked report is displayed; Post Market worker also checkpoints changed ranked snapshots even if UI is closed while server stays awake. After restart and saved Zerodha authorisation, last saved mode-specific report available as SAVED SNAPSHOT, not live or new analysis. User presses Generate for fresh calculation (daily login required). Snapshots of partial progress may be saved if some stocks are ranked; unranked rows remain visible. Cache persistence across actual Streamlit Cloud instance replacement requires durable storage; local file survival cannot be guaranteed on ephemeral hosting. Docker setup already mounts /app/data; backup cache if required.
- POST MARKET shortlist is marked LAST CLOSE / POST MARKET WATCHLIST, not confirmed live trade. The next session rebuilds mode-specific completed research; LIVE entry requires fresh ticks. Existing ATR calculations, two stops and targets remain unchanged. Research uses latest available data, not a point-in-time backtest or prediction.

## દરરોજ ઉપયોગ

1. Zerodha Login / Authorise અને જરૂરી 2FA પૂર્ણ કરો. Zerodha callback મળતાં report button OAuth request token exchange અને encrypted storage પણ કરે છે. પહેલેથી saved access token હોય તો ફરી Generate સમયે જરૂરી verification થાય છે. Expired token હોય તો Zerodha Login ફરી કરવો.
2. Default Swing છે; Intraday જોઈએ તો sidebarમાં report mode બદલો (નવો mode ત્યારે જ લાગુ પડે જ્યારે Generate દબાવો; ત્યાં સુધી અગાઉના modeનો report છુપાવી દેવાય છે).
3. મુખ્ય screenમાં **Generate V4 Report — NSE 500 + BSE 500** એક જ વાર દબાવો. અલગ Load Instruments, Start Live Quotes, Run Scanner, V3 અથવા Generate Master buttons નથી. એક click બંને lists validate કરે, Zerodha master map કરે અને market status મુજબ Live socket અથવા Post Market Zerodha Historical workers શરૂ કરે છે. Same authorised session, unchanged mapping and same modeમાં વારંવાર click કરવાથી ફરી socket/worker શરૂ થતો નથી.
4. Fresh market trade મળતાં mapped constituents માટે history warm-up તથા Fundamental/News research શરૂ થાય છે. Sector historical data મળે પછી ગણાય છે. Technical scoring માત્ર તે stockના fresh trade/candle પરથી થાય છે. LIVE report 5 secondsએ refresh થાય છે; Post Marketનું loading refresh 30 seconds અને settled refresh 120 seconds છે.
5. Reportમાં બંને indexના **બધા constituent rows** જોવા મળે છે, જેમાં unmapped, no tick, stale, pending અથવા insufficient data rows પણ સામેલ છે. Duplicate/ambiguous tokens ક્યારેય silent રીતે collapse નથી થતા. Exchange filter માત્ર view માટે છે; CSV/Excel સંપૂર્ણ constituent list આપે છે.
6. LIVE modeમાં Final Rank માટે fresh and full-coverage rows; POST MARKET modeમાં calendar મુજબની છેલ્લી પૂર્ણ sessionની verified-date candles અને full coverage જરૂરી છે. Partial researchમાં component/analysis status દેખાય, final score અથવા recommendation નહીં. 60 seconds સુધીના eligible live trade fresh; exchange, receipt અને trade time અલગ ચકાસાય છે. Historical અથવા stale quoteનું "Live LTP" ખાલી રહે છે; જૂનું last received LTP માત્ર diagnosticsમાં છે.
7. Download full V4 report (CSV) current snapshot આપે છે. Buy Shortlist CSV અલગ download થાય છે. Optional Excelમાં V4 Master Report અને Buy Shortlist એમ બે worksheets છે. Refresh overhead ઘટાડવા 30-second timestamped workbook cache છે, mode / shortlist membership બદલાતાં cache ફરી બને છે. Diagnostics optional checkboxથી timestamps/mapping/source/coverage જોઈ શકાય છે.
8. Stop Report/Logoutથી live service બંધ થાય છે. App માત્ર research કરે છે, કોઈ order placement/modification/cancellation API ઉપલબ્ધ નથી.

## Mode-wise Buy Shortlist (એક જ સ્ક્રીન)

V4 reportના વર્તમાન LIVE, COMPLETE, fully ranked અને exact STRONG BUY અથવા BUY WATCH rowsમાંથી automatic shortlist બને છે. NSE તથા BSEના સમાન symbol અલગ exchange પ્રમાણે જ દેખાય છે. Main reportની view filters shortlistને અસર કરતી નથી. Current mode દરેક row અને download filenameમાં હોય છે.

- Buy Price = selected-modeની analysed candleનો close; તે ચોક્કસ execution ભાવ નહીં, એક reference છે. Latest trade LTP અને તેની IST timestamp અલગ છે. Trade, quote અને receive timestamps માટે 60 seconds inclusive rule લાગુ છે.
- Intraday: 15-minute candles અને daily trend confirmation; SL1 = 1 ATR, SL2 = ઓછામાં ઓછું 1.5 ATR અથવા supportથી 0.15 ATR નીચે, જો lower support હોય.
- Swing: daily candles; SL1 = 1.5 ATR, SL2 = ઓછામાં ઓછું 2 ATR અથવા supportથી 0.15 ATR નીચે, જો lower support હોય.
- R = Buy Price − SL2. શરૂઆતનાં scenarios 2R અને 3R છે. નજીકનું resistance હોય તો T1 તેની નીચે cap થાય; T2 breakout પર આધારિત છે. SL1 tight અને SL2 wider alternative છે; બંનેને એકસાથે order તરીકે ન લેવું. ₹0.01 precision માત્ર report માટે છે, actual exchange tick-size અથવા order validation નહીં.
- Risk per Share (SL2), Reward/Risk T1 & T2, V4 Score, Report IST, Mode અને Plan Status પણ દેખાય છે. BUY WATCHમાં confirmation pending; LTP entryથી 0.25 ATR કરતાં વધારે દૂર હોય તો PRICE MOVED, SL1 સુધી નીચે કે T1 સુધી ઉપર પહોંચી જાય તો reassessment warning. Invalid / nonpositive / unavailable levels blank, fabricated values નહીં.
- LIVE socket disconnected હોય ત્યારે **LAST VALIDATED** shortlist માત્ર આ જ authenticated active runના અગાઉના ranked reportમાંથી મળે છે. તે snapshotનો LTP/Trade IST/Report IST જાળવે છે, દરેક row પર HISTORICAL ONLY status છે; તે current BUY signal નથી. Fresh market દરમિયાન historical fallback નહીં. જો prior validated shortlist ન હોય (first login, Stop, server restart, નવા mode અથવા generation), તો historical shortlist ખાલી છે. LIVE in-memory fallback separately remains historical; latest ranked report also checkpoints to SQLite as described above.
- Targets volatility આધારિત scenarios છે, સફળતાની શક્યતા કે return guarantee નથી. Price gap, slippage, liquidity, market announcements, actual lot/tick-size અને વ્યક્તિગત risk limits independent રીતે ધ્યાનમાં લેવા જરૂરી છે. Stop price એ guaranteed execution ન હોય. Brokerage/taxes અથવા order execution આ reportમાં ગણાતા નથી.
- [SEBI Investor — factors to consider before investing](https://investor.sebi.gov.in/investment-thingsbeforeinv.html).

## આ ગણતરીઓ અને મર્યાદા

- V4.1 weights (Technical/Fundamental/Sector/News): Intraday 55/10/20/15%; Swing 30/35/25/10%. Rule-based consistency અને liquidity/event risk અલગ gates છે. V3 calculation internal coverage check તરીકે રહે છે, કોઈ separate V3 report/column નથી. Full rank requires available research components and gate V4 coverage >=70%, integrated coverage >=80%.
- Price/candles Zerodha-only. Swing fresh daily OHLCV; Intraday 15-minute aggregation over actual WebSocket 1-minute candles (forming candle partial હોઈ શકે). Historical prices warm-up/sector/index confirmation માટે છે, live તરીકે રજૂ નથી થતા.
- Official filing manifests / conservative XBRL parsing preferred; yfinance fundamental-only fallback clearly marked. Financial reporting period, provider update when available, and retrieval time separate. News identity, timestamp, source, event and context/negation rules; default cached FinBERT ONNX model; no silent rules fallback. Independent factual verification not implied. Sector/broad index uses completed Zerodha history. No per-stock automatic generative AI or order recommendations beyond the rule-based score classifications.
- Internal caches: fundamentals 6h, news 15m, sector 1h; failures retried after 5min. No API health background monitor. Workers start/continue while the Streamlit process and authorised market session are running. Steamlit server sleep/restart stops the process. A valid token cannot bypass broker daily login requirements.
- Full universe report row generation is immediate after mapping, but obtaining history and external research for ~1000 stocks takes time. Not guaranteed that all constituents simultaneously have fresh ticks and complete research; unranked rows stay in the same report with explicitly unavailable status. No fabricated scores, no Yahoo price fallback.
- Actual BSE count depends on official snapshot (500–501 allowed). NSE and BSE listings with the same trading symbol are separate exchange instruments. Unmapped/ambiguous rows are reported without substitution.

## Verification
From the extracted project root:
    python -m compileall -q .
    python -m unittest discover -s tests -v
    python verify_release.py

74 automated regression tests passed, including 1,000 synthetic constituent rows, one-click subscription, both exchanges, idempotent repeat click, partial BSE rejection, missing and ambiguous mapping, duplicate-token protection, current live rank gate, stale-price suppression, quiet-constituent enrichment, full 1,000-row export, single-screen navigation, selected mode, level geometry, exact shortlist classification, 60-second boundary, snapshot isolation, dual worksheet export and technical level propagation. ZIP integrity and checksums validated. Tests use synthetic market data and mocked connections; actual Streamlit UI/mobile/browser, real Zerodha account and provider calls require deployment testing. Runtime dependencies are not all installed in the local verification environment.
