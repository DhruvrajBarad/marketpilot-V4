# MarketPilot V4.3 — Swing / Intraday Research Separation
21-12-2026 | Analysis only | NSE 500 + BSE 500

## મુખ્ય ફેરફાર
V4.2માં Swing અને Intraday બન્નેમાં પાંચ સેકન્ડની UI refresh અને forming candlesના આધારે ટેક્નિકલ ગણતરી થઈ શકતી હતી. V4.3માં **Research setup અને Live entry અલગ છે**. V4 Common Score, Recommendation, Entry, Target 1/2, Stop Loss 1/2 completed candles + ઉપલબ્ધ research evidence પરથી બને છે. Tickના માત્ર ભાવ બદલાવથી એ બદલાતા નથી. નવી માન્ય research evidence, નવી completed candle, નવી coverage મળવી અથવા અન્ય શેરોના report પૂર્ણ થવા સાથે relative rank બદલાઈ શકે છે.

| | Swing | Intraday |
|---|---|---|
| Research timeframe | છેલ્લી સંપૂર્ણ Daily + concluded Weekly bars | સંપૂર્ણ 15m + પૂર્ણ 1h + prior Daily |
| Research cadence | નવી completed session; મહત્વપૂર્ણ evidence બદલાય ત્યારે | નવી પૂર્ણ 15m slot; મહત્વપૂર્ણ evidence બદલાય ત્યારે |
| Quote / display cadence | 30 seconds | 5 seconds |
| Entry monitor | live quote, entry range, risk & liquidity | same + latest fully completed 5m bullish trend |
| News | 14 days, 48-hour half-life, nominal TTL 15 min | 3 days, 12-hour half-life, nominal TTL 5 min |
| V4 weights Technical/Fundamental/Sector/News | 30/35/25/10 | 55/10/20/15 |
| Post market | completed session watchlist | completed session watchlist, not carry-forward intraday entry |

Research TTL values are scheduling targets, not coverage guarantees. The existing two bounded research workers may take longer across all 1000 listings. Same saved credentials/encryption, no order APIs, no background API-health poll, no Yahoo market price fallback.

## Strict data and entry status
- Zerodha only for market price/candles. Exchange timestamp, actual last trade and receive timestamp must each be no older than 60 seconds (inclusive; existing 5s clock-skew tolerance). Stale/missing tick blanks live LTP. Last received price is diagnostic only. A previously validated research setup remains visible and separately labelled; never LIVE ENTRY CONFIRMED with stale data.
- Intraday 15m/5m slots finalize after 60 seconds to allow late ticks. Broker historical candle wins over overlapping sampled candle. WS aggregation requires consecutive observed minute buckets and boundary minute evidence. Missing minutes/initial partial subscription/reconnect gaps cannot create a candle. Every current-session slot through the expected bar must be present. Bounded catch-up from Zerodha historical API in existing history worker, shared limiter. Entry five-minute trend updates separately. Quiet symbols with missing bars remain pending; no artificial minute bars. WS candles are **sampled** trades, not certified exchange-complete OHLCV or a tick-by-tick execution record.
- In a pending new 15m slot prior same-session research can remain displayed as previous research, but its entry is blocked. At a new session stale Swing daily or previous-day Intraday research cannot rank. Post market full intraday session grid and date checked; allow two minutes provider finalization. Last close is historical, not live. Same-day completed technical record and independent research timestamp are visible.
- STRONG BUY / BUY WATCH are **research labels**. LIVE ENTRY CONFIRMED additionally requires Strong Buy, latest completed research, all research parts current, fresh tick, acceptable turnover/spread and entry zone, plus 5m confirmation for Intraday. Verified upcoming results/material events, gap of at least 2%, adverse breadth/valuation or wide spread block entry. Stop or target region observed by worker/refresh latches for that candle setup until a new completed candle; observation is not guaranteed to capture all intraperiod moves, especially during sleep/disconnect. Levels cannot be moving targets based on the tick.
- Swing EMA200 + EMA50 transition and positive 6-month benchmark-relative momentum required for Strong Buy; 52-week high/low if 252 completed candles available. Ten-day high minus 3 × ATR trailing reference, informational only (not a position-specific or executable stop). Fundamentals include promoter holding, pledged and institutional share % when available. Institutional share is an optional sourced descriptive metric, not scored without validation; official manifest field institutional_pct (0–100) or external provider field, not assumed/estimated if missing. Price-based benchmark fallback only to mapped Zerodha indices, not Yahoo.
- Intraday same-session relative sector overlay uses completed 15m returns against median of exchange's covered constituents, not official index return. At least 50% exchange coverage and 5 listings of same sector; 60% base Zerodha historical sector score + 40% peer score (5 + 2 × relative percentage points, clipped 0–10). It freezes once a qualifying cohort is available for the slot. If insufficient, retain historical sector score with no session peer value. Heuristic weights and limits are **not** empirically optimized.
- Existing event/filing evidence + optional external fundamental profile retained. Official announcements/filings require working sources; missing facts are not filled with invented values. FinBERT availability remains runtime-dependent, and sentiment is not fact verification.

## Validation
- Swing historical technical replay separately tracks 5, 10, 20 future sessions. Per-horizon rates hidden until >=20 resolved entries; sample/status remain visible. Existing general replay columns are technical-only and exploratory for low sample. Separate V4.3 forward archive namespace; actual observed live signals recorded only when entry confirmed with valid timestamps, post-market examples separate phase. Forecast probabilities cannot be inferred from technical replay. No commissions, taxes or order integration.
- Existing tests plus V4.3 regressions: exact 60 seconds, 61s stale, unchanged score/levels, 5m gate, gaps, history precedence, pending research, entry/stop latch, real completed Swing indicators, post-market and engine switching. No real brokerage login or live deployed feed test in build environment.

## Streamlit deployment (same repository)
1. Backup current GitHub release and private Secrets. Extract ZIP; replace ALL files from MarketPilot_V4 folder in repository root (app.py, all mp_*.py, requirements and supporting files). Keep your private .streamlit/secrets.toml, existing working constituent/exchange calendar files and durable cache; do not commit credentials.
2. Commit, reboot Streamlit app, use existing account credentials and daily Zerodha Access Token. Generate V4 Report once for selected mode. Switching mode requires selecting the new mode and generating once.
3. Check first Swing research candle date, live entry status and timestamp. During market hours verify 60-second threshold and 30s UI only. Intraday verify latest completed 15m candle, 5m trend, and 5s UI. Check at close for POST MARKET and next-day pre-open.
4. Full universe warm-up depends on API plan/permissions, API rate limits, sources and instrument mapping. Report fills progressively; do not expect all 1000 rows instantly or all to be rankable. Streamlit Cloud sleep remains a hosting limitation; existing Docker deployment guidance applies if continuous service required. No guarantee of accuracy/profit.

Offline archive report: `python validate_signals.py --mode Swing` (private KITE_API_KEY required, hash only); add `--legacy` to read the earlier archive. No live test or fitting from the CLI.
