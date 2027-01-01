# MarketPilot V5 Simple – 01-01-2027

## હેતુ
પહેલા V4.9.2 નો સુરક્ષિત કોડ આધાર છે; V4 Master Report નામ અને NSE/BSE 500 universe યથાવત્. મૂળ સ્ત્રોત અને જૂના database records કાઢ્યા નથી. એક જ selected mode માટે single-pass research; જુનો V3/V4 દ્વિગણો scoring gate, automatic legacy replay, peer valuation calculations અને unnecessary display main flow માં નથી. Optional maintenance engine legacy source તરીકે રહે છે, V5 report દરમિયાન ચલાવાતો નથી.

## ગણતરી
| Factor | Intraday | Swing |
| --- | ---: | ---: |
| Technical | 75 | 60 |
| Fundamental | 10 | 25 |
| Sector | 10 | 10 |
| News | 5 | 5 |

Technical sub-points: EMA trend 30; RSI 10; MACD 10; breakout 20; RVOL 15; daily/higher timeframe trend 15. Unavailable subcriteria get zero earned points, and actual coverage is shown separately. Fundamental/sector points scale with coverage; news points scale with confidence. All weighted points sum to one absolute score /100; score is never renormalized when evidence is missing. No reweighting based on missing optional fields. Weights and thresholds are conservative engineering hypotheses, not results of a real-market optimization.

* BUY WATCH: strong technical setup, fixed earned score threshold (48 Intraday /39 Swing), valid levels, no known hard risk. May have incomplete fundamental/news/sector. Explicitly not a confirmed entry.
* STRONG BUY: strict criteria, 70+ absolute score, 75%+ coverage, fully available technical factors, bullish aligned trends, relative volume >=1.5, completed breakout, historical turnover, bullish benchmark, financial/sector evidence and valid targeted event evidence. Swing additionally requires official filing evidence, bullish EMA200 trend and positive six-month relative momentum. Live strong classification is downgraded to watch when depth/5m/price zone do not confirm. Unknown event risk or price basis prevents strong confirmation. No guaranteed returns.
* An active material-news alert blocks candidate entries while reviewed. Feeds are best effort; neither exhaustive news collection nor independently verified original full article is guaranteed. Existing bulk Google/market RSS and official sources continue; per-company RSS only for candidates or urgent events, with cached research reused. Optional MP_SIMPLE_FINBERT=1 enables model on targeted requests (default rules to avoid CPU/model load). Companion-mode recalculation is opt-in via MP_COMPANION_NEWS_RESEARCH=1; otherwise selected mode recalculates immediately and the other mode on switch using retained news.

## Speed
- Cold daily history uses 360 calendar days in one Zerodha request rather than 420 days split by the API. Existing long history is reused when valid; new daily history cached independently and extended on later sessions. Some 252-day indicators may be unavailable from 360 calendar days; V5 does not require them.
- Intraday needs daily and completed 15m history; only BUY candidates receive 5m REST warm-up/repair. Post-market requires daily and 15m (Intraday) or daily only (Swing), never a 5m request.
- The primary report is not manually recalculated every tick: completed technical candle changes and new evidence trigger scores; quotes independently refreshed.
- Local synthetic 80 Swing technical+scoring runs: V4.9.2 2.100 s; V5 0.646 s (~3.25x CPU computation speed). This is not an end-to-end scan time, not a production load test and not a measure of financial prediction accuracy. Zerodha rate limit, cold cache, network, external provider access, and the 1000-listing universe still constrain completion time.
- Last trade, exchange and receive times must each be <=60s old (60 exactly valid) while open; stale rows are not ranked. 15m candles finalized with 60s window and gap detection; no prior-day live substitution. Swing uses the last completed daily session as research and requires fresh live trade for current ranking. Market closed: completed session and verified daily close, not live, no automatic market entry.

## Observations
V5 forward-research and confirmed live signal records use separate account scopes with suffix v50-simple. Prior V4 data preserved; V5 captures first actual observations for separate grades and mode/session, not fake backfilled observations. Post-market resolves observations from real candles where available, with no fitting during live market. Calibration remains fixed until sufficient independently evaluated V5 data exist. Existing backups and persistent database configuration should be retained before deployment. Streamlit Community Cloud may sleep; no continuous data or monitoring is guaranteed while asleep.

## Deploy and security
1. Back up current GitHub repository and persistent research database. Keep all Streamlit Secrets unchanged. Do not upload actual passwords, .env, access token, encryption keys or runtime DB to GitHub.
2. Extract ZIP. Replace the repository source with all files inside MarketPilot_V4 (not the enclosing folder). Keep existing private repository/Streamlit access settings and persistent storage. Do not remove your BSE 500 uploaded source or configured source.
3. Run `python -m pip install -r requirements.txt`, `python verify_release.py`, then `python -m unittest discover -s tests -q`. Reboot Streamlit. Sign in with the configured owner password, renew Zerodha access if daily token has expired. The deployed V4.9.1 login returned Access denied during this review, so no actual broker session was accessible and V5 is not deployed by this ZIP.
4. Click Generate V4 Report; selected mode starts automatically. Main view displays candidates; full report opt-in. Keep API key/secret private; no order placement code added. Owner authentication and token encryption retained from V4.9.2.
5. Test fresh trades and latest candles during market, mode switching, no stale ranks, and confirmed/watch distinctions. Validate accuracy with sufficient real observations; do not assume a faster computation guarantees improved financial results.

## Tests
Existing 198 regression tests plus 11 focused V5 tests cover fixed points, partial-watch policy, strong gates, stale tick boundaries, post-market history requests, news expiry, source risk, independent observation recording, and indicator bounds. No real account/API, production runtime, mobile browser or complete Streamlit UI runtime test was possible in this environment (Streamlit package not installed).
