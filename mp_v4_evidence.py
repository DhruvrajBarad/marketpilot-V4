"""Provenance for filings and direct article checks; no claim of fact verification."""
import csv
import io
import json
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from difflib import SequenceMatcher

# Fixed, explicit public hosts only. No arbitrary URL requests or redirect following.
PUBLIC_HOSTS = {"www.nseindia.com","nseindia.com","archives.nseindia.com",
                "www.bseindia.com","bseindia.com","www.business-standard.com",
                "www.thehindubusinessline.com","www.livemint.com","economictimes.indiatimes.com",
                "www.moneycontrol.com","www.reuters.com"}
EXCHANGE_HOSTS = {"www.nseindia.com","nseindia.com","archives.nseindia.com","www.bseindia.com","bseindia.com"}
def valid_source_url(url, hosts=PUBLIC_HOSTS):
    try:
        p = urlsplit(url)
        return p.scheme == "https" and p.hostname in hosts and not p.username and not p.password and p.port in (None,443)
    except ValueError:
        return False

def parse_time(value):
    try:
        dt = datetime.fromisoformat(str(value).replace("Z","+00:00"))
        if dt.tzinfo is None or dt > datetime.now(timezone.utc):
            return None
        return dt.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError):
        return None

def provider_dates(info, statements):
    def epoch(key):
        try:
            return datetime.fromtimestamp(float(info[key]), timezone.utc).date().isoformat()
        except (KeyError, TypeError, ValueError, OverflowError, OSError):
            return None
    return {"Profile retrieved UTC": info.get("Retrieved UTC"),
            "Statements retrieved UTC": statements.get("Retrieved UTC"),
            "Statement period": statements.get("Statement Period"),
            "Provider most recent quarter": epoch("mostRecentQuarter"),
            "Provider last fiscal year end": epoch("lastFiscalYearEnd"),
            "Provider update timestamp": None,
            "Update status": "NOT DISCLOSED BY PROVIDER"}

def filing_rows(path, ticker):
    """User-maintained register, not independently verified; timestamp is filing publication only."""
    try:
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except (OSError, csv.Error):
        return []
    output = []
    for row in rows:
        if str(row.get("ticker","")).strip().upper() != ticker.upper():
            continue
        stamp = parse_time(row.get("published_at"))
        url = row.get("source_url","")
        if stamp and valid_source_url(url, EXCHANGE_HOSTS):
            output.append({"Filing published UTC (user supplied)":stamp, "Statement period":row.get("period"),
                           "Official source URL":url, "Evidence status":"USER-SUPPLIED; NOT INDEPENDENTLY VERIFIED"})
    return sorted(output,key=lambda row:row["Filing published UTC (user supplied)"],reverse=True)[:10]

class _Metadata(HTMLParser):
    def __init__(self):
        super().__init__()
        self.values = {}
    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta":
            k = a.get("property") or a.get("name") or a.get("itemprop")
            if k and a.get("content"):
                self.values.setdefault(k.lower(), a["content"])

class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def compare_article_metadata(html, expected_title):
    parser = _Metadata()
    parser.feed(html)
    title = parser.values.get("og:title") or parser.values.get("twitter:title")
    published = parse_time(parser.values.get("article:published_time") or parser.values.get("datepublished"))
    norm = lambda x: " ".join(re.findall(r"[a-z0-9]+", str(x).lower().rsplit(" - ",1)[0]))
    similarity = SequenceMatcher(None, norm(title or ""), norm(expected_title)).ratio() if title else 0.0
    return {"Original page title":title, "Original page publication UTC":published,
            "Title similarity":round(similarity,2),
            "Article evidence":"METADATA MATCH" if similarity >= .85 and published else "UNVERIFIED / METADATA INCOMPLETE",
            "Fact verification":"NOT ESTABLISHED"}

def check_article(url, expected_title, expected_publisher="", rss_published=None):
    if not valid_source_url(url):
        return {"Article evidence":"UNSUPPORTED SOURCE — open and review manually","Fact verification":"NOT ESTABLISHED"}
    try:
        opener = build_opener(_NoRedirect)
        with opener.open(Request(url, headers={"User-Agent":"MarketPilot/4.0 (metadata check)","Accept":"text/html"}),timeout=8) as response:
            if response.headers.get_content_type() != "text/html":
                return {"Article evidence":"NOT HTML", "Fact verification":"NOT ESTABLISHED"}
            data = response.read(512_001)
            if len(data)>512_000:
                return {"Article evidence":"PAGE TOO LARGE", "Fact verification":"NOT ESTABLISHED"}
        result = {"Checked URL":url, **compare_article_metadata(data.decode("utf-8",errors="replace"),expected_title)}
        publisher = (urlsplit(url).hostname or "").removeprefix("www.")
        expected = str(expected_publisher or "").lower().removeprefix("www.")
        result["Publisher domain match"] = publisher == expected if expected else None
        article_date = result.get("Original page publication UTC")
        rss_date = parse_time(rss_published)
        result["Publication time difference (s)"] = abs((datetime.fromisoformat(article_date)-datetime.fromisoformat(rss_date)).total_seconds()) if article_date and rss_date else None
        return result
    except Exception as exc:
        return {"Article evidence":"SOURCE UNAVAILABLE: "+type(exc).__name__,"Fact verification":"NOT ESTABLISHED"}
