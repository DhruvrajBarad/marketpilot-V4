# MarketPilot V4.7 — Research Quality & Fast Cache
**Release: 23 December 2026.** V4.6થી upgrade. માત્ર V4 Master Report અને Buy Shortlist.

## શું બદલાયું
- Swing માટે completed daily Zerodha candles પરથી 6-minus-1 અને 12-minus-1 month momentum (126/252 trading-session return, તાજેતરના 21 sessions છોડીને), benchmark સામે same-date relative return, 60-day annualized volatility અને 126-day maximum drawdown. Benchmark endpoints/coverage ખોટાં હોય ત્યારે relative signal unavailable રહે છે, જૂની તારીખના returns સાથે સરખામણી થતી નથી.
- બંને સમયગાળામાં benchmark કરતાં નબળી observed relative strength હોય તો Strong Buy confirmation અટકે છે. Missing medium-term evidenceને negative score ન ગણવો; જૂના trend, liquidity, official filing અને risk checks ચાલુ રહે છે.
- Annual EPS growth variability: ઓછામાં ઓછા 4 સતત, positive annual EPS observationsમાંથી growth dispersion. Mixed periods, missing/negative bases અથવા એક વર્ષના resultમાંથી variability બનાવાતી નથી.
- Fundamental coverage 60% કરતાં ઓછી, News confidence 45% કરતાં ઓછી, જૂનો verified reporting period (annual >550 days; અન્ય basis >240 days), nonpositive equity, અથવા Swingમાં positive earnings સામે negative/zero operating cash flow (known nonfinancial company; matched evidence) હોય તો Strong Buy confirmation વધુ કડક. અલગ Research Review fieldમાં કારણ મળે છે. આ thresholds conservative heuristics છે, optimized probabilities નથી.
- Research Review master reportમાં છે; વધારાની columns માત્ર Show full report columns અથવા full exportમાં. News table, Backtesting tab અથવા API health monitor નવી ઉમેરાઈ નથી.
- Successful Fundamental research original absolute TTL સુધી account/company scoped cacheમાં સાચવાય છે (verified filing: મહત્તમ 6h; external/unverified: existing short retry). Report reopen, mode switch અથવા process restart વખતે valid result reuse; retrieval timestamp/expiry reset ન થાય. Newer known filing, results/guidance event અથવા expiry હોય તો refresh. Same-session completed Zerodha REST 15m/5m candles સ્થાનિક SQLiteમાં reuse; નવા completed slots માટે માત્ર current-day REST request. Forming/sampled WebSocket candles durable REST cacheમાં સાચવાતી નથી. Cold/new-session warm-up હજી જરૂરી છે. Same-session raw historical cache is not Live LTP.
- Targeted Google News RSSમાં બે સતત failure પછી 60-second cooldown; HTTP 429 પછી 120 seconds. Cooldown પછી probe. Empty or blocked news sourceને positive/neutral evidence ગણાતું નથી. Bulk news monitoring, news recovery અને urgent impact handling યથાવત્. News targeted research restart વખતે refresh થાય છે; source coverage/latency ખાતરીપૂર્વક નહીં.
- Default numerical weights/calibration policy બદલ્યા નથી. Previous V4.5/V4.6 validated observations/archives જાળવાય છે. New confirmation gates do not retrospectively change archived observations. Sample size, forward outcomes તથા calibration acceptance rules યથાવત્.

## જાહેર સંશોધન પરથી લીધેલા સિદ્ધાંતો
Original implementation, not reproduction of another private app/index formula.
- Nifty Indices, Nifty200 Momentum 30: long-horizon volatility-adjusted momentum as a research principle. https://www.niftyindices.com/indices/equity/strategy-indices/nifty200-momentum-30
- Nifty Indices, equity indices methodology: quality factors such as profitability, leverage and earnings variability, with different treatment of financial-sector companies. https://www.niftyindices.com/Methodology/Method_NIFTY_Equity_Indices.pdf
- MSCI Momentum Index methodology: prior-month exclusion / risk-adjusted momentum research principle. https://www.msci.com/indexes/documents/methodology/2_MSCI_Momentum_Indexes_Methodology_20250417.pdf
- Kite Connect historical candle data and WebSocket documentation: https://kite.trade/docs/connect/v3/historical/ and https://kite.trade/docs/connect/v3/websocket/ . Respect existing rate limiter; no new historical-request concurrency.

## Required setup
1. Existing GitHub rootમાં ZIPની MarketPilot_V4 folderની તમામ files replace કરો. Existing BSE500 list, private Secrets, encrypted token configuration, database and filing overrides જાળવો. Private .env, key અથવા DB commit ન કરવો.
2. Streamlit entry point `app.py`, Reboot. New dependencies નથી. `python verify_release.py` સાથે source checksums અને dependency imports ચકાસો. Daily Zerodha authorization જરૂરી છે.
3. Intraday અથવા Swing પસંદ કરી Generate V4 Report. Global universe NSE500+BSE500; prices/candles Zerodha-only. 60 seconds inclusive fresh trade/exchange/receive check. Swing research completed daily/weekly candles; 30s quote refresh. Intraday completed 15m research / 5m entry confirmation, UI 5s; fresh price changes without forcing Swing plans to be rebuilt. Important news re-evaluates affected stocks.
4. Persistent storage માટે V45_STORAGE_CALIBRATION_GU.md અને V46_REPORT_FIRST_GU.md અનુસરો. SQLite on ephemeral Streamlit filesystem may be lost; use persistent volume for raw history and configured managed PostgreSQL for durable research/news/observations. Sleepમાં actual polling ચાલુ નથી; catch-up available feed lookback પર આધારિત.

## Verification and limitations
- Synthetic/local SQLite regression tests cover same-session cache reuse (initial fetch, zero extra call for same completed slot, one-day request when a later slot is due), absolute expiry and identity isolation, known event supersession, invalid benchmark alignment and evidence gates. Prior regression suite retained.
- Public methodology supports research choices, but no claim of exact index replication, backtested outperformance, live latency benchmark, long-run weight optimization or guaranteed target hit. Actual data/coverage depends on provider/filing access, valid Zerodha token and BSE list. Network runtime, real Zerodha, PostgreSQL and mobile Streamlit testing require actual environment.
- No order API. Brokerage/taxes not included.
