"""Explicit constituent mapping; never substitute the full instrument master."""
import pandas as pd
import io

NSE_URL='https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv'
BSE_URL='https://www.bseindia.com/indices/IndexArchiveData.html'

def map_members(master, exchange, members):
    subset=master.loc[master.exchange.eq(exchange)].copy()
    wanted=set(str(x).strip().upper() for x in members if str(x).strip())
    if not 500 <= len(wanted) <= (501 if exchange == "BSE" else 500):
        raise ValueError(f'{exchange}: expected 500–501 distinct constituent codes, got {len(wanted)}')
    keys=subset.tradingsymbol.astype(str).str.upper()
    codes=subset.exchange_token.astype(str).str.replace(r'\.0$', '', regex=True) if 'exchange_token' in subset else keys
    found=subset.loc[keys.isin(wanted)|codes.isin(wanted)].drop_duplicates('instrument_token')
    matched=set(keys.loc[found.index])|set(codes.loc[found.index])
    missing=sorted(wanted-matched)
    if len(found)>(501 if exchange == "BSE" else 500): raise ValueError('Ambiguous constituent mapping; check input codes')
    return found,missing

def read_members(data):
    df=pd.read_csv(io.BytesIO(data),dtype=str)
    cols={str(c).strip().lower():c for c in df.columns}
    for name in ('scrip code','security code','bse code','symbol','tradingsymbol','security id','code'):
        if name in cols: return df[cols[name]].dropna().str.strip().tolist()
    raise ValueError('CSV must contain Symbol, Scrip Code or Security Code column')

def read_constituent_metadata(data,exchange="NSE"):
    """Optional official metadata, exact symbol/ISIN only; absent columns stay absent."""
    df=pd.read_csv(io.BytesIO(data),dtype=str).fillna("")
    cols={str(c).strip().lower():c for c in df.columns}
    code_col=next((cols[k] for k in (("symbol",) if exchange=="NSE" else ("scrip code","security code","bse code","symbol","security id","code")) if k in cols),None)
    if code_col is None:return {}
    result={}
    for row in df.to_dict("records"):
        symbol=str(row[code_col]).strip().upper().removesuffix(".0") if exchange=="BSE" else str(row[code_col]).strip().upper()
        if not symbol:continue
        industry=str(row.get(cols.get("industry",cols.get("sector","")),"")).strip()
        name=str(row.get(cols.get("company name",cols.get("security name","")),"")).strip()
        isin=str(row.get(cols.get("isin code",cols.get("isin","")),"")).strip().upper()
        result[symbol]={"sector":industry,"shortName":name,"isin":isin,"classification_source":"Nifty Indices constituent CSV" if exchange=="NSE" else "Configured BSE constituent CSV"}
    return result

class ConstituentMembers(list):
    def __init__(self,values,metadata=None):
        super().__init__(values);self.metadata=metadata or {}
