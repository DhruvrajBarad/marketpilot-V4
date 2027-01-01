"""Exact, conservative company identity for V5.1 headlines and NSE cash series."""
import re

NSE_SUFFIXES=("EQ","BE","BZ","RR","RT","IV","ID")
DELIVERY_ONLY={"BE","BZ","RT","ID"}
GENERIC={"india","limited","ltd","inc","company","corporation","industries","industrial","group","bank","banks","finance","financial","services","capital","market","markets","stock","stocks","power","energy","auto","steel","cement","properties","global","national","international","technology","technologies","health","life","insurance","gold","green","media","trust","reit","invit"}
def norm(s):
    return " ".join(re.findall(r"[a-z0-9]+",str(s if s is not None else "").lower()))
def name_phrase(s):
    return re.sub(r"\b(?:limited|ltd|inc|plc)\b","",norm(s)).strip()
def symbol_root(symbol):
    raw=str(symbol if symbol is not None else "").upper().strip()
    parts=raw.rsplit("-",1)
    return parts[0] if len(parts)==2 and parts[1] in NSE_SUFFIXES else raw
def series_of(symbol):
    parts=str(symbol if symbol is not None else "").upper().rsplit("-",1)
    return parts[1] if len(parts)==2 and parts[1] in NSE_SUFFIXES else "EQ"
def identity_match(title,company,symbol,other_names=()):
    """Require a specific complete issuer phrase or explicit ticker. Never any one
    word from a multiword issuer. Ignore publisher suffix and unrelated snippets."""
    head=str(title or "").split(" - ")[0]
    normalized=" "+norm(head)+" "
    for raw in (company,*other_names):
        phrase=" ".join(name_phrase(raw).split())
        words=phrase.split()
        if not words:continue
        if len(words)>=2 and any(w not in GENERIC and len(w)>=3 for w in words) and " "+phrase+" " in normalized:return True
        if len(words)==1 and len(phrase)>=6 and phrase not in GENERIC and " "+phrase+" " in normalized:return True
    ticker=symbol_root(symbol)
    if len(ticker)>=3 and any(c.isalpha() for c in ticker) and ticker.lower() not in GENERIC:
        if re.search(r"(?<![A-Za-z0-9])"+re.escape(ticker)+r"(?![A-Za-z0-9])",head):return True
        phrase=norm(ticker)
        if len(phrase.split())>=2 and " "+phrase+" " in normalized:return True
    return False
def item_matches(title,item):
    return identity_match(title,item.get("Official Name") or item.get("Name",""),item.get("Symbol",""),(item.get("Name"),))

HARD_HEADLINE=re.compile(r"(?i)\b(?:fraud|default|insolvency|auditor.{0,20}resign|regulatory (?:penalty|action|investigation)|tax (?:demand|penalty)|gst demand|penalty imposed|suspension|profit warning|cuts? guidance|board meeting|quarterly results|financial results|merger|demerger|acquisition|takeover|rights issue|stock split|bonus issue|buyback)\b")
HARD_OFFICIAL={"FRAUD","DEFAULT","REGULATORY","AUDITOR RESIGNATION","SUSPENSION","RISK KEYWORD REVIEW","RESULTS","GUIDANCE","BOARD MEETING","SPLIT","BONUS","RIGHTS","DEMERGER","DIVIDEND"}
def alert_severity(category,title,official):
    """Risk review is not a factual assertion about a headline. Ordinary issuer
    price movement, ratings and positive/negative opinion cause re-research only."""
    return "MATERIAL_REVIEW" if (official and str(category).upper() in HARD_OFFICIAL) or HARD_HEADLINE.search(str(title)) else "REFRESH_ONLY"
