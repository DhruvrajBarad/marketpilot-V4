# MarketPilot V5.1.1 – Production responsiveness

V5.1 was verified running on the existing Streamlit deployment on 2027-01-01.
This follow-up fixes defects observed during actual mode switches and report
exports. It does **not** change the 60-second trade/tick/receive freshness
policy, exact exchange mapping, scoring weights, risk thresholds, or owner gate.

## Changes
- Same authenticated API/access session, same instrument identity, same
  trading date: retain already fetched intraday/5m candles across mode switches.
  Never reuse an old mode's score, rank, level or trade confirmation.
- After each successfully warmed stock, attempt its completed-candle analysis
  immediately; do not wait for the full-universe technical worker pass.
- New intraday historical warm-up uses 45 days for the simple engine (the
  full post-market historical path remains unchanged); use cached data first.
- History READY now means the selected mode has sufficient history, not merely
  a daily seed. Distinguish a missing verified current-session 15m candle.
  A short readiness caption appears only while the intraday report warms.
- A failed missing-candle repair may retry after 90 seconds, with existing
  API rate limiting, without inventing missing candles.
- Swing-specific medium-term evidence is computed if the mode switch seeded
  common daily factors without it.
- Excel preparation records an explicit request across fragment reruns.
  Export snapshots are scoped to the current report run and cleared on
  Generate/Stop/Logout; no old export is shown as the new run's result.
- Owner gate and app title now identify the correct version. Existing
  password verifier, encryption secret, broker credentials, PostgreSQL data
  and BSE constituents remain unchanged.

## Deployment
Replace the release source in the existing GitHub branch atomically; do not
overwrite Streamlit Secrets or an existing BSE file / research store. The
app will redeploy from that branch. Verify V5.1.1 in the owner gate and
dashboard; use the saved, authorized Zerodha session where valid.

## Acceptance
Run tests and verify_release.py. In production test Swing, Intraday and a
round-trip mode switch, exact 500+500 mapping, fresh trade filtering, score
range, valid ordered price levels, explicit source coverage, new Excel
timestamp, durable storage, and owner access. Cold start is still limited by
Zerodha REST rate limits and real available trade/candle history. No stale
fallback, synthetic observations or unverified Strong Buy. Live production
results of V5.1.1 must be measured after its deployment; no promised speedup
or financial prediction accuracy from local tests alone.
