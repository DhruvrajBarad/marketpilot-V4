"""Strict instrument resolution, using only the current Kite master."""
import re
import pandas as pd

ALIASES = {
    "^NSEI": ("NSE", ("NIFTY 50", "NIFTY")),
    "^BSESN": ("BSE", ("SENSEX", "S&P BSE SENSEX", "BSE SENSEX")),
    "^NSEBANK": ("NSE", ("NIFTY BANK",)),
    "^CNXIT": ("NSE", ("NIFTY IT",)),
    "^CNXFIN": ("NSE", ("NIFTY FIN SERVICE", "NIFTY FINANCIAL SERVICES")),
    "^CNXPHARMA": ("NSE", ("NIFTY PHARMA",)),
    "^CNXAUTO": ("NSE", ("NIFTY AUTO",)),
    "^CNXFMCG": ("NSE", ("NIFTY FMCG",)),
    "^CNXMETAL": ("NSE", ("NIFTY METAL",)),
    "^CNXREALTY": ("NSE", ("NIFTY REALTY",)),
    "^CNXENERGY": ("NSE", ("NIFTY ENERGY",)),
    "^CNXINFRA": ("NSE", ("NIFTY INFRA", "NIFTY INFRASTRUCTURE")),
    "^CNXMEDIA": ("NSE", ("NIFTY MEDIA",)),
    "^CNXPSUBANK": ("NSE", ("NIFTY PSU BANK",)),
    "NIFTY 500": ("NSE", ("NIFTY 500",)),
    "BSE 500": ("BSE", ("BSE 500", "BSE500", "S&P BSE 500")),
}

def _norm(value):
    return re.sub(r"[^A-Z0-9]", "", str(value).upper())

def resolve_instrument(master, ticker, overrides=None):
    """Resolve exact symbols/codes or explicitly approved aliases. Never fuzzy guess."""
    if master is None or master.empty:
        return None, "INSTRUMENT_MASTER_EMPTY"
    key = str(ticker).strip().upper()
    explicit = (overrides or {}).get(key)
    if explicit:
        if ":" not in explicit:
            return None, "INVALID_ALIAS"
        exchange, symbol = explicit.split(":", 1)
        names = (symbol,)
    elif key in ALIASES:
        exchange, names = ALIASES[key]
    elif ":" in key:
        exchange, symbol = key.split(":", 1)
        names = (symbol,)
    elif key.endswith((".NS", ".BO")):
        exchange, names = ("BSE" if key.endswith(".BO") else "NSE"), (key[:-3],)
    elif key.startswith("^"):
        return None, "INDEX_ALIAS_REQUIRED"
    else:
        exchange, names = "NSE", (key,)
    subset = master.loc[master["exchange"].astype(str).str.upper().eq(exchange.upper())]
    symbols = subset["tradingsymbol"].astype(str).str.upper()
    matches = subset.loc[symbols.isin([s.upper() for s in names])]
    if matches.empty and exchange == "BSE" and len(names) == 1 and names[0].isdigit() and "exchange_token" in subset:
        matches = subset.loc[subset["exchange_token"].astype(str).str.replace(r"\.0$", "", regex=True).eq(names[0])]
    if matches.empty and key in ALIASES and not explicit and "segment" in subset:
        indices = subset.loc[subset["segment"].astype(str).str.upper().eq("INDICES")]
        allowed = {_norm(s) for s in names}
        matches = indices.loc[indices["tradingsymbol"].map(_norm).isin(allowed)]
    if key in ALIASES and "segment" in matches:
        matches = matches.loc[matches["segment"].astype(str).str.upper().eq("INDICES")]
    matches = matches.drop_duplicates("instrument_token")
    if len(matches) != 1:
        return None, "AMBIGUOUS_MAPPING" if len(matches) > 1 else "MAPPING_UNAVAILABLE"
    return int(matches.iloc[0]["instrument_token"]), "MAPPED"

def read_aliases(path):
    import json
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k).upper():str(v).upper() for k,v in data.items() if isinstance(v,str)}
    except (OSError, ValueError, AttributeError):
        return {}
