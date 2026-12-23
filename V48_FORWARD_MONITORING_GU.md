# MarketPilot V4.8 — Forward Outcome Monitoring & Adaptive Weightage
**23 December 2026** — V4.7ના મૂળ Technical, Fundamental, News, Sector અને Research Quality engine પરથી આગળ. કોઈ નવું research tab નથી. V4 Master Report અને Buy Shortlist જ છે.

## 1. શું વાસ્તવિક રીતે નોંધાશે?
- Appનો પહેલેથી બનતો periodic live report checkpoint (લગભગ 60 seconds) વપરાય છે. બીજો scanner, WebSocket અથવા alternate live mode worker શરૂ થતો નથી.
- Active selected modeમાં current completed candles, fresh exchange/receive/trade timestamps (≤60 seconds), valid entry range, liquidity, 5m Intraday confirmation, V4.7 quality and filing gates, sector/news/fundamental readiness, event/market/valuation/price-basis risk checks પસાર થાય ત્યારે setupના features, coverage, original score, reference LTP, entry zone, T1/T2 અને SL1/SL2, source timestamps અને active profile સાચવાય છે.
- Weight fitting માટે દિવસ દીઠ પ્રથમ eligible setup per company/mode (trusted ISIN હોય તો cross-exchange deduplication), current score thresholdથી independent. અલગ confirmed cohortમાં દિવસ દીઠ પ્રથમ ખરેખર displayed LIVE ENTRY CONFIRMED setup સાચવાય છે, પહેલાં watch-only record હોવા છતાં.
- Post-market replay, old historical dataમાંથી આજના fundamentals/news બનાવી કાઢવા, અથવા synthetic dataને live observation તરીકે store કરાતું નથી. V4.4/5/V4.7ના જૂના archived samplesમાં નવી evidence-gate provenance હંમેશાં ઓળખી શકાતી નથી; databaseમાં જાળવવામાં આવે છે, પરંતુ નવા model fittingમાં મિક્સ થતા નથી.

## 2. પરિણામની ચકાસણી
- Intraday: observation પછીના પ્રથમ પૂર્ણ રીતે subsequent 15m candleના Openથી એ જ સેશનના અંત સુધી. Swing: પછીના trading sessionના Openથી 10 પૂર્ણ trading sessions સુધી.
- Next Open recorded entry zoneની બહાર હોય તો NO ENTRY. Horizon પૂરો ન થાય, candle missing, અથવા અવિશ્વસનીય ભાવ હોય તો Pending (પછી retry). જાણીતી corporate action / PRICE BASIS અથવા invalid levels હોય તો EXCLUDED. આ પરિણામોને સફળ અથવા નુકસાનવાળા trade તરીકે મનસ્વી રીતે ગણાતાં નથી.
- T1 vs SL2, T2 vs SL2, T1 vs SL1 alternative simulation. Candleમાં target અને stop બંને લાગે તો conservative stop-first. Opening gapમાં candle open ભાવ. Time horizon પૂર્ણ થાય તો last close. Actual order fill નથી; brokerage/taxes/slippage model નથી.
- 20 અથવા વધારે resolved **confirmed and entry-filled** observations બાદ જ T1/T2, SL1/SL2 અને positive-return percentages. Separate confirmed pending/no-entry/excluded counts. Daily metrics gross simulation છે, portfolio P&L અથવા future accuracy guarantee નહીં.
- Background validation due records ફરી તપાસે છે (24 identities per minute maximum per run), cached daily/15m history reuse કરે છે. Market close અને core coverage પછી, જો Swing selected હોય પણ due Intraday outcomes બાકી હોય, તો batch દીઠ વધુમાં વધુ એક targeted completed 15m history retrieval. Actual selected mode જ્યારે ચાલુ હોય ત્યારે જ નવા genuine observations મળે. બીજી modeના અગાઉના observationsની due resolution અને profile review પણ થાય છે. Older than available rolling history, delisted/unmapped instruments અથવા missing source data pending/excluded રહી શકે છે; existing optional historical recovery can recover eligible genuine observations where history exists.

## 3. Weightage update
Baseline (unchanged at release):
| Factor | Intraday | Swing |
|---|---:|---:|
| Technical | 55% | 30% |
| Fundamental | 10% | 35% |
| Sector | 20% | 25% |
| News | 15% | 10% |

- બંને modes independent. Selected-mode runના score threshold અથવા Recommendationને આધારે માત્ર winners train કરાતા નથી. Point-in-time inputs અને next-bar outcome frozen રહે છે.
- Check once per post-market day after warm-up and initial outcome-resolution pass; monitoring counts refreshed approximately 15 minutes after warm-up, while app running. Durable audit stores evaluated holdout and approved profile.
- Minimum 600 mature eligible observations (including transparent no-entry cases), 120 distinct observed trading dates અને ≥180 calendar-day span. Training 50%, validation 25%, untouched holdout 25% chronological; labels crossing next partition purged. Each partition baseline/incumbent and candidates must have ≥100 simulated filled entries and ≥15 active dates. Holdout requires ≥15 Intraday / ≥30 Swing dates and paired block uncertainty test. Previous holdout's label end date is not reused as a future holdout.
- Only one conservative challenger selected on train & validation. Transfer 5 percentage points between two factors, always sum 100%, max 5-point departure from original weights. Compare both incumbent and original baseline on unseen holdout. Mean daily gross simulated return uplift ≥0.10 percentage points vs both, positive candidate mean and positive paired-block lower 90% bound required. No-entry days have zero contribution in daily metric, not simulated losses. Original score threshold, gap, spread and all evidence/entry gates unchanged.
- No proven uplift → existing profile retained. A later untouched holdout showing sufficiently robust baseline superiority → validated rollback to baseline. Weightage not changed mid-session. Approval only after close, effective for next-date new report run/next trading session; audit persisted in DB.
- Default auto-apply when no explicit setting: enabled. If earlier Streamlit Secrets explicitly use `MP_CALIBRATION_AUTO_APPLY = "0"`, keep 0 for shadow-only/validation, or change to `"1"` to permit validated next-session changes. Reboot. No assumption that conditions will be met quickly or at all.

## 4. Report and performance
- Existing optional full columns/export show Calibration Profile, Calibration Weightage, Calibration Status. Existing "How to interpret the shortlist" expander shows last post-market mode-specific captured count, confirmed resolved/pending/no-entry/excluded, current weightage, and hit rates only with sufficient sample; no separate table.
- No extra live fetching for inactive mode. No app render-thread database queries for calibration status; report consumes cached background state. Normal snapshot/capture is bounded, no research health tabs. Storage failure does not make a report claim success.
- Keep Zerodha Live rule, NSE500+BSE500, core V4.7 cache/freshness and news-risk handling unchanged. Live observation collection is only possible when report active, authorisation valid and process running.

## 5. Existing data / setup
1. Entire ZIP contents under MarketPilot_V4 replace GitHub root source files. Preserve private Secrets, BSE constituent list, existing storage URL/volume, encrypted token. Never commit credentials or private database.
2. For enabled automatic validated adjustments, set Streamlit Secrets:
```toml
MP_CALIBRATION_AUTO_APPLY = "1"
```
3. Persistent PostgreSQL or a genuinely persistent volume is required across Streamlit sleep/restarts/redeployments. Follow V45_STORAGE_CALIBRATION_GU.md. Use existing private `storage_v45.py backup <private.sqlite3>` for backup; restore merges nonhistory evidence as before. Backup includes research cohorts and audit, not actual trade/order credentials.
4. Generate V4 report in Intraday and Swing on relevant market sessions to collect genuine observations for both. Selected mode captures only that mode. App sleep, missing access token, data outage or inactive mode cannot be recovered as genuine missing feature observations. If running continuously, mode-specific outcome follow-up occurs during subsequent sessions/after close.

## 6. Validation
Automated tests use synthetic fixtures and local SQLite. Actual server observations were not provided; no optimized weights or measured real-market accuracy are claimed. No live Zerodha/Streamlit/PostgreSQL test performed in build environment. Actual optimization requires enough accumulated real point-in-time observations and complete future candles. The new model evaluates strategy scenarios, not personally executed trades, actual fills or net P&L.
