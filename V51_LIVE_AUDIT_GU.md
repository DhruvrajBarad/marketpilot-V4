# MarketPilot V5.1 – Live audit & consolidated upgrade
**તારીખ: 01-01-2027 (IST).** V4.9.1 production app પર Owner Login સફળ. Intraday/Swing બંને Zerodha Live Reports export અને PostgreSQL storage verification સફળ. Auditનું aggregate JSON આ ZIPમાં છે. Raw CSV/43 MB private database, credentials, API tokens અને personal runtime files ZIPમાં નથી.

## Actual production snapshot – V4.9.1
| માપદંડ | Intraday (09:41:29 IST) | Swing (09:43:35 IST) |
| --- | ---: | ---: |
| Constituents | 1,000 | 1,000 |
| Mapped | 996 | 996 |
| Fresh trades | 836 | 751 |
| Technical ready | 608 | 995 |
| Ranked (incl. partial) | 608 | 995 |
| Ranked WITHOUT fresh trade | 103 | 245 |
| Fresh-ranked | 505 | 750 |
| Fundamental READY | 995 | 995 |
| News READY | 164 | 49 |
| Sector READY | 625 | 995 |
| Full analysis | 22 | 18 |
| BUY WATCH / STRONG BUY classification | 0 | 1 / 0 |
| Most recent old trade age | 1,177.91s | 1,284.28s |

The Swing BUY WATCH classification was waiting for a fresh tick; there was no eligible live shortlist in the rendered dashboard. No claim these are current trading recommendations. Data were observed at the times above, before the V5.1 deployment. WebSocket CONNECTED during audit. Four unmapped NSE constituent codes: BAGMANE, BIRET, EMBASSY, STLTECH. No 16-hour-old live LTP was verified in these snapshots; the issue was ranking rows with stale or missing trade time despite fresh exchange quote. News alert 123 rows in both snapshots, 115 from unverified headline impact review. Examples showed wrong-company attribution via generic words ("Auto", "Godrej", "Energy", "Laboratories") and unnecessary blocking by ordinary market commentary. Original provider update time and official filing evidence often unavailable, not fabricated. Sector scores remained incomplete in the Intraday snapshot.

## Confirmed backup and observation audit
PostgreSQL database and schema reported available. A private read-only SQLite-format export from the production backup was checked locally. The production DB was not overwritten or restored:
- 3,697 V4.9 shadow research records (1,654 Intraday, 2,043 Swing).
- All had pending outcomes. Zero invalid under the existing record validation rules; this is structural/evidence validation, not a finding of prediction accuracy.
- 61 signal records, all POST MARKET: Swing 9 pending, 33 no-entry, 2 resolved; Intraday 8 pending, 9 no-entry. No resolved LIVE confirmed sample, so neither actual target-hit rate nor optimal model weightage can be asserted.
- 18,674 archived news rows; may include stories from different providers and historical mistaken matches, not 18,674 unique or independently verified news articles.
- V5.1 retains V5 separate scoring/observation cohort. The previous V4 cohort is retained and can resolve its genuine pending outcomes after market close when sufficient real future candles exist. Do not mix incompatible legacy normalized-score features into V5 absolute score training. No fabricated observations, invented prices, or revision of factually observed historical rows.
- No automatic fitting during live session; baseline weights remain fixed pending adequate new observations. A measured improvement needs out-of-sample analysis.

## New changes beyond today's V5.0 ZIP
1. **Strict stale-rank defense:** independent feed freshness in both engine and exported master report. All exchange/receipt/trade timestamps must be within 60 s; 60 exactly remains valid. A genuine old trade is excluded from live ranking even when quote depth is fresh. Latest completed research candle and separate live LTP remain necessary.
2. **NSE cash series mapping:** exact symbol, explicit user alias, verified broker ISIN, then single exact NSE root + documented EQ/BE/BZ/RR/RT/IV/ID series (no fuzzy matching). REIT/InvIT units may be explicit instrument type; BE/BZ require compatible ISIN or exact issuer name, and all delivery-only BE/BZ/RT/ID are barred from Intraday entry candidates. If no unambiguous broker record exists, remains MAPPING_ERROR, no price from another exchange. BSE mapping unchanged. Four missing instruments' actual new mapping requires the live current Kite master after deployment.
3. **Strict news relevance:** full specific issuer phrase or explicit ticker in headline, not any common name word or incidental snippet; known corporate name is preferred over generic profile; revalidate inherited headlines and alerts. Targeted RSS score cache isolated in V5.1. Wrong-company alerts excluded from new scoring. Backlog recovery and publication timestamps retained.
4. **News severity:** genuine material-risk/structural corporate events retain conservative risk review; routine market opinions, price surges and analyst commentary trigger affected-symbol research rather than unconditional two-hour risk blocking. Unverified claims remain labels "headline / not fact verified". If RSS response succeeds but no directional evidence is found, unknown score and event review remain, and repeated urgent polling is not forced solely for no score.
5. **Mode switch and speed:** reuse valid completed daily history for same account/session, only obtain missing mode-specific history. Prioritize fresh active trades while retaining quiet-stock fairness; cache freshness grouping for five seconds. Resolve older genuine evidence only outside market and never run live historical simulation/fitting. Existing V5 lightweight scoring, candidate-only targeted research/5m REST confirmation, reduced dashboard, one-click, post market and owner login/token encryption remain. Optional FinBERT and companion-mode news analysis stay opt-in to avoid costly load; selected mode reacts to new material events.
6. **Validation:** all 198 tests from V4.9.2 plus 11 V5.0 and 10 new live-audit regressions = 219 tests. New tests cover false-company headlines, actual company match, soft vs material risk, no blanket block, NSE series identification/ambiguity/BE eligibility, stale export gate. Regression checks are local; V5.1 must still be deployed to the user's actual Streamlit app for live production acceptance and mapping recheck.

Sources for NSE cash series encoding and REIT suffix:
- NSE Legend of Series: https://betanseapi.nseindia.com/static/market-data/legend-of-series
- Zerodha REIT guidance: https://support.zerodha.com/category/trading-and-markets/ipo/ipo-application/articles/reit-ipos-using-upi
- Zerodha delivery-only Trade-to-Trade stock guidance: https://support.zerodha.com/category/trading-and-markets/trading-faqs/general/articles/what-are-trade-to-trade-stocks

## Install
1. Current production was V4.9.1 when checked; left in Intraday mode, automatic run started. V5.1 is a ZIP source update, **not deployed**.
2. Take private backup before replacing production source. Keep repository private, owner password verifier, token encryption key, Zerodha configuration, BSE list and existing managed PostgreSQL connection unchanged. Never commit runtime DB, secrets.toml, actual .env, passwords, or tokens.
3. Extract and replace source files in existing GitHub repo together (not just app.py), keeping secrets and data configuration. Review `V50_SIMPLE_GU.md` for score rules; V5.1 changes above supersede older news and mapping descriptions.
4. `pip install -r requirements.txt`; `python verify_release.py`; `python -m unittest discover -s tests -q`; reboot Streamlit.
5. Owner login -> daily Zerodha token if required -> select mode -> Generate V4 Report. Check 1,000 constituents, successful series mapping, stale ranks=0 and candidate shortlist. Actual new recommendations may still be empty when conditions do not qualify; no forced BUY.
6. Run `python audit_live_snapshot.py Intraday.csv Swing.csv --backup private.sqlite --as-of <ISO_TIMESTAMP>` locally on new exports to compare. The audit tool only reads backup and outputs aggregate; never share raw DB or user credentials.

## Remaining limitations
Observed production V4.9.1 during real market. V5.1 local source and automated tests, not live deployed/market-validated or mobile runtime-validated. Streamlit uptime constraints remain; source/coverage, missing provider timestamp, unknown event/price basis and limited RSS archives are explicitly unverified, not synthesized. Short-term benchmark from V5 was synthetic CPU-only, not total report latency, financial accuracy or investment performance.
