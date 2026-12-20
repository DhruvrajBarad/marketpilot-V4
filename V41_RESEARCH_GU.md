> V4.1 archived reference only. V4.2 replaces optional/manual source instructions and optional NLP defaults; see V42_AUTOMATIC_RESEARCH_GU.md.

# MarketPilot V4.1 — Research Accuracy Upgrade (19-12-2026)

## ઝડપથી શરૂ કરો
પૂરેપૂરી ZIP extract કરો. અંદરની MarketPilot_V4 directoryની તમામ files repository rootમાં મૂકો. જૂની app.py અથવા helper files સાથે mix ન કરો. README_GU.md મુજબ valid Zerodha Secrets, daily authorisation અને actual NSE 500/BSE 500 constituents રાખો. Streamlit પર Reboot કરો. નવી tabs, brokerage, taxes, orders કે API-health background poller ઉમેર્યા નથી.

## Research factors અને mode weights

| Factor | Intraday | Swing |
|---|---:|---:|
| Technical | 55% | 30% |
| Fundamental | 10% | 35% |
| Sector/market | 20% | 25% |
| News/events | 15% | 10% |

Coverage ઓછું હોય ત્યારે score ઉપલબ્ધ factors પ્રમાણે normalize થાય પણ coverage gate અલગ છે. Data Confidence એ evidence completeness છે; probability of profit નથી. Missing depth/filings, incomplete timeframe confirmation અથવા event risk હોય તો STRONG BUY gate ખુલશે નહીં. Material risk, wide spread, low turnover અને unsuitable levels candidateને HOLD પણ કરી શકે. Post Marketમાં historical liquidity ઉપલબ્ધ હોવા છતાં live depth નથી, એટલે entry confirmationનું REVIEW રહે છે. Market બંધ પછીનો shortlist next-session watchlist છે.

### 12 modules
1. Completed 5m, 15m and hourly confirmation for Intraday; daily/weekly for Swing. Zerodha-only candles.
2. Intraday RVOL same completed time-of-day vs prior available sessions, no forming bar counted.
3. Bid-ask spread and market-depth evidence; average traded turnover. Depth is not guaranteed executable liquidity.
4. Risk-adjusted momentum, multiple return horizons and relative benchmark/peer comparisons.
5. Matched financial quarters, TTM, YoY/QoQ, ROE/ROCE, financial coverage and Piotroski 9-point test only where inputs exist; bank-specific GNPA, NNPA, NIM, regulatory capital. No fabricated zero/neutral metrics.
6. Optional official filing manifests and restricted direct XBRL extraction; timestamp and reporting period distinct.
7. News source and company identity, publication/recency, duplicate/syndication handling, contextual/negation and event evidence. Optional local FinBERT; no mandatory model downloads.
8. Market regime, sector confirmation, breadth with coverage; use broad benchmark only if mapping exists (label fallback).
9. Documented corporate-action factor adjustment and event-risk flags. Unknown price basis is not assumed adjusted; conflicting factors -> review.
10. Support/ATR stops, resistance-aware T1, conditional T2, entry zone and model risk checks. Two SLs are alternatives. No broker orders.
11. Independent coverage and confidence gates. Strict <=60 seconds receive/exchange/trade timestamps during live session. Never use Yahoo price/candle fallback.
12. Forward-observed candidate archive, conservative OHLC target/stop outcome, walk-forward validation (chronological held-out cohorts; no parameter optimisation). Offline historical technical-only baseline is separate, never presented as reconstructed historical V4 accuracy.

## Optional source preparation (no fabricated default files or URLs)
The provided *.example.csv files contain headers only. Download/export normalized public records for the actual index constituents using official sources and review them before importing. Copy as data/financial_filings.csv, data/corporate_events.csv, data/company_identity.csv OR configure the corresponding MP_*_CSV_URL with a compatible official NSE/BSE HTTPS CSV endpoint. Do not use webpage URLs as CSV. This version does not guarantee an automatically reachable bulk exchange endpoint. Local import is labelled as such. Website domain checks are not independent verification of the contents. Invalid/future/undated records are rejected. Never commit credentials or private runtime cache.

- financial_filings: exchange, exact symbol; ISIN when available; period YYYY-MM-DD; basis QUARTERLY, ANNUAL, TTM; published_at ISO-8601 with offset (actual filing timestamp, not download time); source_url actual NSE/BSE page. For direct XBRL, provide exact entity_id and official xbrl_url. Parser only accepts unambiguous INR facts with matching period/context; unsupported units/taxonomies remain unavailable. Enter amounts in INR; ratio inputs ROE/ROCE/margins/growth/GNPA/etc in percentage points, debt_equity/current_ratio/interest_coverage as ratios. Populate only documented fields. Same-date conflicting/revised figures must be reconciled at source.
- corporate_events: source_url, publication timestamp, event_date YYYY-MM-DD; category e.g. RESULTS, BOARD MEETING, SPLIT, BONUS, RIGHTS, DEMERGER, DIVIDEND. For price adjustment only, price_basis UNADJUSTED or ADJUSTED and documented price_factor (historical price multiplier); price_factor is NOT inferred from headlines. Unknown/inconsistent factors are review cases.
- company_identity: exact symbol and exchange, ISIN; publication date and official source URL. Cross-exchange research reuse requires matching valid ISIN.
- yfinance remains a fallback for company profile/financial statements only, not prices. Provider's original update time may be unknown. Reporting period and retrieval time are not substituted for actual filing time.
- RSS is not comprehensive or guaranteed true; evidence of publication is not validation of every assertion in an article.
- Optional local NLP (advanced): pip install -r requirements-finbert.txt; install licensed FinBERT model files locally and point MP_FINBERT_MODEL at the directory. Absent files/dependencies => contextual rule engine, explicit model label. No model weight files bundled. Do not enable on memory-constrained Community Cloud unless tested.

## Validation and cache
The first actually observed ranked BUY WATCH/STRONG BUY candidate per listing/mode/session/phase is stored in SQLite (scoped by API key hash). Later completed Zerodha bars assess execution within entry range, alternative SLs and T1/T2. A same-bar stop/target ambiguity uses stop first. Intraday regular-session time exit; Swing up to 10 completed sessions. Actual gaps, missing bars and price-basis issues can invalidate samples. Not trade execution, net return or portfolio P&L. A minimum of 20 resolved observations is needed before showing hit rates; smaller samples show insufficient sample. Different report phases/classes may be pooled for descriptive sample stats. Archive starts empty: there is no tested hit-rate or performance promise.
Run offline on an existing persistent cache:
    python validate_signals.py --mode Swing
    python validate_signals.py --mode Intraday
    python validate_signals.py --mode Swing --technical-baseline
The last command compares a fixed technical-only historical baseline over cached daily/15m bars, no additional market calls. Current constituents and retained cache limit history; survivorship and corporate-action risks remain. No historical point-in-time news/fundamental/market-depth archive is bundled. Actual multi-factor forward validation requires accumulating dated evidence and observations.

## Performance and production caveats
Default app never runs the offline baseline or downloads an NLP model. Initial warm-up may take longer because of up to 420 days daily history, additional 5m history for Intraday and wider financial factors. Uses bounded workers, cached completed history, company identity reuse, slower-changing evidence cache and changed-tick refresh. No promise that all ~1000 stocks receive fresh trades simultaneously or that scanning is faster on every server. Valid Zerodha API plan/token, correct mapping, reliable constituent list and exchange calendar still required. Streamlit Community Cloud sleep stops the process; durable volume/server needed for uninterrupted observation and archive persistence. Live brokerage-account and market-hours mobile/desktop runtime testing must be done on deployment.
