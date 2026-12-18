# MarketPilot V4 – 24x7 VPS Deployment (Gujarati)

## શા માટે VPS?
Streamlit Community Cloud નિષ્ક્રિય એપને sleep કરી શકે છે. ત્યાં permanent always-awake switch નથી. Scheduled pings માત્ર workaround છે અને 24x7 guarantee નથી. વિશ્વસનીય uptime માટે appને always-on VPS પર ચલાવો.

## ભલામણ કરેલું માળખું
- Ubuntu 22.04/24.04 VPS; શરૂઆત માટે 2 vCPU અને 4 GB RAM, SSD 40 GB (વાસ્તવિક load પ્રમાણે વધારવું).
- Docker Compose `restart: unless-stopped` અને container healthcheck.
- Caddy/Nginx reverse proxy સાથે HTTPS.
- `.env`માં credentials; GitHubમાં ક્યારેય commit ન કરવી.
- Daily Zerodha access-token re-authentication જરૂરી રહે છે; VPS uptime token expiryને દૂર કરતું નથી.

## Deployment
1. VPS લો અને DNSમાં તમારા domainનું A record VPS IPv4 તરફ point કરો.
2. Ubuntuમાં Docker Engine અને Compose plugin install કરો: https://docs.docker.com/engine/install/ubuntu/
3. ZIP extract કરો અથવા private Git repository clone કરો.
4. `cp .env.example .env` કરીને `.env`માં `KITE_API_KEY`, `KITE_API_SECRET`, તથા `KITE_TOKEN_ENCRYPTION_KEY` અને જરૂરી BSE constituent configuration ઉમેરો. Secrets ક્યારેય chat/GitHubમાં ન મોકલો.
5. `docker compose up -d --build` ચલાવો (અથવા `bash deploy/vps-ubuntu.sh`).
6. TLS માટે host પર Caddy install કરો અને `deploy/Caddyfile.example`માં domain બદલીને Caddy configurationમાં reverse_proxy `127.0.0.1:8501` સેટ કરો. Firewallમાં માત્ર 80/443 જાહેર રાખો; 8501 localhost-bound છે.
7. તપાસો: `docker compose ps`, `docker compose logs -f marketpilot` અને `curl http://127.0.0.1:8501/_stcore/health`.

## Restart / update
- Restart: `docker compose restart marketpilot`
- Update code: નવી ફાઇલો મૂકી `docker compose up -d --build`
- Logs: `docker compose logs --tail=200 marketpilot`
- Stop: `docker compose down` (persistent named volume રહે છે).

## મહત્વપૂર્ણ મર્યાદાઓ
- આ package VPS-ready છે; VPS account બનાવવું, DNS, firewall, TLS અને deployment તમારા hosting accountમાં ચલાવવું પડશે. આ ચેટમાંથી તમારા VPSમાં login/deploy કરી શકાયું નથી.
- Container restart policy server reboot/process crash પછી recovery આપે છે; VPS provider/network/region outage સામે 100% uptime guarantee નથી. Provider monitoring અને backup રાખો.
- Streamlit Community Cloud પર આ Docker configuration લાગુ પડતી નથી; તેને VPS પર નવી deployment તરીકે ચલાવવી પડશે.
- Zerodha OAuth redirect URL તમારા VPS domain સાથે મેળ ખાય તે Developer Consoleમાં અપડેટ કરવી પડશે. Access token expiry પછી દર trading day login/reauthorize કરવાની જરૂર પડી શકે છે.
- Streamlit session memory restart પછી reset થાય છે. Critical state (cache/jobs) માટે persistent database/volume implementation અલગથી કરવી જોઈએ.
- Market closed હોય ત્યારે live ticks નહીં આવે; app server online હોવું અને market feed active હોવું બે જુદી બાબતો છે.


### Zerodha Access Token storage
MarketPilot Access Tokenને encrypted `data/kite_session.enc` ફાઇલમાં સંગ્રહે છે. Docker Composeનું persistent `/app/data` volume app restart પછી encrypted token જાળવે છે. Token expire થયા પછી યુઝરે Zerodha Login અને 2FA ફરી પૂર્ણ કરવું પડે છે; unattended automatic renewal supported નથી.


## Zerodha Access Token Encryption (અનિવાર્ય)

MarketPilot હવે Access Tokenને Fernet authenticated encryption વડે `data/kite_session.enc`માં સંગ્રહિત કરે છે. Encryption key અલગથી VPSની `.env` ફાઇલમાં `KITE_TOKEN_ENCRYPTION_KEY` તરીકે રાખવાની છે. Keyને ZIP, Git અથવા Docker imageમાં ન મૂકો.

પ્રથમ વખત VPS પર key બનાવો (એક જ વખત):

```bash
cd /path/to/MarketPilot_V4
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

આઉટપુટને `.env`માં નીચે મુજબ ઉમેરો:

```dotenv
KITE_TOKEN_ENCRYPTION_KEY=અહીં_જનરેટ_થયેલી_કી_મૂકો
```

પછી `.env`ની permissions મર્યાદિત કરો અને એપ ફરી શરૂ કરો:

```bash
chmod 600 .env
docker compose up -d --build
```

જૂના વર્ઝનની `data/kite_session.json` plaintext token ફાઇલ હોય તો નવી એપ યોગ્ય encryption key ઉપલબ્ધ થયા પછી તેને પ્રથમ load સમયે encrypted ફાઇલમાં migrate કરીને જૂની plaintext ફાઇલ દૂર કરશે. Migration પહેલાં `KITE_TOKEN_ENCRYPTION_KEY` સેટ હોવી જરૂરી છે. Key ખોવાઈ જાય તો જૂનો encrypted token decrypt થઈ શકશે નહીં; નવી Zerodha Login કરીને token ફરી બનાવવો પડશે. Keyનો સુરક્ષિત offline backup રાખો.

For this one-click edition: log in to Zerodha and press Generate V4 Report. The app has no separate research tabs. After any process restart, generate again. See README_GU.md.
