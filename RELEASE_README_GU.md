# MarketPilot V4.9.1 — Owner-only Security Edition

**આવશ્યક સુરક્ષા Setup: [V491_OWNER_SECURITY_GU.md](V491_OWNER_SECURITY_GU.md).** વાસ્તવિક Live Research અને V4.9.1 સુધારા નીચે જાળવેલા છે.

# MarketPilot V4.9.1 — Research Quality & Speed
**પ્રથમ [V491_QUALITY_SPEED_GU.md](V491_QUALITY_SPEED_GU.md) વાંચો.** મૂળ વાસ્તવિક audit માટે [V49_RESEARCH_AUDIT_GU.md](V49_RESEARCH_AUDIT_GU.md) જુઓ. અગાઉના V4.8ના actual live outcome safeguards ચાલુ છે. V4.9માં revised research coverage, partial ranking, legacy audit અને forward research cohort છે.

અલગથી આપવામાં આવેલી Actual Research Audit JSON fileમાં V4.8 Streamlit PostgreSQL backup અને 31-12-2026 market-hours reportના aggregate checks છે. Raw database/credentials સામેલ નથી. 
GitHubમાં application source files update કરો; Secrets, private PostgreSQL, BSE CSV અને user-provided config યથાવત્ રાખો. કોઈ trade order મૂકાતો નથી. `python verify_release.py` અને `python -m unittest discover -s tests -q`.
