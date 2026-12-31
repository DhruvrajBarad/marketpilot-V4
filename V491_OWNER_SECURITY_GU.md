# MarketPilot V4.9.1 — Owner-only Security Edition
**31-12-2026 • V4.9.1ની તમામ Research સુવિધા જાળવીને Access Security**

## પ્રથમ: હાલની hosted એપ private કરો
ગત તપાસમાં V4.8ની Streamlit એપ અલગ browser sessionમાં ખુલી હતી. આ ZIP માત્ર source upgrade છે; જૂની deployed એપની privacy તે આપમેળે બદલતી નથી. GitHub અને Streamlitના માલિકે નીચેની કાર્યવાહી કરવી જરૂરી છે.

1. Streamlit Community Cloud workspaceમાં તમારી જ માલિકીની MarketPilot app ખોલો. Settings → Sharing → Who can view this app માં **Only specific people can view this app** પસંદ કરો. માત્ર તમારું પોતાનું account/email જ રાખો. બીજા invited viewers હોય તો અનાવશ્યક access દૂર કરો. અન્ય લોકો repository write access ધરાવે છે કે નહીં પણ ચકાસો.
2. GitHubની `DhruvrajBarad/marketpilot-V4` repositoryમાં Settings → Collaborators & teams માં ફક્ત મંજૂર owner access રાખો. બીજા collaborators, pending invitations, અનાવશ્યક write-enabled deploy keys, tokens અને applications ચકાસો; જરૂરી Streamlit integrationની પરવાનગી ભૂલથી કાઢશો નહીં.
3. Repository Settings → General → Danger Zone → Change repository visibility → Private. Streamlit ને private repo માટે યોગ્ય અધિકૃત GitHub access છે તેની ચકાસણી કરો. Existing Streamlit app કાઢવાની જરૂર નથી. GitHubનું જૂનું public fork/clone પહેલાંથી કોઈ પાસે હોય તો તેને આ ફેરફારથી મિટાવી શકાતું નથી.
4. GitHub તથા Streamlit/Google sign-in account માટે 2-factor authentication સક્રિય કરો. GitHub plan પર ઉપલબ્ધ હોય તો main branch protection/rules લાગુ કરો: force push અને deletion બંધ; owner-controlled change workflow. એકમાત્ર owner હોય તો બીજી વ્યક્તિની review ફરજિયાત રાખીને પોતાની જાતને lock out ન કરો.

Official references:
- Streamlit app sharing: https://docs.streamlit.io/deploy/streamlit-community-cloud/share-your-app
- Streamlit permissions: https://docs.streamlit.io/deploy/streamlit-community-cloud/get-started/trust-and-security
- GitHub repository visibility: https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/managing-repository-settings/setting-repository-visibility
- Collaborator removal: https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/repository-access-and-collaboration/removing-a-collaborator-from-a-personal-repository
- Branch protection: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches

## દ્વિતીય: Owner password — mandatory, no default
જૂનો optional `MP_APP_PASSWORD` હવે સ્વીકારાતો નથી. Password Hash સેટ કર્યા વગર એપ સુરક્ષિત રીતે બંધ રહેશે; તે અમલ કરતા પહેલાં owner password બનાવવો અત્યંત જરૂરી છે.

### A. Password verifier બનાવો
ZIP Extract કર્યા પછી Windows Command Prompt/PowerShell/Terminalમાં `MarketPilot_V4` folderમાં જાઓ. Python installed હોય તો ચલાવો:

```bash
python create_owner_password.py
```

તમારા password managerથી unique random 20+ characters password પસંદ કરો (256 UTF-8 bytes સુધી). Scriptમાં password અને confirmation આપો. આ password દેખાશે નહીં. Script એક line બનાવશે:

```toml
MP_APP_PASSWORD_HASH = "<script-generated-verifier>"
```

ઉપરનો placeholder વાપરવો નહીં. Scriptના actual outputને જ copy કરવો. Scriptમાં માત્ર સ્થાનિક password verification થાય છે; કોઈ online serviceને password મોકલાતો નથી. Password અથવા hash ChatGPT, જાહેર GitHub, email, screenshotsમાં મોકલશો નહીં.

### B. Streamlit Secretsમાં મૂકો
હાલની Streamlit app → Settings → Secrets. Existing KITE_API_KEY, KITE_API_SECRET, KITE_TOKEN_ENCRYPTION_KEY, MP_DATABASE_URL, BSE500_CSV_URL અને અન્ય settings **યથાવત્** રાખો. ઉપરનું generated MP_APP_PASSWORD_HASH ઉમેરો. અગાઉનું plaintext MP_APP_PASSWORD હોય તો નવી આવૃત્તિમાં સફળ login પછી તે setting દૂર કરો. Secret configurationનું backup private password managerમાં રાખો. Release source upload કરતાં પહેલાં hash સેટ કરો, નહીં તો નવી એપ locked રહેશે.

Streamlit secrets documentation: https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management

### C. Upgrade
Private research backup લો; મૂળ databaseને overwrite કે restore કરવાની જરૂર નથી. V4.9.1 Security Edition sourcefiles repository rootમાં update કરો (app.py અને નવા mp_private_access.py સહિત). secrets.toml, .env, encrypted token, database/backup કે actual hash repositoryમાં upload ન કરો. Streamlit restart પછી app owner password આપો. Daily Zerodha authorisation જરૂર પડે ત્યારે જ કરો.

## કોડમાં શું અમલમાં મૂક્યું
- Owner gate: valid hash વગર fail-closed. Unauthorised browserને Zerodha/DB/Report/backup/restore UI અથવા callback સુધી પહોંચ નથી. Heavy research modules gate પછી જ import થાય છે.
- Salted scrypt verifier, 32 MiB-class memory cost, 3 parallel-cost passes, constant-time digest check. Unique random salt. Password plain text file/DB/verifierમાં સંગ્રહાતો નથી. No default password.
- સમગ્ર server processમાં 60 seconds દીઠ વધુમાં વધુ 5 attempts અને એક જ concurrent password derivation. Restart પર in-memory rate limit reset થાય છે. Public denial-of-service સામે hosting-level private access જરૂરી છે.
- Absolute owner session lifetime 8 hours (auto-refresh તેને લંબાવતું નથી). Every live/news fragment checks expiry and hash (existing event fragment performs a small expiry-only check every 60 seconds when the dashboard is inactive, no provider/DB calls); hash બદલાય અથવા કાઢી નાખાય તો old session revoked on next execution. Password change પછી app reboot કરીને all sessions terminate કરી શકાય.
- Sidebar 'Lock MarketPilot' clears only browser session state (including cached private exports/access token/callback), not server encrypted token or long-running research/DB. Existing authorised app can continue working in background. Closing or locking the tab protects future access subject to Streamlit’s session lifecycle; data already displayed or downloaded cannot be remotely erased.
- Existing Fernet encrypted Zerodha token and Research Database retained. No added login-monitor thread or provider calls. Password hashing only at login.
- .gitignore expanded to reduce accidental credential/backup upload. This does not remove any previously committed secret or replace access control. If actual credentials were exposed, revoke/rotate through the issuing provider; review Zerodha and DB access. Backups/downloads remain private data: protect them locally.
- The code cannot prevent GitHub owners/admins from altering source or someone using an old copied version. Host privacy, repository access, account security and GitHub integration permissions are the actual modification/copy control. Never treat the manifest checksum as protection against a malicious authorised editor.

## Validation
- 186 automated regression tests (including 14 focused security tests) passed in local executor. Python compilation and manifest verified. Streamlit/Kite dependencies are not installed there; real browser/login and live market testing still require deployment.
- Unauthenticated/invalid/missing configuration denies access; old optional auth flag does not bypass. Valid owner password unlocks; wrong password denied; no more than 5 attempts/minute.
- Password rotation and 8-hour expiry revoke access; locking clears the browser session. Fragment guards block access without reauthentication. Existing research and ranking regression remains.
- Check fresh incognito browser: hosting auth should prevent non-invited account opening app. Owner account should see password screen, no market tables until valid password. Check owner report, DB verification, live feed, explicit Lock.
- If GitHub access or Streamlit settings are unavailable, deployment and hosted privacy are not completed. This source upgrade alone does not secure the existing publicly accessible app.
