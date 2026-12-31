"""Validated official-source downloads; no guessed constituent or holiday records."""
import io
from urllib.parse import urlparse
from datetime import datetime
import pandas as pd
import requests
from universe500 import read_members,read_constituent_metadata,ConstituentMembers

def official_download(url, domains):
    parsed = urlparse(url)
    if parsed.scheme != "https" or not any(parsed.hostname == d or (parsed.hostname or "").endswith("." + d) for d in domains):
        raise ValueError("Configure an HTTPS official exchange source URL.")
    r = requests.get(url, timeout=20, headers={"User-Agent":"Mozilla/5.0"}, allow_redirects=False)
    r.raise_for_status()
    if r.status_code != 200 or len(r.content)>10_000_000:
        raise ValueError("Official source returned an unsupported response.")
    return r.content

def bse_members(url):
    content=official_download(url, ("bseindia.com","bseindices.com","raw.githubusercontent.com"))
    members = list(dict.fromkeys(read_members(content)))
    if not 500 <= len(members) <= 501:
        raise ValueError(f"Expected 500–501 distinct BSE constituents; received {len(members)}")
    return ConstituentMembers(members,read_constituent_metadata(content,"BSE"))

def parse_calendar(data):
    df = pd.read_csv(io.BytesIO(data), dtype=str).fillna("")
    required = {"date","status","open","close"}
    if not required.issubset(df.columns):
        raise ValueError("Calendar requires date,status,open,close columns")
    result = {}
    for row in df.to_dict("records"):
        day = datetime.strptime(row["date"], "%Y-%m-%d").date()
        status = row["status"].upper()
        if status not in {"OPEN","CLOSED"} or day in result:
            raise ValueError("Invalid or duplicate calendar session")
        if status == "OPEN":
            start = datetime.strptime(row["open"], "%H:%M").time()
            end = datetime.strptime(row["close"], "%H:%M").time()
            if start >= end: raise ValueError("Invalid session hours")
        else: start = end = None
        result[day] = (status,start,end)
    return result

def session_state(now, calendar):
    entry = calendar.get(now.date())
    if entry is None: return "UNVERIFIED"
    status,start,end = entry
    return "OPEN" if status == "OPEN" and start <= now.time() < end else "CLOSED"

def nse_holidays():
    headers = {"User-Agent":"Mozilla/5.0", "Accept":"application/json,text/html,*/*",
               "Referer":"https://www.nseindia.com/"}
    with requests.Session() as session:
        session.headers.update(headers)
        session.get("https://www.nseindia.com/", timeout=8)
        response = session.get("https://www.nseindia.com/api/holiday-master?type=trading", timeout=10)
        response.raise_for_status()
        payload = response.json()
    rows = payload.get("CM")
    if not isinstance(rows, list) or not rows:
        raise ValueError("NSE cash-market holiday list missing")
    return {datetime.strptime(row["tradingDate"], "%d-%b-%Y").date():
            str(row.get("description","")) for row in rows}

def library_session(now):
    import exchange_calendars as xcals
    cal = xcals.get_calendar("XBOM")
    day = pd.Timestamp(now.date())
    if day < pd.Timestamp(cal.first_session).tz_localize(None) or day > pd.Timestamp(cal.last_session).tz_localize(None):
        return "UNVERIFIED"
    if not cal.is_session(day):
        return "CLOSED"
    stamp = pd.Timestamp(now)
    if stamp.tzinfo is None:
        stamp = stamp.tz_localize("Asia/Kolkata")
    return "OPEN" if cal.session_open(day) <= stamp < cal.session_close(day) else "CLOSED"

def cached_bse_members(url, cache_path):
    import json
    from pathlib import Path
    from datetime import timezone
    path = Path(cache_path)
    try:
        members = bse_members(url)
    except Exception:
        record = json.loads(path.read_text())
        if record.get("url") != url or not 500 <= len(set(record["members"])) <= 501:
            raise ValueError("No valid cached constituent snapshot for configured URL")
        return ConstituentMembers(record["members"],record.get("metadata",{})), "CACHED snapshot downloaded " + record["downloaded_at"]
    record = {"url":url,"members":members,"metadata":getattr(members,"metadata",{}),"downloaded_at":datetime.now(timezone.utc).isoformat()}
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        temp = path.with_suffix(".tmp")
        temp.write_text(json.dumps(record))
        temp.replace(path)
    except OSError:
        pass
    return members, "Downloaded " + record["downloaded_at"]
