# MarketPilot V4.6 — Report-First Edition

## મુખ્ય ફેરફારો
- મુખ્ય સ્ક્રીન માત્ર V4 Master Report (NSE 500 + BSE 500) અને STRONG BUY / BUY WATCH shortlist દર્શાવે છે. News alert table, headline archive table, calibration report, replay report અને અલગ diagnostic table દૂર.
- News/Fundamental/Technical/Sector/AI consistency analysis બંધ નથી. News score અને સંબંધિત શેરનો risk/entry status V4 masterમાં આવે છે. Price-sensitive news હોય તો તે શેરનો prior BUY signal news-review હેઠળ HOLD થાય અને entry blocked થાય. જરૂરી headline, source, publication/detection timestamps તથા બધા અગાઉના evidence columns **Show full report columns** અથવા full CSV/Excel exportમાં મળે છે.
- Swing completed-candle research સ્થિર; UI quote display 30 seconds, Intraday 5 seconds. Urgent event revision watch selected-mode risk update માટે જ; alternate-mode calculationsથી full rerun નહીં. ≤60 second trade/exchange/receive timestamp validation યથાવત્.
- મુખ્ય historical warm-up પહેલાં archive outcome resolution અથવા database statistics માટે રાહ જોતું નથી. Background validation actual captured observations resolve કરે છે, stats reportમાંથી synchronous query થતી નથી.
- Full historical technical replay અને fitting સામાન્ય રીતે માર્કેટ બંધ બાદ initial attempted coverage પછી ચાલે છે; live observation capture ચાલુ. Missing data fabricated નથી. Backtesting પરિણામ delayed હોઈ શકે.
- Report snapshot/checkpoint એક bounded latest-frame slot દ્વારા backgroundમાં લખાય છે, લગભગ 60s cadence; live/post-market browser ન હોય તો પણ available ranked snapshot સાચવવાનો પ્રયાસ થાય છે. Database outage દરમિયાન snapshots incomplete હોઈ શકે; previous saved snapshot live ગણાતો નથી.
- Regular/urgent news polling, FinBERT research અને archive ચાલુ. Duplicate headlines માટે repeated DB insertion ઘટે છે; failed writesને committed ગણાતાં નથી. News provider failure માટે retry backoff અને urgent queue દ્વારા ordinary universe work માટે research capacity જળવાય છે.
- Primary-mode focus: inactive mode માટે વધારાના Zerodha history requests/companion simulations default off. Mode બદલતાં active news-risk state carry થાય છે અને નવી selected modeનું research priorityથી ચાલે છે. અગાઉના companion-mode simulations અનિવાર્ય હોય તો `MP_COMPANION_NEWS_RESEARCH="1"`; core warm-up પછી extra processing થશે.
- CSV/Excel generation માત્ર Download report → Prepare download દબાવતાં જ થશે. Timestamped snapshot ફરી prepare કરી શકાય. Main screen filters view પર જ લાગુ પડે છે; exportમાં સંપૂર્ણ universe અને shortlist.
- Research archive, calibration, historical experiment checkpoints, PostgreSQL/SQLite, encrypted daily Zerodha token, BSE list, mode-specific calculation — V4.5 સાથે compatible છે. Existing data/Secrets delete ન કરશો.

## વૈકલ્પિક લાંબા ગાળાનું calibration
સામાન્ય ઉપયોગમાં કોઈ configuration બદલવી જરૂરી નથી. Long-term calibrationની જરૂર હોય ત્યારે Streamlit Secretsમાં:
```toml
MP_ADVANCED_MAINTENANCE = "1"
```
ત્યાર બાદ Settingsમાં Optional long-term calibration control દેખાશે. Market close અને initial attempted coverage પછી જ Start/resume કરી શકાય. Progress manually check કરો. સંપૂર્ણ historical calibration data DBમાં સાચવાય છે અને private backup/CLIથી ઉપલબ્ધ છે; મુખ્ય V4 screen પર અલગ report નથી. Default historical candidate automatically live Common Scoreમાં લાગુ નથી થતો. V45_STORAGE_CALIBRATION_GU.mdના storage અને risk safeguards યથાવત્; તેમાં દર્શાવેલા જૂના dashboard pathsને V4.6ની આ guide supersede કરે છે.

Optional live historical replay: `MP_REPLAY_DURING_MARKET = "1"` (default off). સામાન્ય performance-first usageમાં તેને off રાખવું.

## અપડેટ
GitHub repository rootમાં ZIPની MarketPilot_V4 folderની અંદરની બધી release files બદલવી, હાલની `.streamlit/secrets.toml`/private Secrets અને database જાળવવા, Streamlit reboot. V4.5 durable storage connection ફરી configure કરવી નહીં જો ચાલુ હોય. Old dependencies જ છે. Streamlit process sleep થાય ત્યારે background ingestion ચાલુ રહેતું નથી; restart recovery best-effort અને sourcesની availability પર આધારિત.
## ચકાસણી
Mocked/SQLite regression tests, syntax અને release checksums. Actual Zerodha account, live market latency, networked PostgreSQL અને real mobile browser not measured. No order placement; no brokerage/taxes. FinBERT અને external filings/news sourcesની availability પ્રમાણે fully ranked coverage બદલાય છે.
