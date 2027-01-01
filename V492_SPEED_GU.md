# MarketPilot V4.9.2 – Research Speed (Owner protected)

## ફેરફાર
- ત્રણ independent factor lanes: Fundamental, News, Sector. એક જ listingના અલગ factors એકબીજાને block ન કરે. Verified company identity દ્વારા cache reuse જાળવ્યું છે.
- News પ્રથમ scoped journalમાંથી 3/14 દિવસના timestamp-validated, exact-listing media records અને bulk feedsનો સ્થાનિક pass. Local-only scores partial ગણાય છે; FinBERT model startup આ pass અટકાવતું નથી. ત્યાર બાદ company-specific combined RSS query, BSE corporate action review, official event evidence તથા FinBERT (available હોય ત્યારે). Targeted HTTP response ઉપલબ્ધ ન હોય તો partial; અપૂર્ણ evidence પરથી live buy confirmation નહીં.
- એક સફળ targeted RSS responseનું valid research cache restart વખતે original TTL (Intraday 30 minutes, Swing 120 minutes) અંદર જ reuse. નવી publication/urgent event/changed official risk હોય તો refresh; retrieval અથવા expiry આગળ ધપાવવામાં આવતી નથી. નવા material alerts જૂની entryને તરત block કરે છે.
- 15m/daily historyથી Intraday research પહેલાં, 5m entry confirmation પછી paced warm-up. 5m actual completed candle વગર LIVE ENTRY CONFIRMED નહીં. Buy candidates માટે 5m repair વચ્ચે priority; બાકી listings માટે round-robin.
- Raw daily cache પાસે 10 દિવસ સુધીનો gap હોય તો માત્ર જરૂરી નવા sessions fetch; દરેક expected sessionની grid અને છેલ્લું completed session match થાય ત્યારે જ merge. ખોટી/અપૂર્ણ cache પર full original history download.
- અગાઉના completed sessionનું actual raw 15m/5m cache reuse, જો exact grid complete હોય. Forming candle કે Yahoo price fallback નહીં.
- Daily Confirmation માટે માત્ર અગાઉના જ EMA20/EMA50 સૂત્ર; redundant full indicators દૂર. Validated history ફરીવાર clean કરવાની નકામી કામગીરી ઘટાડી. Report refreshમાં membership set અને expected 5m slot એક વખત. Risk latchની તપાસ actionable plans પર; દરેક listingનો તાજો tick reportમાં ફરી validate થાય છે.
- Explicit rate limit/transport error વખતે Fundamental provider cooldown; official/cache research ચાલુ; empty/unavailable metric માટે points બનાવ્યા નથી.
- કોઈ API-health background monitor ઉમેરાયેલ નથી. મૂળ V4 report અને shortlist, privacy gate, Zerodha ≤60s freshness, weightage, live/closed mode, risk settings અને observations DB schema જાળવ્યાં છે.

## Deploy
1. Private backup રાખો. હાલના GitHub sourceમાં ZIPના MarketPilot_V4 folderની **contents** સંપૂર્ણ replace કરો (mixed-version module files ન રાખો). User data/Secrets અને private database delete કે replace ન કરો.
2. Existing MP_APP_PASSWORD_HASH, token encryption key, Zerodha credentials, BSE500 settings, MP_DATABASE_URL અને calendar config યથાવત્. App owner access unchanged.
3. Streamlit reboot; owner login; જો access token expire થયો હોય તો નિયમિત Zerodha authorization; Generate V4 Report.
4. “Initial research attempted” અને “Targeted news queued / unavailable” અલગ જુઓ. Initial partial rank પૂર્ણ research અથવા BUY confirmation નથી.
5. Verify: python verify_release.py; python -m unittest discover -s tests -q; python benchmark_v492.py.

## મર્યાદા
Private deployed V4.9.1નું password screen જ આ સેશનમાં ચકાસાયું; live owner session, current research report, server timings અને new versionનું deployment ઉપલબ્ધ ન હતું. Offline synthetic benchmarks network latency/market performanceની guarantee નથી. Cold 1,000 listing history અને company-specific official/third-party sources Zerodha/provider rate limitsને આધીન છે. RSS finite coverage છે, આખા webના તમામ સમાચારની guarantee નહીં. Fundamental/News sources unavailable અથવા stale હોય તો partial transparent rank; કોઈ બનાવટી points અથવા live price નહીં. Current server પર runtime verification અને deployment owner દ્વારા જરૂરી. Real backtest calibration weights બદલ્યા નથી.
