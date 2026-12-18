# MarketPilot V4 — One-Click Live Master Report

આ releaseમાં **ફક્ત એક V4 Master Report સ્ક્રીન** છે. અગાઉના Market Scanner, V3 Integrated Analysis, Live Data, Single Stock + AI, Sector Strength, Risk Calculator, Backtesting, Trading Journal અને Guide tabs કાઢી નાખવામાં આવ્યા છે. Technical, Fundamental, News, Sector, rule-based AI consistency તથા internal integrated-coverage calculation backendમાં ચાલુ છે. જૂની આવૃત્તિની ZIP અલગ રાખવામાં આવી છે.

## એક વખતનો setup

- ZIP extract કરીને અંદરની MarketPilot_V4 directoryની તમામ files GitHub repository rootમાં મૂકો. Streamlit entry point app.py રાખો. Requirements install થવા દો અને Reboot કરો.
- Streamlit Secrets અથવા private .envમાં KITE_API_KEY, KITE_API_SECRET અને KITE_TOKEN_ENCRYPTION_KEY રાખો. Key એક વખત બનાવવા:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
- BSE 500 માટે **ખરેખર BSE 500ની constituent CSV** જરૂરી છે. Configured BSE500_CSV_URL (official/vendor-maintained trusted snapshot; supported URL domains as before), repoમાં data/bse500.csv, અથવા sidebarમાં CSV uploadમાંથી એક પસંદ કરો. Fileમાં 500 (અથવા index snapshot પ્રમાણે 501) distinct Symbol / Scrip Code / Security Code જોઈએ. Uploaded validated file server પર data/bse500_uploaded.csv તરીકે save કરવાનો પ્રયાસ થાય છે. Streamlit storage persistent હોવાની ખાતરી નથી; server reset પછી upload ફરી કરવો પડી શકે. Repository file/URL configured હોય તો સામાન્ય રીતે ફરી upload જરૂરી નથી. NSE 500 official Nifty Indices CSVથી મળે છે. Nifty listને BSE list તરીકે વાપરવામાં આવતી નથી.
- Optional EXCHANGE_CALENDAR_CSV_URL સેટ કરી શકાય છે. Normal calendar fallback provisional છે; special sessions માટે official calendar જરૂરી હોઈ શકે.

## દરરોજ ઉપયોગ

1. Zerodha Login / Authorise અને જરૂરી 2FA પૂર્ણ કરો. Zerodha callback મળતાં report button OAuth request token exchange અને encrypted storage પણ કરે છે. પહેલેથી saved access token હોય તો ફરી Generate સમયે જરૂરી verification થાય છે. Expired token હોય તો Zerodha Login ફરી કરવો.
2. Default Swing છે; Intraday જોઈએ તો sidebarમાં report mode બદલો (નવો mode ત્યારે જ લાગુ પડે જ્યારે Generate દબાવો).
3. મુખ્ય screenમાં **Generate V4 Report — NSE 500 + BSE 500** એક જ વાર દબાવો. અલગ Load Instruments, Start Live Quotes, Run Scanner, V3 અથવા Generate Master buttons નથી. એક click બંને lists validate કરે, Zerodha master map કરે, mapped instruments subscribe કરે અને automatic workers શરૂ કરે છે. Same authorised session, unchanged mapping and same modeમાં વારંવાર click કરવાથી ફરી socket/worker શરૂ થતો નથી.
4. Fresh market trade મળતાં mapped constituents માટે history warm-up તથા Fundamental/News research શરૂ થાય છે. Sector historical data મળે પછી ગણાય છે. Technical scoring માત્ર તે stockના fresh trade/candle પરથી થાય છે. Report 5 secondsએ આપમેળે refresh થાય છે.
5. Reportમાં બંને indexના **બધા constituent rows** જોવા મળે છે, જેમાં unmapped, no tick, stale, pending અથવા insufficient data rows પણ સામેલ છે. Duplicate/ambiguous tokens ક્યારેય silent રીતે collapse નથી થતા. Exchange filter માત્ર view માટે છે; CSV/Excel સંપૂર્ણ constituent list આપે છે.
6. Final Rank, common score તથા recommendation ફક્ત fresh and full-coverage rows માટે દર્શાય છે. Partial researchમાં component/analysis status દેખાય, final score અથવા recommendation નહીં. 60 seconds સુધીના eligible live trade fresh; exchange, receipt અને trade time અલગ ચકાસાય છે. Historical અથવા stale quoteનું "Live LTP" ખાલી રહે છે; જૂનું last received LTP માત્ર diagnosticsમાં છે.
7. Download full V4 report (CSV) current snapshot આપે છે. Optional Excel download એક જ V4 worksheetમાં તમામ constituents આપે છે, refresh overhead ઘટાડવા 30-second timestamped cache છે. Diagnostics optional checkboxથી timestamps/mapping/source/coverage જોઈ શકાય છે.
8. Stop Live/Logoutથી live service બંધ થાય છે. App માત્ર research કરે છે, કોઈ order placement/modification/cancellation API ઉપલબ્ધ નથી.

## આ ગણતરીઓ અને મર્યાદા

- V4 weights: Technical 30%, Fundamental 25%, News 20%, Sector 15%, rule-based consistency 10%. V3 calculation internal coverage check તરીકે રહે છે, કોઈ separate V3 report/column નથી. Full rank requires available research components and gate V4 coverage >=70%, integrated coverage >=80%.
- Price/candles Zerodha-only. Swing fresh daily OHLCV; Intraday 15-minute aggregation over actual WebSocket 1-minute candles (forming candle partial હોઈ શકે). Historical prices warm-up/sector/index confirmation માટે છે, live તરીકે રજૂ નથી થતા.
- Fundamentals provider reporting data (yfinance), original provider update timestamp may not exist. News targeted RSS / keyword-based assessment, publication/source metadata; independent factual verification not implied. Sector/broad index uses completed Zerodha history. No per-stock automatic generative AI or order recommendations beyond the rule-based score classifications.
- Internal caches: fundamentals 6h, news 30m, sector 1h; failures retried after 5min. No API health background monitor. Workers start/continue while the Streamlit process and authorised market session are running. Steamlit server sleep/restart stops the process. A valid token cannot bypass broker daily login requirements.
- Full universe report row generation is immediate after mapping, but obtaining history and external research for ~1000 stocks takes time. Not guaranteed that all constituents simultaneously have fresh ticks and complete research; unranked rows stay in the same report with explicitly unavailable status. No fabricated scores, no Yahoo price fallback.
- Actual BSE count depends on official snapshot (500–501 allowed). NSE and BSE listings with the same trading symbol are separate exchange instruments. Unmapped/ambiguous rows are reported without substitution.

## Verification
From the extracted project root:
    python -m compileall -q .
    python -m unittest discover -s tests -v
    python verify_release.py

52 automated regression tests passed, including 1,000 synthetic constituent rows, one-click subscription, both exchanges, idempotent repeat click, partial BSE rejection, missing and ambiguous mapping, duplicate-token protection, current live rank gate, stale-price suppression, quiet-constituent enrichment, full 1,000-row export and single-screen navigation. ZIP integrity and checksums validated. Tests use synthetic market data and mocked connections; actual Streamlit UI/mobile/browser, real Zerodha account and provider calls require deployment testing. Runtime dependencies are not all installed in the local verification environment.
