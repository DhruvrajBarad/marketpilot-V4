"""Explicit constituent mapping; never substitute the full instrument master."""
import pandas as pd
import requests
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
