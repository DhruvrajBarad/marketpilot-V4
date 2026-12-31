# MarketPilot V4.9.1 — Research coverage, quality & speed
**31-12-2026 (IST) • V4.9ના સુધારા**

## આધાર અને વાસ્તવિક તપાસ
આ release આજની MarketPilot ચર્ચા, V4.9 source અને 31-12-2026 V4.8 production read-only auditના આધારે છે. V4.9.1નું live deployment અને નવી DB observations હજી ચકાસાયેલ નથી.
- 09:19:27 IST: 954 LIVE, 41 fresh quote/old or missing trade, 1 stale, 4 mapping errors. First eligible 15m candle was not yet complete; no falsely live report.
- 995 technical-ready Swing stocks, 23 ranked; 614 technical-ready Intraday, 91 ranked (saved V4.8 snapshots).
- 997 cached fundamentals; 994 missing sector, 981 missing official filings, 978 missing margin (970 potentially recoverable), 983 missing FCF, 593 missing profit growth, 359 missing F-score, 997 missing pledged %.
- Actual live calibration observations = 0 in the audited database. 52 older post-market signals are not validated live training observations. No weightage changes have been made without evidence.

## 1. ઝડપી V4 report
- Reuse valid account-scoped fundamental cache for the entire subscribed universe before slow per-symbol external research. Report rows can receive these scores as soon as their completed Zerodha technical analysis is available.
- One of the existing two research workers preferentially processes sector analysis; a slow external news/fundamental request cannot impose a sequential dependency on sector scoring. Urgent material news keeps its existing priority while limiting simultaneous urgent requests.
- Resolve benchmark instrument mapping once per immutable run, including missing mappings; cache its actual candles separately. This avoids repeated scans of a large instrument master for hundreds of listings.
- Expired data triggers one recalculation per relevant research-evidence state rather than every render; genuine sector coverage/classification or material event changes invalidate the corresponding plan. No new tabs, API health monitor or background worker.
- Swing stays completed daily/weekly research (live LTP overlay 30 seconds); Intraday stays completed 15m, 5m confirmation, LTP overlay 5 seconds. News material-event refresh is independent. Live tick/trade/receive freshness remains inclusive 60 seconds. After-hours uses the final actual session; no Yahoo price fallback.

## 2. Research quality and missing parameters
- Rank Score = actual earned points from available factors and their coverage. Common Score is normalized on the available evidence. A missing factor earns zero points, but valid zero-score evidence is retained. Eligible completed technical candles are mandatory; incomplete research receives a partial research rank and cannot confirm a trade or enter the buy shortlist. No change to weights.
- More missing cached financial metrics are recovered from actual original period-matched archived facts: margin, ROE/ROCE estimates, YoY/QoQ growth, debt/equity, interest coverage, current ratio, EPS, original FCF, and complete nine-criterion Piotroski score where available. Retain original metrics, timestamps and sources. 'Recovered financial metrics' gives basis in existing detailed columns. Missing pledged %, actual provider update, official filings, absent FCF or absent growth baselines are not invented.
- Match true sector names by full words and more specific terms. 'Capital Goods' or 'Utilities' are not wrongly mapped to IT. Require aligned latest trading dates and 22/64-session windows for stock, benchmark and sector index. Stale or incomplete index history cannot earn a full sector score; only valid benchmark proxy may earn partial coverage.
- Explicit same-exchange instrument master ISIN matching can repair renamed instruments where both verified identifiers actually exist; mismatched/ambiguous identifiers stay mapping errors. No guessed mapping or substitution; previously observed BAGMANE, BIRET, EMBASSY, STLTECH require the current Zerodha master and official identity. New verified metadata/aliases cause a new analysis run, reusing the existing socket if subscriptions are unchanged. History cannot be reused for a different listing identity.
- Missing factor states are shown even before the first completed candle. Invalid/future-dated data cannot contribute points.

## 3. Durable observations and calibration
- Preserve existing database, tables and original evidence. Validate research scope, identity/time, factor ranges, coverage, earned score consistency and future outcome. Reject impossible target/stop combinations (e.g., T2 without T1), stale timestamp evidence and invalid outcome dates. Invalid records remain stored, excluded from fitting/reporting outcomes.
- Existing V4.9 forward research cohorts remain for compatibility. New post-market observations taken *before market open* use the first actual upcoming session, including today's session if it has not begun. Earlier original V4.9 records retain their old horizon rules; no retroactive relabeling. Full/partial + live/post-market research cohorts remain separate from actual live target/stop calibration.
- Daily audit available after attempted Zerodha history coverage even when external fundamental/news research is delayed. New audit fingerprint notices newly invalid live evidence before using an optimized incumbent. Retain former profile for review; use baseline if invalid evidence compromises it. No automatic weight or risk change without existing sample/chronological holdout requirements: 600 mature observations, 120 observation dates, 180-day span, adequate independent holdout and bounded optimization.
- Forward research descriptive outcomes only after sufficient observations (30 resolved on at least 10 dates within each separate cohort); not execution returns and not a calibrated forecast. No costs/brokerage/taxes added. Actual available valid training observations and complete outcome counts are still required.

## 4. Upgrade on Streamlit
1. Take private database backup through existing sidebar. Retain `MP_DATABASE_URL`, existing Zerodha login and encryption configuration, BSE list and current calendar. Do not restore the backup over the same live database.
2. Unzip and replace old root code with these files, including all changed modules and tests. Ensure repository entrypoint remains `app.py`. Preserve private secrets/overrides; never commit user data, access tokens, keys, DB URLs or raw backups.
3. SECURITY EDITION: Follow [V491_OWNER_SECURITY_GU.md](V491_OWNER_SECURITY_GU.md) and configure the required `MP_APP_PASSWORD_HASH` before updating source. The earlier optional plaintext password is not accepted. Keep the app private. Reboot once, unlock with the owner password, renew Zerodha token if needed and generate the report.
4. During market hours verify fresh quote/price counts, first 15-minute candle after 09:31 for a normal 09:15 opening, all mapped constituents, partial/full ranks, rank vs normalized common score, missing parameters, source and time. Check only full eligible buy/watch shortlist. Check after-close report and audit counters.
5. `python verify_release.py` tests source manifest and dependencies; `python -m unittest discover -s tests -q` runs regression tests. Source compiles and 172 tests passed in development. Runtime dependencies (Streamlit, Kite Connect, yfinance and others) are not installed in the current executor, so the actual live account/runtime cannot be validated here. No changes have been deployed directly to GitHub or Streamlit.

This is research-only analytical software. No order placement or guaranteed profitability.
