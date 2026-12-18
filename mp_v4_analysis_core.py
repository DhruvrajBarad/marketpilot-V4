"""Shared, Streamlit-independent market research calculations."""
from __future__ import annotations
import re
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import quote_plus
import numpy as np
import pandas as pd
from mp_v4_quality import utc_now, corroboration
from mp_v4_evidence import provider_dates

MARKET_TZ = ZoneInfo("Asia/Kolkata")
def _india_now():
    return datetime.now(MARKET_TZ)
def _to_india_timestamp(value):
    ts = pd.Timestamp(value)
    return ts.tz_localize(MARKET_TZ) if ts.tzinfo is None else ts.tz_convert(MARKET_TZ)


SECTOR_INDEX_MAP = {
    "information technology": "^CNXIT", "it": "^CNXIT", "financial services": "^CNXFIN",
    "financial": "^CNXFIN", "banks": "^NSEBANK", "banking": "^NSEBANK",
    "pharma": "^CNXPHARMA", "healthcare": "^CNXPHARMA", "automobile": "^CNXAUTO",
    "auto": "^CNXAUTO", "fmcg": "^CNXFMCG", "metals": "^CNXMETAL",
    "metal": "^CNXMETAL", "real estate": "^CNXREALTY", "realty": "^CNXREALTY",
    "energy": "^CNXENERGY", "infrastructure": "^CNXINFRA", "media": "^CNXMEDIA",
    "psu bank": "^CNXPSUBANK", "oil gas": "^CNXENERGY",
}

def get_fundamental_profile(ticker: str):
    """Yahoo Finance company profile/fundamental snapshot; fields may be missing or stale."""
    try:
        import yfinance as yf
        info = yf.Ticker(ticker).get_info()
        if not isinstance(info, dict):
            return {}
        fields = [
            "shortName", "sector", "industry", "marketCap", "trailingPE", "forwardPE",
            "priceToBook", "returnOnEquity", "profitMargins", "revenueGrowth",
            "earningsGrowth", "debtToEquity", "currentRatio", "dividendYield",
            "freeCashflow", "totalRevenue", "totalDebt", "totalCash", "bookValue",
        ]
        return {**{k: info.get(k) for k in fields if info.get(k) is not None}, "Retrieved UTC": utc_now(), "mostRecentQuarter": info.get("mostRecentQuarter"), "lastFiscalYearEnd": info.get("lastFiscalYearEnd")}
    except Exception:
        return {}

def _statement_value(frame, candidates, col_index=0):
    if frame is None or getattr(frame, "empty", True):
        return None
    try:
        cols = list(frame.columns)
        if not cols:
            return None
        col = cols[col_index] if len(cols) > abs(col_index) else cols[0]
        lookup = {str(x).strip().lower(): x for x in frame.index}
        for candidate in candidates:
            key = lookup.get(candidate.lower())
            if key is not None:
                value = pd.to_numeric(frame.loc[key, col], errors="coerce")
                if pd.notna(value):
                    return float(value)
    except Exception:
        return None
    return None

def get_financial_statement_snapshot(ticker: str):
    """Fetch reported statements from Yahoo Finance; never treats quote profile as audited filing."""
    try:
        import yfinance as yf
        obj = yf.Ticker(ticker)
        q_inc = getattr(obj, "quarterly_income_stmt", pd.DataFrame())
        a_inc = getattr(obj, "income_stmt", pd.DataFrame())
        q_bal = getattr(obj, "quarterly_balance_sheet", pd.DataFrame())
        a_bal = getattr(obj, "balance_sheet", pd.DataFrame())
        q_cf = getattr(obj, "quarterly_cashflow", pd.DataFrame())
        a_cf = getattr(obj, "cashflow", pd.DataFrame())
        income = q_inc if q_inc is not None and not q_inc.empty else a_inc
        balance = q_bal if q_bal is not None and not q_bal.empty else a_bal
        cashflow = q_cf if q_cf is not None and not q_cf.empty else a_cf
        is_quarterly = income is q_inc
        revenue = _statement_value(income, ["Total Revenue", "Operating Revenue", "Revenue"])
        net_income = _statement_value(income, ["Net Income", "Net Income Common Stockholders", "Net Income Continuous Operations"])
        operating_income = _statement_value(income, ["Operating Income", "EBIT"])
        interest_expense = _statement_value(income, ["Interest Expense", "Interest Expense Non Operating"])
        eps = _statement_value(income, ["Diluted EPS", "Basic EPS"])
        total_debt = _statement_value(balance, ["Total Debt", "Long Term Debt And Capital Lease Obligation"])
        equity = _statement_value(balance, ["Stockholders Equity", "Total Equity Gross Minority Interest", "Common Stock Equity"])
        current_assets = _statement_value(balance, ["Current Assets"])
        current_liabilities = _statement_value(balance, ["Current Liabilities"])
        cash = _statement_value(balance, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"])
        free_cash_flow = _statement_value(cashflow, ["Free Cash Flow"])
        if free_cash_flow is None:
            op_cf = _statement_value(cashflow, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"])
            capex = _statement_value(cashflow, ["Capital Expenditure", "Capital Expenditures"])
            if op_cf is not None and capex is not None:
                free_cash_flow = op_cf + capex  # capex is normally negative in provider statements
        prior_revenue = _statement_value(income, ["Total Revenue", "Operating Revenue", "Revenue"], 4 if is_quarterly and len(income.columns) >= 5 else 1)
        prior_profit = _statement_value(income, ["Net Income", "Net Income Common Stockholders", "Net Income Continuous Operations"], 4 if is_quarterly and len(income.columns) >= 5 else 1)
        revenue_growth_stmt = (revenue / prior_revenue - 1) if revenue is not None and prior_revenue not in (None, 0) else None
        profit_growth_stmt = (net_income / prior_profit - 1) if net_income is not None and prior_profit not in (None, 0) else None
        period = str(income.columns[0]) if income is not None and not income.empty else "Not reported"
        return {
            "Revenue": revenue, "Net Income": net_income, "Operating Income": operating_income,
            "EPS": eps, "Total Debt": total_debt, "Equity": equity,
            "Current Assets": current_assets, "Current Liabilities": current_liabilities,
            "Cash": cash, "Free Cash Flow": free_cash_flow, "Interest Expense": interest_expense,
            "Statement Revenue Growth": revenue_growth_stmt, "Statement Profit Growth": profit_growth_stmt,
            "Retrieved UTC": utc_now(), "Statement Period": period, "Statement Basis": "Quarterly" if is_quarterly else "Annual / latest available",
            "ROCE Estimate": (operating_income / (total_debt + equity - (cash or 0))) if all(safe_number(x) is not None for x in (operating_income, total_debt, equity)) and (total_debt + equity - (cash or 0)) > 0 else None,
            "Interest Coverage Estimate": (operating_income / abs(interest_expense)) if safe_number(operating_income) is not None and safe_number(interest_expense) not in (None, 0) else None,
            "Current Ratio Statement": (current_assets / current_liabilities) if safe_number(current_assets) is not None and safe_number(current_liabilities) not in (None, 0) else None,
        }
    except Exception as exc:
        return {"_error": str(exc)}

def fundamental_assessment_v3(ticker: str):
    info = get_fundamental_profile(ticker) or {}
    stmt = get_financial_statement_snapshot(ticker) or {}
    if not info and not stmt:
        return {"Available": False, "Score": None, "Coverage": 0, "Rating": "Unavailable", "Metrics": {}, "Notes": ["No fundamental data returned."]}
    sector = str(info.get("sector", "")).lower()
    is_financial = any(x in sector for x in ["financial", "bank"])
    roe = safe_number(info.get("returnOnEquity"))
    margin = safe_number(info.get("profitMargins"))
    rev_growth = safe_number(stmt.get("Statement Revenue Growth"))
    if rev_growth is None: rev_growth = safe_number(info.get("revenueGrowth"))
    profit_growth = safe_number(stmt.get("Statement Profit Growth"))
    if profit_growth is None: profit_growth = safe_number(info.get("earningsGrowth"))
    debt_equity = safe_number(info.get("debtToEquity"))
    current_ratio = safe_number(stmt.get("Current Ratio Statement"))
    if current_ratio is None: current_ratio = safe_number(info.get("currentRatio"))
    roce = safe_number(stmt.get("ROCE Estimate"))
    fcf = safe_number(stmt.get("Free Cash Flow"))
    interest_cover = safe_number(stmt.get("Interest Coverage Estimate"))
    metrics = {
        "ROE": roe, "ROCE (estimated)": roce, "Net profit margin": margin,
        "Revenue growth": rev_growth, "Net profit growth": profit_growth,
        "Debt / Equity": debt_equity, "Current ratio": current_ratio,
        "Interest coverage (estimated)": interest_cover, "Free cash flow": fcf,
        "Trailing P/E": safe_number(info.get("trailingPE")), "Forward P/E": safe_number(info.get("forwardPE")),
        "Price / Book": safe_number(info.get("priceToBook")), "Dividend yield": safe_number(info.get("dividendYield")),
        "Market capitalisation": safe_number(info.get("marketCap")), "EPS (latest statement)": safe_number(stmt.get("EPS")),
        "Latest revenue": safe_number(stmt.get("Revenue")), "Latest net income": safe_number(stmt.get("Net Income")),
        "Total debt (statement)": safe_number(stmt.get("Total Debt")), "Shareholders equity (statement)": safe_number(stmt.get("Equity")),
        "Cash and equivalents (statement)": safe_number(stmt.get("Cash")),
        "Promoter holding": None, "Pledged shares": None,
    }
    # Each check contributes points only when its underlying metric is valid.
    checks = []
    def add_check(name, value, weight, scorer):
        number = safe_number(value)
        if number is not None:
            checks.append((name, number, float(weight), float(scorer(number))))
    add_check("ROE", roe, 1.5, lambda x: 1.5 if x >= .15 else .75 if x >= .08 else 0)
    add_check("ROCE", roce, 1.5, lambda x: 1.5 if x >= .15 else .75 if x >= .08 else 0)
    add_check("Profit margin", margin, 1.0, lambda x: 1.0 if x >= .12 else .5 if x > 0 else 0)
    add_check("Revenue growth", rev_growth, 1.0, lambda x: 1.0 if x >= .10 else .5 if x > 0 else 0)
    add_check("Profit growth", profit_growth, 1.0, lambda x: 1.0 if x >= .10 else .5 if x > 0 else 0)
    if not is_financial:
        add_check("Debt/equity", debt_equity, 1.0, lambda x: 1.0 if x <= 50 else .5 if x <= 100 else 0)
        add_check("Current ratio", current_ratio, .75, lambda x: .75 if x >= 1.5 else .375 if x >= 1 else 0)
        add_check("Interest coverage", interest_cover, .75, lambda x: .75 if x >= 3 else .375 if x >= 1.5 else 0)
    add_check("Free cash flow", fcf, .75, lambda x: .75 if x > 0 else 0)
    available_weight = sum(x[2] for x in checks)
    earned_points = sum(x[3] for x in checks)
    max_weight = 6.75 if is_financial else 9.25
    # Normalize to 10 using only available evidence; coverage separately penalizes sparse data.
    score = round(float(np.clip(earned_points / available_weight * 10, 0, 10)), 1) if available_weight > 0 else None
    coverage = round(float(np.clip(available_weight / max_weight * 100, 0, 100)), 1)
    rating = "Strong" if score is not None and score >= 7.5 else "Moderate" if score is not None and score >= 5 else "Weak / Review" if score is not None else "Unavailable"
    notes = [f"Financial statement period: {stmt.get('Statement Period', 'N/A')} ({stmt.get('Statement Basis', 'N/A')}).",
             "ROCE and interest coverage are estimates derived from provider statement line items; validate against filed results.",
             "Promoter holding and pledged-share data are not assumed when unavailable; check NSE/BSE shareholding filings.",
             f"Fundamental data coverage: {coverage}% ({available_weight:.2f}/{max_weight:.2f} weighted metric points)."]
    if stmt.get("_error"):
        notes.append("Statement provider issue: " + str(stmt["_error"])[:180])
    return {"Available": score is not None, "Score": score, "Coverage": coverage, "Rating": rating,
            "Metrics": metrics, "Profile": info, "Statements": stmt, "Notes": notes, "Financial Sector": is_financial,
            "Data Source": "Yahoo Finance / yfinance (external research)", "Retrieved UTC": info.get("Retrieved UTC"), "Statement Period": stmt.get("Statement Period"), "Provider Updated Time": None, "Provider Most Recent Quarter": info.get("mostRecentQuarter"), "Provenance": provider_dates(info, stmt)}

def fetch_comprehensive_news(symbol: str, company_name: str = "", limit: int = 24, query_limit: int = 6):
    """Retrieve accessible Google News RSS headlines/snippets from multiple targeted queries."""
    clean = symbol.upper().replace(".NS", "").replace(".BO", "")
    name = (company_name or clean).strip()
    queries = [f'"{name}" stock India', f'"{name}" quarterly results OR earnings',
               f'"{name}" NSE announcement OR order OR contract', f'"{clean}" shares India company news', f'site:nseindia.com "{clean}" corporate announcement', f'site:bseindia.com "{clean}" corporate announcement']
    collected, seen = [], set()
    import xml.etree.ElementTree as ET
    for query in queries[:query_limit]:
        url = "https://news.google.com/rss/search?q=" + quote_plus(query + " when:90d") + "&hl=en-IN&gl=IN&ceid=IN:en"
        try:
            import requests
            response = requests.get(url, headers={"User-Agent": "Mozilla/5.0 (compatible; MarketPilotResearch/3.0)"}, timeout=12)
            response.raise_for_status()
            root = ET.fromstring(response.content)
            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                published = (item.findtext("pubDate") or "").strip()
                source_el = item.find("source")
                source = (source_el.text or "").strip() if source_el is not None else "Google News RSS"
                desc = item.findtext("description") or ""
                snippet = re.sub(r"<[^>]+>", " ", desc)
                snippet = re.sub(r"\s+", " ", snippet).strip()
                key = re.sub(r"[^a-z0-9]", "", title.lower()) + "|" + source.lower()
                if title and key not in seen:
                    seen.add(key)
                    collected.append({"title": title, "link": link, "published": published,
                                      "source": source, "snippet": snippet[:700], "query": query})
        except Exception:
            continue
    def pub_key(item):
        try:
            from email.utils import parsedate_to_datetime
            return parsedate_to_datetime(item["published"]).timestamp()
        except Exception:
            return 0
    collected.sort(key=pub_key, reverse=True)
    return corroboration(collected)[:limit]

def rule_news_assessment(items):
    if not items:
        return {"Available": False, "Score": None, "Label": "UNAVAILABLE", "Confidence": 0,
                "Method": "No headlines retrieved", "Positives": [], "Negatives": [], "Risks": ["News data unavailable"]}
    positive = {"growth", "profit", "record", "strong", "surge", "rally", "upgrade", "order", "contract", "approval", "expansion", "outperform", "dividend", "acquisition", "partnership", "buyback", "clearance", "wins", "increases"}
    negative = {"loss", "miss", "decline", "drop", "fall", "weak", "fraud", "probe", "downgrade", "debt", "default", "penalty", "ban", "bearish", "resignation", "crash", "warning", "litigation", "investigation", "dispute", "recall", "insolvency", "pledge"}
    pos, neg, pos_titles, neg_titles = 0, 0, [], []
    for item in items:
        text_blob = (item.get("title", "") + " " + item.get("snippet", "")).lower()
        words = set(re.findall(r"[a-z]+", text_blob))
        p, n = len(words & positive), len(words & negative)
        pos += p; neg += n
        if p > n: pos_titles.append(item.get("title", ""))
        if n > p: neg_titles.append(item.get("title", ""))
    raw = pos - neg
    score = float(np.clip(5 + raw * .35, 0, 10))
    label = "POSITIVE" if score >= 6.2 else "NEGATIVE" if score <= 3.8 else "MIXED / NEUTRAL"
    return {"Available": True, "Score": round(score, 1), "Label": label, "Confidence": min(55, 20 + len(items) * 2),
            "Method": "Keyword screening fallback; not trained NLP", "Positives": pos_titles[:8],
            "Negatives": neg_titles[:8], "Risks": ["Headline keyword counts can misread context, negation, sarcasm and duplicate coverage."]}

def calculate_rsi(close: pd.Series, period: int = 14) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, min_periods=period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    rsi = 100 - (100 / (1 + rs))
    rsi = rsi.mask((avg_loss == 0) & (avg_gain > 0), 100)
    rsi = rsi.mask((avg_gain == 0) & (avg_loss > 0), 0)
    rsi = rsi.mask((avg_gain == 0) & (avg_loss == 0), 50)
    return rsi

def add_indicators(raw: pd.DataFrame) -> pd.DataFrame:
    df = raw.copy()
    close, high, low, volume = df["Close"], df["High"], df["Low"], df["Volume"].fillna(0)
    df["EMA20"] = close.ewm(span=20, adjust=False).mean()
    df["EMA50"] = close.ewm(span=50, adjust=False).mean()
    df["EMA200"] = close.ewm(span=200, adjust=False).mean()
    df["RSI"] = calculate_rsi(close, 14)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    df["MACD"] = ema12 - ema26
    df["MACD_Signal"] = df["MACD"].ewm(span=9, adjust=False).mean()
    df["MACD_Hist"] = df["MACD"] - df["MACD_Signal"]

    # Compare current candle volume with the PREVIOUS 20 completed candles.
    df["AvgVolume20Prev"] = volume.shift(1).rolling(20).mean()
    df["VolumeRatio"] = volume / df["AvgVolume20Prev"].replace(0, np.nan)
    df["High20Prev"] = high.shift(1).rolling(20).max()
    df["Low20Prev"] = low.shift(1).rolling(20).min()

    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()

    # Bollinger Bands (20, 2)
    mid = close.rolling(20).mean()
    std = close.rolling(20).std(ddof=0)
    df["BB_Mid"] = mid
    df["BB_Upper"] = mid + 2 * std
    df["BB_Lower"] = mid - 2 * std

    # ADX (14), Wilder-style smoothed directional movement
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = pd.Series(np.where((up_move > down_move) & (up_move > 0), up_move, 0), index=df.index)
    minus_dm = pd.Series(np.where((down_move > up_move) & (down_move > 0), down_move, 0), index=df.index)
    atr_w = tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean() / atr_w.replace(0, np.nan)
    minus_di = 100 * minus_dm.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean() / atr_w.replace(0, np.nan)
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    df["ADX"] = dx.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
    df["PlusDI"] = plus_di
    df["MinusDI"] = minus_di

    # Supertrend (10, 3). ATR is used as the volatility basis.
    st_period, multiplier = 10, 3.0
    st_atr = tr.ewm(alpha=1 / st_period, min_periods=st_period, adjust=False).mean()
    hl2 = (high + low) / 2
    upper = hl2 + multiplier * st_atr
    lower = hl2 - multiplier * st_atr
    final_upper = upper.to_numpy(copy=True)
    final_lower = lower.to_numpy(copy=True)
    upper_values, lower_values = upper.to_numpy(), lower.to_numpy()
    closes, atr_values = close.to_numpy(), st_atr.to_numpy()
    for i in range(1, len(df)):
        if np.isnan(final_upper[i-1]) or np.isnan(final_lower[i-1]):
            continue
        final_upper[i] = min(upper_values[i], final_upper[i-1]) if closes[i-1] <= final_upper[i-1] else upper_values[i]
        final_lower[i] = max(lower_values[i], final_lower[i-1]) if closes[i-1] >= final_lower[i-1] else lower_values[i]
    st_line, st_dir = np.full(len(df), np.nan), np.zeros(len(df), dtype=int)
    for i in range(1,len(df)):
        if np.isnan(atr_values[i]):
            continue
        if closes[i] > final_upper[i-1]:
            st_line[i], st_dir[i] = final_lower[i], 1
        elif closes[i] < final_lower[i-1]:
            st_line[i], st_dir[i] = final_upper[i], -1
        else:
            st_dir[i] = st_dir[i-1]
            st_line[i] = final_lower[i] if st_dir[i]>=0 else final_upper[i]
    df["Supertrend"] = st_line
    df["Supertrend_Dir"] = st_dir

    # VWAP: session-reset VWAP for intraday; daily typical-price VWAP proxy for daily bars.
    typical = (high + low + close) / 3
    if isinstance(df.index, pd.DatetimeIndex) and len(df):
        # Intraday frames have multiple candles per calendar date; daily frames do not.
        date_keys = pd.Index(df.index.date)
        is_intraday = pd.Series(date_keys).duplicated().any()
    else:
        date_keys, is_intraday = None, False
    if is_intraday:
        cum_pv = (typical * volume).groupby(date_keys).cumsum()
        cum_vol = volume.groupby(date_keys).cumsum().replace(0, np.nan)
        df["VWAP"] = cum_pv / cum_vol
    else:
        # Daily bars only permit a cumulative typical-price/volume proxy, not true session VWAP.
        df["VWAP"] = (typical * volume).cumsum() / volume.cumsum().replace(0, np.nan)

    # Rolling support/resistance and Fibonacci retracement from prior 60 bars.
    df["Support20"] = low.shift(1).rolling(20).min()
    df["Resistance20"] = high.shift(1).rolling(20).max()
    swing_high = high.shift(1).rolling(60).max()
    swing_low = low.shift(1).rolling(60).min()
    df["Fib_382"] = swing_high - (swing_high - swing_low) * 0.382
    df["Fib_500"] = swing_high - (swing_high - swing_low) * 0.500
    df["Fib_618"] = swing_high - (swing_high - swing_low) * 0.618
    return df

def analyze_stock(symbol, exchange, period, interval, mode, market_filter="UNKNOWN", raw_override=None, daily_override=None, *, history_provider=None, now_fn=_india_now, open_fn=None, health_provider=None, include_chart=True):
    ticker = symbol.strip().upper()
    if ticker.endswith(".NS") or ticker.endswith(".BO"):
        ticker = ticker.rsplit(".", 1)[0]
    ticker += ".NS" if exchange == "NSE" else ".BO"
    try:
        raw = raw_override.copy() if raw_override is not None else history_provider(ticker, period, interval)
        if raw.empty or len(raw) < 60:
            return None, "Insufficient candles (minimum 60 required). Zerodha historical bootstrap or live ticks may be incomplete."
        if raw_override is not None:
            raw = raw[~raw.index.duplicated(keep="last")].sort_index()
            idx = pd.DatetimeIndex([_to_india_timestamp(x) for x in raw.index])
            last_bar = idx.max()
            age = max(0.0, (pd.Timestamp(now_fn()) - last_bar).total_seconds()/60.0)
            market_now = now_fn()
            market_is_open = open_fn(market_now) if open_fn else True
            data_label = "ZERODHA LIVE / HISTORICAL + LIVE CANDLES" if market_is_open else "ZERODHA HISTORICAL (MARKET CLOSED)"
            # The scanner uses 15-minute bars for Intraday and daily bars for Swing.
            # Validate the relevant bar window here; the underlying WebSocket tick
            # and 1-minute candle are independently checked against the 60-second limit.
            max_bar_age_minutes = 16 if mode == "Intraday" else 25 * 60
            if market_is_open and age > max_bar_age_minutes:
                return None, f"STALE_CANDLE: latest Zerodha candle is {int(age)} minutes old."
            data_health = {"status":data_label, "last_bar":last_bar.strftime("%d-%b-%Y %H:%M IST"),
                           "age_text":f"{int(age)} minutes old", "warnings":[], "rows":len(raw)}
        else:
            data_health = health_provider(raw, interval)
        if data_health["status"].startswith("STALE"):
            return None, f"Stale market data: last candle {data_health['last_bar']} ({data_health['age_text']}). Stock skipped to avoid analysis on stale data."
        df = add_indicators(raw)
        latest = df.iloc[-1]
        needed = ["EMA20", "EMA50", "RSI", "ATR", "AvgVolume20Prev", "High20Prev", "MACD_Hist", "ADX"]
        if any(pd.isna(latest[k]) for k in needed):
            return None, "One or more indicators are not ready."
        close = float(latest["Close"])
        atr = float(latest["ATR"])
        if close <= 0 or atr <= 0:
            return None, "Invalid price or ATR."
        vol_ratio = float(latest["VolumeRatio"]) if pd.notna(latest["VolumeRatio"]) else 0.0
        rsi = float(latest["RSI"])
        ema20, ema50 = float(latest["EMA20"]), float(latest["EMA50"])
        prev_high = float(latest["High20Prev"])
        support = float(latest["Support20"]) if pd.notna(latest["Support20"]) else float(df["Low"].tail(20).min())
        resistance = float(latest["Resistance20"]) if pd.notna(latest["Resistance20"]) else prev_high
        stop = min(close - 1.5 * atr, support - 0.15 * atr)
        if stop <= 0 or stop >= close:
            stop = close - 1.5 * atr
        risk_per_share = close - stop
        target1, target2 = close + 2 * risk_per_share, close + 3 * risk_per_share
        rr1 = (target1 - close) / risk_per_share if risk_per_share else 0

        score_parts = {}
        score_parts["Trend"] = (2.0 if close > ema20 > ema50 else 1.0 if close > ema20 else 0.0, 2.0)
        score_parts["RSI"] = (1.0 if 52 <= rsi <= 72 else 0.0, 1.0)
        score_parts["Volume"] = (1.5 if vol_ratio >= 1.4 else 0.75 if vol_ratio >= 1.1 else 0.0, 1.5)
        score_parts["20-bar breakout"] = (2.0 if close > prev_high else 0.0, 2.0)
        score_parts["MACD"] = (1.0 if latest["MACD_Hist"] > 0 and latest["MACD_Hist"] > df["MACD_Hist"].iloc[-2] else 0.0, 1.0)
        score_parts["Supertrend"] = (0.75 if latest["Supertrend_Dir"] == 1 else 0.0, 0.75)
        score_parts["ADX"] = (0.75 if latest["ADX"] >= 20 and latest["PlusDI"] > latest["MinusDI"] else 0.0, 0.75)
        score_parts["VWAP"] = (0.5 if close > latest["VWAP"] else 0.0, 0.5)
        score_parts["Risk/reward"] = (1.5 if rr1 >= 2 else 0.0, 1.5)
        score = round(sum(v[0] for v in score_parts.values()), 1)
        max_score = sum(v[1] for v in score_parts.values())
        # Normalize to 10 points.
        score = round(score / max_score * 10, 1) if max_score else 0
        bullish_alignment = close > ema20 > ema50
        volume_confirmed = vol_ratio >= 1.3
        breakout = close > prev_high
        if score >= 8 and bullish_alignment and volume_confirmed and breakout and market_filter == "BULLISH" and rr1 >= 2:
            signal = "BUY SETUP"
        elif score >= 5:
            signal = "WATCH"
        else:
            signal = "AVOID"

        # Multi-timeframe: intraday setup must also agree with daily trend.
        daily_confirmation = "N/A"
        if mode == "Intraday":
            try:
                daily = daily_override.copy() if daily_override is not None else history_provider(ticker, "6mo", "1d")
                if len(daily) >= 55:
                    daily = add_indicators(daily)
                    d = daily.iloc[-1]
                    daily_confirmation = "BULLISH" if d["Close"] > d["EMA20"] > d["EMA50"] else "NOT BULLISH"
                else:
                    daily_confirmation = "UNAVAILABLE"
            except Exception:
                daily_confirmation = "UNAVAILABLE"
            if daily_confirmation != "BULLISH" and signal == "BUY SETUP":
                signal = "WATCH"

        reasons = {
            "Trend": f"{score_parts['Trend'][0]:g}/2; EMA20/50 trend check",
            "RSI": f"RSI {rsi:.1f}",
            "Volume": f"{vol_ratio:.2f}x previous 20-candle average",
            "Breakout": "Above prior 20-candle high" if breakout else "No confirmed breakout",
            "MACD": "Positive and strengthening" if score_parts["MACD"][0] else "Not bullish",
            "Supertrend": "Bullish" if latest["Supertrend_Dir"] == 1 else "Bearish/neutral",
            "ADX": f"ADX {latest['ADX']:.1f}; +DI {latest['PlusDI']:.1f}; -DI {latest['MinusDI']:.1f}",
            "VWAP": "Price above VWAP" if close > latest["VWAP"] else "Price at/below VWAP",
            "Risk/reward": "Target 1 set at 1:2" if rr1 >= 2 else "Risk/reward calculation unavailable",
        }
        return {
            "Symbol": symbol.upper(), "Ticker": ticker, "Price": round(close, 2),
            "Data Status": data_health["status"], "Last Candle": data_health["last_bar"],
            "Data Age": data_health["age_text"],
            "RSI": round(rsi, 2), "EMA20": round(ema20, 2), "EMA50": round(ema50, 2),
            "Volume": int(latest["Volume"]), "Volume Ratio": round(vol_ratio, 2),
            "MACD": round(float(latest["MACD"]), 4), "ADX": round(float(latest["ADX"]), 2),
            "VWAP": round(float(latest["VWAP"]), 2) if pd.notna(latest["VWAP"]) else np.nan,
            "Supertrend": round(float(latest["Supertrend"]), 2) if pd.notna(latest["Supertrend"]) else np.nan,
            "Score": score, "Signal": signal, "Entry": round(close, 2),
            "Stop Loss": round(stop, 2), "Target 1": round(target1, 2),
            "Target 2": round(target2, 2), "Support": round(support, 2),
            "Resistance": round(resistance, 2), "Risk Reward": round(rr1, 2),
            "Market Trend": market_filter, "Daily Confirmation": daily_confirmation,
            "Mode": mode, "Breakdown": reasons, "Chart": df if include_chart else None,
            "Market Explanation": f"Broad market: {market_filter}; Daily confirmation: {daily_confirmation}",
        }, None
    except Exception as exc:
        return None, f"Analysis failed: {exc}"

def safe_number(value):
    """Return a finite float, or None for missing/invalid/non-finite values."""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
        number = float(value)
        return number if np.isfinite(number) else None
    except (TypeError, ValueError, OverflowError):
        return None

def sector_assessment_for_stock(ticker: str, sector: str, exchange: str, *, history_provider):
    index_ticker = "^NSEI" if exchange == "NSE" else "^BSESN"
    sector_key = str(sector or "").lower()
    sector_ticker = next((v for k, v in SECTOR_INDEX_MAP.items() if k in sector_key), None)
    stock = history_provider(ticker, "6mo", "1d")
    benchmark = history_provider(index_ticker, "6mo", "1d")
    sector_hist = history_provider(sector_ticker, "6mo", "1d") if sector_ticker else pd.DataFrame()
    def returns(frame):
        if frame is None or frame.empty or len(frame) < 22:
            return None, None
        c = frame["Close"].dropna()
        r1 = (float(c.iloc[-1]) / float(c.iloc[-22]) - 1) * 100
        r3 = (float(c.iloc[-1]) / float(c.iloc[-min(64, len(c))]) - 1) * 100 if len(c) >= 64 else None
        return r1, r3
    sr1, sr3 = returns(stock); br1, br3 = returns(benchmark); xr1, xr3 = returns(sector_hist)
    if sr1 is None or br1 is None:
        return {"Available": False, "Score": None, "Sector": sector, "Method": "Insufficient historical data"}
    rel1 = sr1 - br1
    rel3 = (sr3 - br3) if sr3 is not None and br3 is not None else None
    score = 5 + np.clip(rel1 * .35, -3, 3) + (np.clip(rel3 * .15, -1.5, 1.5) if rel3 is not None else 0)
    method = "Stock relative strength vs broad index"
    if xr1 is not None:
        score = 5 + np.clip((xr1 - br1) * .35, -2.5, 2.5) + np.clip(rel1 * .2, -1.5, 1.5)
        method = f"{sector_ticker} sector-index proxy + stock relative strength"
    return {"Available": True, "Score": round(float(np.clip(score, 0, 10)), 1), "Sector": sector,
            "Stock 1M %": round(sr1, 2), "Stock 3M %": round(sr3, 2) if sr3 is not None else None,
            "Index 1M %": round(br1, 2), "Relative 1M %": round(rel1, 2),
            "Sector index 1M %": round(xr1, 2) if xr1 is not None else None,
            "Sector index 3M %": round(xr3, 2) if xr3 is not None else None, "Method": method}

def integrated_score_v3(technical, fundamental, news, sector):
    # Component weights: Technical 35, Fundamental 30, News 20, Sector 15.
    # Fundamental coverage scales its contribution; unavailable components reduce total coverage.
    components = [
        ("Technical", technical.get("Score"), 35, 100),
        ("Fundamental", fundamental.get("Score"), 30, fundamental.get("Coverage", 0)),
        ("News", news.get("Score"), 20, 100 if news.get("Available") else 0),
        ("Sector", sector.get("Score"), 15, 100 if sector.get("Available") else 0),
    ]
    effective = [(name, val, weight * max(0, min(100, float(coverage or 0))) / 100, weight, coverage)
                 for name, val, weight, coverage in components if val is not None and pd.notna(val)]
    available_weight = sum(x[2] for x in effective)
    total = sum(float(val) / 10 * eff_weight for _, val, eff_weight, _, _ in effective)
    score = round(total / available_weight * 100, 1) if available_weight else None
    coverage = round(available_weight, 1)
    if score is None:
        signal = "INSUFFICIENT DATA"
    elif coverage < 80:
        signal = "INCOMPLETE DATA – REVIEW"
    elif score >= 80 and technical.get("Score", 0) >= 7.5 and (fundamental.get("Score") or 0) >= 6 and fundamental.get("Coverage", 0) >= 60 and (news.get("Score") or 0) >= 4 and news.get("Confidence", 0) >= 45 and (sector.get("Score") or 0) >= 5 and technical.get("Signal") == "BUY SETUP":
        signal = "STRONG BUY CANDIDATE"
    elif score >= 65:
        signal = "BUY WATCHLIST"
    elif score >= 45:
        signal = "HOLD / WAIT"
    elif score >= 30:
        signal = "WEAK / AVOID"
    elif technical.get("Score", 10) < 4 and ((fundamental.get("Score") or 10) < 4 or news.get("Label") == "NEGATIVE"):
        signal = "SELL / EXIT REVIEW CANDIDATE"
    else:
        signal = "AVOID / REVIEW"
    return {"Score": score, "Coverage": coverage, "Signal": signal,
            "Components": [(name, val, f"{weight}%", round(float(val) / 10 * eff_weight, 2) if val is not None else "Missing")
                           for name, val, eff_weight, weight, _ in effective]}

def master_ai_consistency(technical, fundamental, news, sector):
    """Transparent rule-based consistency/risk score; not a generative AI prediction."""
    score, notes = 5.0, []
    ts = safe_number(technical.get("Score")) or 0.0
    fs, ns, ss = safe_number(fundamental.get("Score")), safe_number(news.get("Score")), safe_number(sector.get("Score"))
    if ts >= 7: score += 1.5; notes.append("Technical momentum supportive")
    elif ts < 4: score -= 1.5; notes.append("Weak technical structure")
    if fs is not None:
        if fs >= 6: score += 1.0; notes.append("Fundamental quality supportive")
        elif fs < 4: score -= 1.0; notes.append("Fundamental weakness")
    if ns is not None:
        if ns >= 6: score += 1.0; notes.append("News tone positive")
        elif ns < 4: score -= 1.0; notes.append("Negative/weak news tone")
    if ss is not None:
        if ss >= 6: score += .75; notes.append("Sector trend supportive")
        elif ss < 4: score -= .75; notes.append("Sector underperformance")
    if technical.get("Signal") != "BUY SETUP" and ts >= 8:
        score -= .5; notes.append("Technical score lacks confirmed BUY SETUP trigger")
    if (safe_number(fundamental.get("Coverage")) or 0) < 60:
        score -= .5; notes.append("Fundamental data coverage limited")
    if not news.get("Available"):
        score -= .5; notes.append("News evidence unavailable")
    return {"Score": round(float(np.clip(score, 0, 10)), 1), "Notes": notes or ["No major cross-factor conflict detected"]}

def master_recommendation(score, coverage, technical, fundamental, news, sector, holding=False):
    score, coverage = safe_number(score), safe_number(coverage) or 0.0
    if score is None or coverage < 70:
        return "HOLD – DATA INCOMPLETE" if holding else "AVOID – DATA INCOMPLETE"
    ts = safe_number(technical.get("Score"))
    fs = safe_number(fundamental.get("Score"))
    ns_conf = safe_number(news.get("Confidence")) or 0.0
    ss = safe_number(sector.get("Score"))
    if holding and (score < 30 or ((ts if ts is not None else 10) < 3 and (fs if fs is not None else 10) < 4)):
        return "EXIT REVIEW"
    if score >= 80 and technical.get("Signal") == "BUY SETUP" and (fs or 0) >= 6 and (safe_number(fundamental.get("Coverage")) or 0) >= 60 and ns_conf >= 45 and (ss or 0) >= 5:
        return "STRONG BUY"
    if score >= 65: return "BUY WATCH"
    if score >= 45: return "HOLD"
    return "AVOID"

def master_score_v4(technical, fundamental, news, sector, holding=False):
    # Weights: Technical 30, Fundamental 25, News 20, Sector 15, AI consistency/risk 10.
    ai = master_ai_consistency(technical, fundamental, news, sector)
    parts = [
        ("Technical", safe_number(technical.get("Score")), 30, 100),
        ("Fundamental", safe_number(fundamental.get("Score")), 25, safe_number(fundamental.get("Coverage")) or 0),
        ("News", safe_number(news.get("Score")), 20, 100 if news.get("Available") else 0),
        ("Sector", safe_number(sector.get("Score")), 15, 100 if sector.get("Available") else 0),
        ("AI consistency", safe_number(ai.get("Score")), 10, 100),
    ]
    usable = [(n, v, w * float(np.clip(c or 0, 0, 100))/100, w, c) for n,v,w,c in parts if v is not None]
    effective_weight = sum(x[2] for x in usable)
    weighted_total = sum(float(np.clip(x[1], 0, 10))/10*x[2] for x in usable)
    score = round(float(np.clip(weighted_total/effective_weight*100, 0, 100)), 1) if effective_weight > 0 else None
    coverage = round(float(np.clip(effective_weight, 0, 100)), 1)
    action = master_recommendation(score, coverage, technical, fundamental, news, sector, holding)
    return {"Score":score, "Coverage":coverage, "Action":action, "AI":ai,
            "Components": {n: round(v,1) for n,v,_,_,_ in usable}}
