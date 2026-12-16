# MarketPilot V4 – Windows Installation અને ઉપયોગ માર્ગદર્શિકા

## 1. એપ્લિકેશનનો હેતુ
MarketPilot V4 ભારતીય શેરબજાર માટે Research અને Analysis Tool છે. તેમાં Zerodha Kite Connect દ્વારા વૈકલ્પિક Live Market Data Authentication અને WebSocket Quotes ઉપલબ્ધ છે. Buy/Sell/Modify/Cancel Order Place કરવાની કોઈ સુવિધા નથી.

## 2. જરૂરી સોફ્ટવેર
- Windows 10/11
- Python 3.11 અથવા 3.12 (python.org પરથી)
- Internet connection

Python ઇન્સ્ટોલ કરતી વખતે **Add Python to PATH** પસંદ કરવું.

## 3. Installation
1. ZIP Extract કરો.
2. `MarketPilot_V4` Folder ખોલો.
3. `setup_windows.bat` પર Double-click કરો.
4. Script Virtual Environment બનાવશે અને `requirements.txt`માંથી Streamlit, yfinance તથા અન્ય Libraries ઇન્સ્ટોલ કરશે.
5. Installation પૂર્ણ થયા પછી `run_windows.bat` પર Double-click કરો.
6. Browserમાં `http://localhost:8501` ખોલાશે.

જો Double-clickથી Script ન ચાલે તો Command Prompt ખોલીને આ Folderમાં નીચેનો command ચલાવો:

```bat
setup_windows.bat
```

## 4. Optional Gemini AI Configuration
`.env.example`ની Copy બનાવી તેનું નામ `.env` રાખો. પછી Google AI Studioમાંથી મેળવેલી પોતાની Gemini API Key ઉમેરો:

```env
GEMINI_API_KEY=your_api_key
GEMINI_MODEL=gemini-2.5-flash
```

Gemini Key વગર પણ Technical/Fundamental data અને keyword-based News fallback ચાલશે. Gemini Key હોય ત્યારે News headlines/snippetsનું contextual sentiment અને Gujarati Integrated Research Report જનરેટ કરી શકાય છે. API usage માટે લાગુ પડતા quota/charges ચકાસવા.

Telegram alerts માટે જ જરૂરી હોય તો નીચેની values ભરો:

```env
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
```

`.env` ફાઇલ જાહેર ન કરવી કે GitHubમાં Upload ન કરવી.

## 5. Zerodha Kite Connect – Live Data Setup

### જરૂરી બાબતો
- Zerodha account અને Kite Connect Paid subscription.
- Kite Connect Developer Consoleમાં બનાવેલી API Key અને API Secret.
- App ચલાવાતું હોય તે URL Zerodha appની Redirect URL તરીકે નોંધાવેલું હોવું જોઈએ. Local PC માટે ઉદાહરણ `http://localhost:8501` છે; Developer Consoleમાં નોંધાવેલી URL સાથે અક્ષરશઃ મેળ હોવો જરૂરી છે.

### Configuration
`.env.example`ની Copy કરીને `.env` બનાવો અને નીચેની વિગતો ભરો:

```env
KITE_API_KEY=your_kite_api_key
KITE_API_SECRET=your_kite_api_secret
```

API Secret અથવા Access Token કોઈને મોકલશો નહીં અને `.env` ફાઇલ શેર/GitHubમાં Upload કરશો નહીં.

### Login અને Live Connection
1. MarketPilot ચલાવો અને Sidebarમાં `Zerodha Live Data – Connect` ખોલો.
2. `Zerodha Login / Authorise` પસંદ કરી Zerodhaમાં Login કરો.
3. Login પછી નોંધાવેલી Redirect URL પર `request_token` આવશે. Appમાં પાછા આવી `Complete Login & Save Access Token` દબાવો. Token server-side સંગ્રહિત થશે.
4. `Load NSE + BSE Equity Instruments` દ્વારા Instrument Master મેળવો.
5. `Verify Access Token`થી token માન્યતા ચકાસો; ત્યારબાદ `Load NSE + BSE Equity Instruments` અને `Start Live Quotes` દબાવો. `Live Data` Tabમાં Quotes જુઓ.
6. દિવસના અંતે Access Token expire થાય છે; સામાન્ય રીતે આગામી Trading Dayએ ફરી Login કરવું પડે છે.

### આ Buildની મર્યાદા
- આ buildમાં વધુમાં વધુ 3 WebSocket connections વપરાય છે; દરેકમાં 3,000 tokens એટલે કુલ 9,000 સુધી. પસંદ કરેલા Exchangeને પ્રથમ પ્રાથમિકતા અને ત્યારબાદ બીજા Exchangeના શેર લેવામાં આવે છે. જો કુલ NSE+BSE equity instruments 9,000થી વધુ હોય તો બાકીના subscribe નહીં થાય.
- Kite Connectની અધિકૃત મર્યાદા એક API Key દીઠ વધુમાં વધુ 3 WebSocket connections અને દરેક connection દીઠ 3,000 instruments છે; આ build આ મર્યાદા સુધી batch કરે છે.
- QUOTE modeમાં LTP, OHLC અને Volume snapshot આવે છે; Market Depth (FULL mode) ચાલુ કરેલ નથી.
- Dashboard ત્રણ સેકન્ડે auto-refresh કરવાનો પ્રયાસ કરે છે; Streamlit versionમાં fragment support ન હોય તો manual page refresh કરવો.
- Live quotes માત્ર Market Hoursમાં ઉપલબ્ધ રહેશે. Connection અથવા market feed ઉપલબ્ધ ન હોય ત્યારે stale/empty data દેખાઈ શકે છે.
- Access Token encrypted server-side `data/kite_session.enc`માં સંગ્રહિત થાય છે; તેથી browser session અથવા app container restart પછી પણ token ફરી load થઈ શકે છે. Docker deploymentમાં `/app/data` persistent volume સાથે જોડાયેલું છે. ફાઇલ server પર જ રાખો અને તેનો backup/share ન કરો.
- Tokenની validity Zerodha નક્કી કરે છે; સામાન્ય રીતે આગામી trading day માટે ફરી Zerodha Login અને 2FA જરૂરી રહે છે. App expired tokenને આપમેળે નવો બનાવી શકતું નથી.
- Tokenની સ્થિતિ ચકાસવા `Verify Access Token` દબાવો. Token invalid/expired હોય તો જૂનો token clear થશે અને ફરી `Zerodha Login / Authorise` કરવું પડશે.
- `Logout / Clear Session` tokenને server-side fileમાંથી પણ કાઢી નાખે છે. API Secret ક્યારેય browser અથવા source codeમાં મૂકાતું નથી.
- આ build Live Quote Dashboard પૂરું પાડે છે; હાલના V4 Common Scoreમાં Live Tick/Candleને આપમેળે સામેલ કરતું નથી. Existing Yahoo-based analysis logic જાળવવામાં આવ્યું છે.

## 6. MarketPilot V4માં મુખ્ય સુવિધાઓ

### A. Technical Analysis
- Nifty 50/100/200/500 અને User Watchlists
- Swing તથા Intraday 15-minute analysis
- EMA20/50/200, RSI, MACD, ATR, VWAP, Supertrend, ADX, Bollinger Bands
- Volume breakout, 20-candle breakout, Support/Resistance, Fibonacci
- Entry reference, Stop Loss, Target 1, Target 2 અને Risk/Reward

### B. Fundamental Analysis
- ROE, estimated ROCE, Net Profit Margin
- Revenue Growth અને Net Profit Growth (જો provider statementsમાં comparable periods ઉપલબ્ધ હોય)
- Debt/Equity, Current Ratio, estimated Interest Coverage, Free Cash Flow
- EPS, P/E, P/B, Dividend Yield, Market Capitalisation
- Financial-sector companies માટે Debt/Equity અને Current Ratioને અલગ રીતે scoreમાંથી બાકાત રાખવામાં આવે છે.
- P/E અને P/B બતાવવામાં આવે છે; peer-group valuation comparison વગર તેને સીધા positive/negative scoreમાં ફેરવવામાં આવતા નથી.

### C. News Analysis
- Google News RSSમાં Company Name/Symbol, Quarterly Results, NSE/BSE announcement સંબંધિત અનેક search queries
- Headlines અને available snippetsનું deduplication, source તથા publication date
- Gemini configured હોય તો retrieved headlinesનું contextual sentiment અને per-headline classification
- Gemini ન હોય તો keyword-based fallback
- News retrieval મર્યાદિત છે: તે Internet પરના દરેક સમાચાર અથવા full article textની ખાતરી આપતું નથી.

### D. Sector Strength
- Sector index proxy ઉપલબ્ધ હોય ત્યાં તેનો return
- Proxy ન હોય ત્યારે stock vs broad-index relative strength
- Existing Sector Strength tabમાં selected universe આધારિત sector return અને breadth

### E. Integrated V3 Score
- Technical: 35%
- Fundamental: 30%
- News: 20%
- Sector: 15%

Missing fundamental fieldsના કારણે Fundamental coverage અને કુલ Data Coverage ઘટે છે. Data Coverage 80%થી ઓછું હોય તો Strong BUY Candidate classification અટકાવવામાં આવે છે. Strong BUY માટે દરેક componentની minimum condition પણ જરૂરી છે.

Classification: Strong BUY Candidate / Buy Watchlist / Hold-Wait / Weak-Avoid / Sell-Exit Review Candidate. આ Research Screening Labels છે; probability અથવા ખાતરીવાળા trade calls નથી. SELL/Exit Reviewનો અર્થ short-selling order નથી.

### F. Official filings verification
V4માં NSE Corporate Announcements, NSE Financial Results અને BSE Corporate Announcementsની Reference Links છે. અધિકૃત Exchangeમાંથી Download કરેલી CSV/XLSX Financial Results ફાઇલ V4 appમાં Upload કરી શકાય છે. Upload કરેલી માહિતી Display થાય છે અને Gemini reportમાં મોકલાય છે; તે આપમેળે Yahoo-derived scoreને બદલેતી નથી. Reporting period અને line items cross-check કરવાં.

### F. V4 All-in-One Master Report
- Market Scannerમાં પસંદ કરેલા universeના બધા ઉપલબ્ધ શેરનું Technical scan; ત્યારબાદ પસંદ કરેલા Top 5/10/20/30/50 શેરનું Fundamental + News + Sector enrichment.
- એક Common Score: Technical 30%, Fundamental 25%, News 20%, Sector 15%, AI consistency/risk 10%.
- AI consistency/risk component cross-factor agreement, weak points અને missing evidence પર આધારિત પારદર્શક rule-based assessment છે; તેને Gemini forecast અથવા profit probability ન માનવો.
- Labels: 80–100 Strong Buy (વધારાની technical/fundamental/news/sector gates સાથે), 65–79 Buy Watch, 45–64 Hold, 0–44 Avoid. Portfolioમાં ધરાવતા શેર માટે જ ગંભીર નબળાઈ હોય ત્યારે Exit Review label લાગુ થઈ શકે છે.
- 70%થી ઓછી data coverage હોય તો Strong Buy/Buy Watch રોકાય છે અને incomplete-data label બતાવવામાં આવે છે.
- Master tableમાં Rank, Price, component scores, Common Score, Recommendation, Entry, Stop Loss, T1/T2, Risk:Reward, last candle અને data status છે. CSV અને Excel export ઉપલબ્ધ છે.
- Intraday અને Swing ranking અલગ રાખવા માટે Sidebarમાં Trading Mode બદલીને scan ફરી ચલાવવો.
- Rate limits ધ્યાનમાં રાખવા: પહેલાં સમગ્ર universeનું technical screening, પછી પસંદ કરેલા shortlisted stocksનું જ fundamental/news/sector enrichment.

## 7. Data Sources અને મર્યાદાઓ
- **Yahoo Finance / yfinance:** Free research connector. Delayed, incomplete અથવા unavailable data હોઈ શકે છે; તે Guaranteed Exchange Real-Time Feed નથી.
- **Google News RSS:** Retrieved headlines/snippets માટે. Full articles અથવા તમામ પ્રકાશનોની ખાતરી નથી.
- **NSE/BSE filings:** Fundamental results અને corporate announcementsની અધિકૃત ચકાસણી માટે. V4માં official result file upload/manual verification છે; undocumented exchange endpoints scrape થતા નથી.
- **TradingView, Moneycontrol, Investing.com અને Google Finance:** Appમાં human reference links તરીકે ઉપલબ્ધ છે. તેમની વેબસાઇટમાંથી unauthorized scraping અથવા machine-readable extraction થતું નથી.

દરેક stock analysisમાં Yahoo candle timestamp અને data status દર્શાવવામાં આવે છે. Invalid OHLC, duplicate timestamps, incomplete candles અને stale data માટે validation છે. Yahoo dataને LIVE તરીકે certify કરવામાં આવતું નથી.

## 8. Scoringની મર્યાદાઓ
- Fundamental ratios provider-reported અને ક્યારેક stale/missing હોઈ શકે છે; Audited Results / Annual Report / Exchange Filingsથી cross-check કરવું.
- ROCE અને Interest Coverage અહીં provider statement line items પરથી estimates છે; audited ratios તરીકે ન માનવા.
- Financial companies અને અન્ય sectors માટે ratiosની યોગ્યતા અલગ હોઈ શકે છે.
- News sentiment headline/snippet આધારિત છે; context, sarcasm, rumours અને duplicate reportsને AI ખોટી રીતે સમજવાની શક્યતા છે.
- Sector index mapping દરેક sector માટે ઉપલબ્ધ હોવાની ખાતરી નથી.
- Integrated Score Profit Probability નથી અને Returnની ખાતરી આપતું નથી.

## 9. Trading/Execution Safety
- Zerodha Kite Connect માત્ર Market Data માટે વપરાય છે; Order APIs વપરાતા નથી.
- કોઈ Trading Account credential જરૂરી નથી.
- કોઈ Order Place/Modify/Cancel functionality નથી.
- Telegram notification (optional) માત્ર analysis alert છે; order execution નથી.

## 10. Testing
આ Live Integration buildમાં Python Syntax Compile, Kite module import-safe checks અને ZIP integrity ચકાસવા જરૂરી છે. વાસ્તવિક Kite API Key/Secret ઉપલબ્ધ ન હોવાથી Zerodha authentication, WebSocket handshake અને live market ticks અહીં ચકાસી શકાયા નથી. Windows setup script dependencies install કરશે; credentials સેટ કર્યા પછી market hours દરમિયાન Pilot Test કરવો.

## 11. Disclaimer
આ Software Research/Educational screening માટે છે; Financial Advice નથી. Live data, filings, liquidity, corporate actions, taxes, brokerage અને market conditions સ્વતંત્ર રીતે ચકાસ્યા વગર કોઈ રોકાણ નિર્ણય ન લેવો. Paper testing અને backtesting કરવું.


## Zerodha Live Candles અને V4 Common Score Integration

1. `.env` માં `KITE_API_KEY` અને `KITE_API_SECRET` સેટ કરો અને Zerodha login પૂર્ણ કરો.
2. NSE/BSE Equity Instrument Master લોડ કરીને Live Quotes શરૂ કરો.
3. `Live Data` ટેબમાં Subscription થયેલા શેરમાંથી એક પસંદ કરો.
4. `Run Live Technical + Common Score` દબાવો. પસંદ કરેલા શેર માટે Kite Connect પરથી 60 દિવસના 1-minute historical candles અને 365 દિવસના daily candles મેળવવામાં આવે છે. WebSocket ticks પરથી 1-minute live OHLCV candles બને છે અને historical candles સાથે merge થાય છે.
5. આ merged candles હાલના V4 Technical Analysis Engine માં જાય છે. Technical, Fundamental, News, Sector અને AI consistency/risk ઘટકો પરથી V4 Common Score ગણાય છે.

**મર્યાદાઓ અને ડેટા ગુણવત્તા:** Live candle હાલની મિનિટમાં અધૂરી હોઈ શકે છે. પ્રથમ tick/volume delta ન મળવાથી શરૂઆતની મિનિટનું volume ઓછું દેખાઈ શકે છે. Live analysis હાલમાં પસંદ કરેલા એક શેર માટે on-demand છે; બધા subscribed શેર માટે સતત Common Score recalculation થતું નથી. નવી ગણતરી માટે બટન ફરી દબાવો. Fundamental/News/Sector ડેટા તેમના provider અને cache refresh પર આધારિત છે; તેને live tick ગણવું નહીં. આ આવૃત્તિ analysis-only છે અને કોઈ order મૂકતી નથી.

## Automatic Live Technical Scoring & Ranking
- Live Dashboard now rotates through subscribed instruments in bounded batches (up to 300 symbols per dashboard refresh) and evaluates symbols with at least 60 accumulated 1-minute Kite candles.
- Technical analysis is recalculated when the latest candle timestamp changes; results are cached in the Streamlit session and ranked by Common Score, then Technical Score.
- Fundamental, News and Sector enrichment is intentionally not fabricated in this automatic live loop. Until those records are available in the V4 cache, Common Score coverage remains limited (normally 30/100 weight) and recommendation is blocked by the existing 70% coverage gate (AVOID – DATA INCOMPLETE for non-holdings).
- The live candle builder starts accumulating 1-minute candles after WebSocket subscription. Without a historical bootstrap for every subscribed instrument, a new session may require approximately 60 minutes of market ticks before a symbol becomes eligible for technical scoring. This avoids making thousands of historical REST calls at startup.
- The Streamlit Live Data tab refreshes every 3 seconds. Processing is incremental; at most 300 subscribed instruments are evaluated per refresh. Symbols with insufficient candles or per-symbol errors do not stop other symbols.
- This feature is analysis-only and does not place broker orders. Live authentication and feed behavior must be verified with the user's own Kite Connect account during market hours.

## Automatic Live Ranking – Historical Bootstrap અને Cached Enrichment

- Live ranking હવે દરેક શેર માટે 60 live minutes એકત્ર થવાની રાહ જોતું નથી. Kite Historical APIમાંથી શરૂઆતના 5 calendar daysના 1-minute candles ધીમે ધીમે લોડ થાય છે અને પછી WebSocket candles સાથે merge થાય છે.
- REST APIનો અતિશય ઉપયોગ ટાળવા માટે દરેક 3-second dashboard refreshમાં વધુમાં વધુ 2 નવા શેરનું historical bootstrap થાય છે. 9,000 subscribed instruments હોય તો પ્રાથમિક bootstrapને ઘણો સમય લાગી શકે છે; આ પ્રક્રિયા background service નથી અને Streamlit session ખુલ્લું હોવું જરૂરી છે.
- Fundamental assessment 6 કલાક, News RSS/Gemini assessment 30 મિનિટ અને Sector assessment 6 કલાક માટે cache થાય છે. Live dashboard દર 3 સેકન્ડે આ ત્રણેય providersને ફરીથી call કરતું નથી.
- દરેક dashboard refreshમાં વધુમાં વધુ 2 શેરનું enrichment થાય છે. તેથી 9,000 શેરના universeમાં પ્રથમ સંપૂર્ણ enrichmentને ઘણા કલાકો લાગી શકે છે. Provider rate limits, network availability અને Gemini API quota મુજબ ગતિ બદલાઈ શકે છે.
- Cache Streamlit session/cache lifecycle સાથે જોડાયેલ છે; એપ restart અથવા cache clear થયા પછી ફરીથી populate થવું પડી શકે છે.
- Fundamental/News/Sectorમાંથી કોઈ score ઉપલબ્ધ ન હોય તો તેને zero કે બનાવટી score ગણવામાં આવતો નથી. V4નું 70% coverage gate લાગુ રહે છે; 70%થી ઓછા coverage પર actionable BUY signal આપવામાં આવતો નથી.
- Zerodha live authentication અને actual exchange-hours WebSocket test userના સ્થાનિક Zerodha account પર જ કરવો જરૂરી છે. આ packageમાં syntax/logic checks શક્ય છે; કોઈ વાસ્તવિક account credentials કે live market sessionથી પરીક્ષણ કરવામાં આવ્યું હોવાનો દાવો નથી.

## સતત ચાલુ રાખવું અને Mobile/Desktop Responsive View

### Windows પર સતત Local Server
- `run_windows.bat` હવે `run_server.py` ચલાવે છે. Streamlit process અનપેક્ષિત રીતે બંધ થાય તો launcher તેને 5 સેકન્ડ પછી ફરી શરૂ કરે છે.
- Windowsમાં launcher ચાલુ હોય ત્યાં સુધી સિસ્ટમ sleep થતી અટકાવવા વિનંતી કરવામાં આવે છે; display બંધ થઈ શકે છે. આથી વીજળી, Internet, Windows shutdown/restart અથવા hosting providerની outage અટકતી નથી.
- Browser બંધ કરવાથી સ્થાનિક Streamlit server બંધ થતો નથી. ફરીથી `http://localhost:8501` ખોલી શકાય છે. Live dashboardનું 3-second visual refresh browser session જોડાયેલું હોય ત્યારે જ દેખાય છે; WebSocket manager server processમાં ચાલુ રહી શકે છે.
- સતત સેવા માટે `run_windows.bat` વાળી Command Prompt વિન્ડો ખુલ્લી રાખો. બંધ કરવા Ctrl+C દબાવો.
- PC reboot પછી આપમેળે શરૂ કરવું હોય તો Windows Task Schedulerમાં `run_windows.bat` ને “At log on” trigger સાથે configure કરો. PC ચાલુ, logged-in અને Internet સાથે જોડાયેલો હોવો જરૂરી છે.

### Mobile / Desktop View
- Responsive CSS ઉમેર્યું છે: Desktop પર wide dashboard અને multi-column cards; mobile પર compact spacing, બે-કૉલમ metrics (નાની સ્ક્રીન પર single-column), wrapped controls અને horizontally scrollable data tables.
- Mobile પર sidebar collapsible છે અને tabs horizontal scroll થાય છે જેથી નાની સ્ક્રીન પર layout તૂટે નહીં.
- Mobile browserમાં `http://<PC-LAN-IP>:8501` ખોલવા માટે PC અને phone એક જ Wi-Fi/LAN પર હોવા જોઈએ. Windows Firewallમાં Private Network માટે TCP port 8501 allow કરવો પડી શકે છે. Public Internet પર સીધો port expose ન કરવો; સુરક્ષિત HTTPS hosting/VPNનો ઉપયોગ કરવો.

### 24×7 Hosting વિશે
- આ local runner તમારા Windows PC પર appને લાંબા સમય સુધી ચાલુ રાખવા માટે છે; તે cloud hosting નથી. વાસ્તવિક 24×7 access માટે always-on VPS/cloud server, process supervisor (systemd/Docker restart policy) અને secure HTTPS reverse proxy જરૂરી છે.
- Streamlit Community Cloud જેવા sleep/idle-limited hosting પર code દ્વારા sleepને વિશ્વસનીય રીતે અટકાવી શકાતો નથી. Always-on hosting પસંદ કરવી જરૂરી છે.
- Zerodha access tokenની validity અને Kite session policy યથાવત્ લાગુ પડે છે. Server ચાલુ હોવો એ broker token કાયમી માન્ય રહેવાની ખાતરી નથી; જરૂરી હોય ત્યારે ફરી authentication કરવું પડશે.


**Token Encryption:** VPSની `.env` ફાઇલમાં `KITE_TOKEN_ENCRYPTION_KEY` ઉમેરવી ફરજિયાત છે. Key બનાવવા માટે `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` ચલાવો. Keyનો અલગ સુરક્ષિત backup રાખો; key ખોવાય તો token decrypt નહીં થાય અને ફરી Zerodha Login કરવું પડશે.


## Scanner Live Data Source (Zerodha)
- Zerodha WebSocket `CONNECTED` અને Access Token ઉપલબ્ધ હોય ત્યારે Market Scanner Kite Historical candles સાથે WebSocket live candles/quotes merge કરે છે.
- Intraday Scannerમાં Kite 15-minute historical candles સાથે WebSocket 1-minute candlesનું 15-minute aggregation થાય છે.
- Swing Scannerમાં Kite daily history સાથે Zerodha quoteના આજના OHLC અને last traded priceથી current daily candle update થાય છે.
- Connected Live modeમાં Yahoo Finance fallback થતું નથી. Instrument mapping, subscription અથવા fresh tick ન મળે તો stock skip થાય છે અને કારણ `Skipped symbols`માં દેખાય છે.
- WebSocket CONNECTED ન હોય તો Scanner જૂની Yahoo Finance પદ્ધતિ વાપરે છે અને તેને Delayed/Unverified તરીકે બતાવાય છે.
- Historical candlesને 1 કલાક cache કરવામાં આવે છે જેથી પુનરાવર્તિત scanમાં Kite API calls ઓછા થાય.


## Performance અને Live Feed સુધારા
- Live dashboard refresh interval 5 seconds રાખવામાં આવ્યો છે જેથી દરેક refresh પર અનાવશ્યક CPU/UI rendering ઘટે.
- Automatic Live Ranking પ્રતિ refresh વધુમાં વધુ 60 symbols process કરે છે; બાકી symbols આગળના refreshમાં incremental રીતે process થાય છે.
- Zerodha instrument token/symbol mapping cache થાય છે; scanner દરેક symbol માટે આખા instrument DataFrame પર ફરીથી search કરતું નથી.
- Scanner progress indicator દરેક symbol પર નહીં પરંતુ મર્યાદિત intervals પર update થાય છે; કુલ scan duration પણ દર્શાવાય છે.
- WebSocket connection થવું અને actual tick મળવો અલગ સ્થિતિ છે. First tick પહેલાં status `CONNECTED_NO_TICKS` રહે છે.
- Market hours દરમિયાન scanner exchange timestamp, local receive timestamp અને latest live candle freshness 60 seconds સુધી validate કરે છે. Stale/missing live data હોય તો symbol skip થાય છે; Zerodha modeમાં Yahoo fallback થતો નથી.
- Market બંધ હોય ત્યારે Zerodha historical data ને Live તરીકે label કરવામાં આવતું નથી.


## Scanner: Strict Zerodha Live + Diagnostics

- Provider is explicit: `Zerodha Live (Strict)` (default) or `Yahoo Finance (Delayed / Unverified)`.
- Strict Zerodha mode does not call the Yahoo analysis path. Missing token or disconnected WebSocket pauses scanning.
- Scanner Auto Refresh supports 3, 5 and 10 seconds; each refresh processes only the next bounded batch (20/40/60/100 symbols).
- A persistent cursor moves through the selected universe and starts the next cycle after the last batch.
- A symbol's technical analysis is recalculated only when its tick/candle signature changes; diagnostics and ages are refreshed when the symbol is visited in its batch.
- Diagnostics include LTP, local receive time, exchange trade time, candle time, tick age, candle age, source, feed status and skip reason.
- Status values: LIVE, STALE, NO_TICK, NO_CANDLE, HISTORICAL, MAPPING_ERROR.
- WebSocket Connection and Data Feed Health are separate indicators. A connected socket without ticks is not treated as a healthy feed.
- Historical data outside market hours is labelled HISTORICAL, never LIVE. During market hours the intraday scanner requires a fresh tick and a fresh 1-minute WebSocket candle (maximum age 60 seconds).

## Live feed correction
FULL mode is required for exchange and last-trade timestamps. A fresh receive time alone does not establish a fresh trade. Old ticks cannot create new candles. The strict scanner blocks stale ticks. The BSE 500 official constituent CSV must be uploaded with Scrip Code or Security Code; Nifty 500 is fetched from Nifty Indices. Unmapped codes are reported; no arbitrary securities are substituted. Stop/restart the feed after upgrading. Other research tabs may still use Yahoo/external sources and are not certified live. Live account testing and current constituent download verification are pending. Regular market hours use weekday/time checks, not a holiday calendar.
