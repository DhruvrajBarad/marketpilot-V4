"""Period-matched valuation and quality metrics. Missing inputs remain missing."""
import numpy as np
import pandas as pd
from mp_v41_research import number

def get(frame,names,col):
    if frame is None or frame.empty or col is None:return None
    lookup={str(x).lower().strip():x for x in frame.index}
    for key in names:
        if key.lower() in lookup:
            try:return number(frame.loc[lookup[key.lower()],col])
            except (KeyError,TypeError):pass
    return None
REV=["Total Revenue","Operating Revenue","Revenue"]
PROFIT=["Net Income","Net Income Common Stockholders"]
EBIT=["Operating Income","EBIT"]
CFO=["Operating Cash Flow","Cash Flow From Continuing Operating Activities"]
CAPEX=["Capital Expenditure","Capital Expenditures"]
ASSET=["Total Assets"]
EQUITY=["Stockholders Equity","Common Stock Equity"]
DEBT=["Total Debt","Long Term Debt And Capital Lease Obligation"]
CASH=["Cash And Cash Equivalents","Cash Cash Equivalents And Short Term Investments"]
CA=["Current Assets"];CL=["Current Liabilities"]
SHARES=["Ordinary Shares Number","Share Issued","Diluted Average Shares","Basic Average Shares"]
GROSS=["Gross Profit"]
EPS=["Diluted EPS","Basic EPS"]
INTEREST=["Interest Expense","Interest Expense Non Operating"]
def columns(f):
    if f is None or f.empty:return []
    good=[]
    for c in f.columns:
        try:
            stamp=pd.Timestamp(c)
            if pd.notna(stamp):good.append((stamp,c))
        except (TypeError,ValueError):pass
    return [c for _,c in sorted(good,key=lambda x:x[0],reverse=True)]
def match_date(f,day,tol=7):
    for c in columns(f):
        if abs((pd.Timestamp(c).date()-pd.Timestamp(day).date()).days)<=tol:return c
    return None
def growth(current,prior):
    # Negative/loss bases give misleading percentages; show improvement separately.
    return current/prior-1 if current is not None and prior is not None and prior>0 else None
def ttm(frame,names,end):
    cols=[c for c in columns(frame) if pd.Timestamp(c).date()<=pd.Timestamp(end).date()]
    if len(cols)<4 or abs((pd.Timestamp(cols[0])-pd.Timestamp(end)).days)>7:return None
    dates=[pd.Timestamp(c) for c in cols[:4]]
    if any(not 65<=(dates[i]-dates[i+1]).days<=120 for i in range(3)):return None
    vals=[get(frame,names,c) for c in cols[:4]]
    return sum(vals) if all(v is not None for v in vals) else None
def ratio(a,b):
    return a/b if a is not None and b is not None and b>0 else None
def piotroski(inc,bal,cf):
    cs=columns(inc)
    if len(cs)<2:return None,0
    c,p=cs[:2]
    if not 340<=(pd.Timestamp(c)-pd.Timestamp(p)).days<=390:return None,0
    bc,bp=match_date(bal,c),match_date(bal,p)
    fc,fp=match_date(cf,c),match_date(cf,p)
    assets,prior_assets=get(bal,ASSET,bc),get(bal,ASSET,bp)
    roa=ratio(get(inc,PROFIT,c),assets);prior_roa=ratio(get(inc,PROFIT,p),prior_assets)
    cf_ratio=ratio(get(cf,CFO,fc),assets)
    lev=ratio(get(bal,["Long Term Debt"],bc),assets);oldlev=ratio(get(bal,["Long Term Debt"],bp),prior_assets)
    liq=ratio(get(bal,CA,bc),get(bal,CL,bc));oldliq=ratio(get(bal,CA,bp),get(bal,CL,bp))
    margin=ratio(get(inc,GROSS,c),get(inc,REV,c));oldmargin=ratio(get(inc,GROSS,p),get(inc,REV,p))
    turn=ratio(get(inc,REV,c),assets);oldturn=ratio(get(inc,REV,p),prior_assets)
    sh=get(bal,SHARES,bc);oldsh=get(bal,SHARES,bp)
    if sh is None:sh=get(inc,SHARES,c)
    if oldsh is None:oldsh=get(inc,SHARES,p)
    compare=lambda a,b,op:op(a,b) if a is not None and b is not None else None
    checks=[None if roa is None else roa>0,None if cf_ratio is None else cf_ratio>0,
            compare(roa,prior_roa,lambda a,b:a>b),compare(cf_ratio,roa,lambda a,b:a>b),
            compare(lev,oldlev,lambda a,b:a<b),compare(liq,oldliq,lambda a,b:a>b),
            compare(sh,oldsh,lambda a,b:a<=b),compare(margin,oldmargin,lambda a,b:a>b),
            compare(turn,oldturn,lambda a,b:a>b)]
    n=sum(v is not None for v in checks)
    return (sum(checks) if n==9 else None),n
def snapshot(q_inc,a_inc,q_bal,a_bal,q_cf,a_cf):
    quarterly=bool(columns(q_inc))
    inc=q_inc if quarterly else a_inc
    cs=columns(inc)
    if not cs:return {}
    end=cs[0];prior=match_date(inc,pd.Timestamp(end)-pd.DateOffset(years=1),15)
    revenue=get(inc,REV,end);profit=get(inc,PROFIT,end)
    qoq=cs[1] if quarterly and len(cs)>1 and 65<=(pd.Timestamp(end)-pd.Timestamp(cs[1])).days<=120 else None
    bal=q_bal if quarterly else a_bal;bc=match_date(bal,end)
    # If no same-date balance sheet, ratios that require it remain unavailable.
    e,d,c=get(bal,EQUITY,bc),get(bal,DEBT,bc),get(bal,CASH,bc)
    flow=lambda names:ttm(inc,names,end) if quarterly else get(inc,names,end)
    ebit,interest,eps,net,rev=map(flow,(EBIT,INTEREST,EPS,PROFIT,REV))
    cashflow=q_cf if quarterly else a_cf
    cfo=ttm(cashflow,CFO,end) if quarterly else get(cashflow,CFO,match_date(cashflow,end))
    capex=ttm(cashflow,CAPEX,end) if quarterly else get(cashflow,CAPEX,match_date(cashflow,end))
    fcf=cfo-abs(capex) if None not in (cfo,capex) else None
    fcf_basis=("TTM ending " if quarterly else "Annual ending ")+str(pd.Timestamp(end).date()) if fcf is not None else None
    # Annual FCF is a separate historical metric; do not pretend it matches
    # quarterly/TTM observations. Use a matched fiscal period, no future dates.
    if fcf is None:
        annual=[a for a in columns(a_inc) if pd.Timestamp(a)<=pd.Timestamp(end)]
        if annual and (pd.Timestamp(end)-pd.Timestamp(annual[0])).days<=550:
            col=match_date(a_cf,annual[0]);acfo=get(a_cf,CFO,col);acap=get(a_cf,CAPEX,col)
            if acfo is not None and acap is not None:
                fcf=acfo-abs(acap);fcf_basis="Annual ending "+str(pd.Timestamp(annual[0]).date())

    roce=ratio(ebit,d+e-c) if None not in (d,e,c) else None
    fscore,criteria=piotroski(a_inc,a_bal,a_cf)
    # Four contiguous annual EPS observations, positive denominators only.
    # No inferred volatility from missing years, negative bases or quarterly EPS.
    annual=columns(a_inc)[:5];eps_variability=None
    if len(annual)>=4 and all(340<=(pd.Timestamp(a)-pd.Timestamp(b)).days<=390 for a,b in zip(annual,annual[1:])):
        vals=[get(a_inc,EPS,c) for c in annual]
        if all(v is not None and v>0 for v in vals):
            growths=[a/b-1 for a,b in zip(vals,vals[1:])]
            eps_variability=round(float(np.std(growths,ddof=1)*100),2)
    return {"Annual EPS Growth Variability %":eps_variability,"Revenue":revenue,"Net Income":profit,"Operating Income":ebit,"EPS":eps,"Total Debt":d,"Equity":e,
            "Cash":c,"Free Cash Flow":fcf,"Free Cash Flow Basis":fcf_basis,"Operating Cash Flow":cfo,"TTM revenue":rev,"TTM net income":net,
            "Statement Revenue Growth":growth(revenue,get(inc,REV,prior)),"Statement Profit Growth":growth(profit,get(inc,PROFIT,prior)),
            "QoQ Revenue Growth":growth(revenue,get(inc,REV,qoq)),"QoQ Profit Growth":growth(profit,get(inc,PROFIT,qoq)),
            "Statement Period":pd.Timestamp(end).date().isoformat(),"Statement Basis":"Quarterly YoY + TTM (4 matched quarters)" if quarterly else "Annual YoY",
            "ROCE Estimate":roce,"ROE Estimate":ratio(net,e),"Interest Coverage Estimate":ratio(ebit,abs(interest)) if interest is not None else None,
            "Current Ratio Statement":ratio(get(bal,CA,bc),get(bal,CL,bc)),"Piotroski F-Score":fscore,"Piotroski Criteria":criteria}
def assess(info,stmt,official=None,details=None):
    official=official or {}
    sector=str(official.get("sector") or info.get("sector") or "").lower()
    industry=str(official.get("industry") or info.get("industry") or "").lower()
    model=financial_model(sector,industry,str(official.get("company_name") or info.get("shortName") or ""))
    choose=lambda *vs:next((v for v in (number(x) for x in vs) if v is not None),None)
    m={"ROE":choose(official.get("roe"),stmt.get("ROE Estimate"),info.get("returnOnEquity")),
       "ROCE":choose(official.get("roce"),stmt.get("ROCE Estimate")),
       "Profit Margin":choose(official.get("profit_margin"),statement_margin(stmt)[0],info.get("profitMargins")),
       "Revenue YoY":choose(official.get("revenue_growth_yoy"),stmt.get("Statement Revenue Growth")),
       "Profit YoY":choose(official.get("profit_growth_yoy"),stmt.get("Statement Profit Growth")),
       "Revenue QoQ":choose(official.get("revenue_growth_qoq"),stmt.get("QoQ Revenue Growth")),"Profit QoQ":choose(official.get("profit_growth_qoq"),stmt.get("QoQ Profit Growth")),
       "Debt Equity":choose(official.get("debt_equity"),ratio(stmt.get("Total Debt"),stmt.get("Equity")),number(info.get("debtToEquity"))/100 if number(info.get("debtToEquity")) is not None else None),
       "Current Ratio":choose(official.get("current_ratio"),stmt.get("Current Ratio Statement"),info.get("currentRatio")),
       "Interest Coverage":choose(official.get("interest_coverage"),stmt.get("Interest Coverage Estimate")),
       "Free Cash Flow":choose(official.get("free_cash_flow"),stmt.get("Free Cash Flow")),
       "Piotroski F-Score":choose(official.get("piotroski_score"),stmt.get("Piotroski F-Score")),
       "EPS TTM":choose(official.get("eps_ttm"),stmt.get("EPS")),
       "Book Value Per Share":choose(official.get("book_value_per_share"),info.get("bookValue")),
       "Promoter Holding %":number(official.get("promoter_pct")),"Pledged %":number(official.get("pledged_pct")),
       "Institutional Holding %":choose(number(official.get("institutional_pct")) if number(official.get("institutional_pct")) is not None and 0<=number(official.get("institutional_pct"))<=100 else None,100*number(info.get("heldPercentInstitutions")) if number(info.get("heldPercentInstitutions")) is not None and 0<=number(info.get("heldPercentInstitutions"))<=1 else None),
       "GNPA %":number(official.get("gnpa_pct")),"NNPA %":number(official.get("nnpa_pct")),
       "NIM %":number(official.get("nim_pct")),"Capital Adequacy %":number(official.get("capital_adequacy_pct"))}
    score,coverage=evaluate_metrics(m,model,details)
    if details is not None:
        details["Profit Margin Basis"]="Official reported" if number(official.get("profit_margin")) is not None else statement_margin(stmt)[1] if statement_margin(stmt)[0] is not None else "Provider ratio (period unverified)" if number(info.get("profitMargins")) is not None else None
        details["Free Cash Flow Basis"]="Official reported" if number(official.get("free_cash_flow")) is not None else stmt.get("Free Cash Flow Basis")
    return m,score,coverage,model

def evaluate_metrics(m,model,details=None):
    bank=model=="BANK";financial=model=="FINANCIAL"
    specs=[]
    def add(name,weight,fn,valid=lambda n:True):specs.append((name,weight,fn,valid))
    add("ROE",2,lambda x:x>=.12);add("Profit YoY",1,lambda x:x>0);add("Revenue YoY",1,lambda x:x>0)
    if bank:
        add("GNPA %",2,lambda x:x<=3,lambda n:0<=n<=100);add("NNPA %",1,lambda x:x<=1,lambda n:0<=n<=100)
        add("NIM %",1,lambda x:x>=2.5,lambda n:n>=0);add("Capital Adequacy %",2,lambda x:x>=14,lambda n:n>=0)
    elif financial:
        add("Profit Margin",1.5,lambda x:x>0);add("Capital Adequacy %",1,lambda x:x>=14,lambda n:n>=0)
    elif model=="NON-FINANCIAL":
        add("ROCE",1.5,lambda x:x>=.12);add("Profit Margin",1,lambda x:x>0)
        add("Debt Equity",1,lambda x:x<=1,lambda n:n>=0)
        add("Current Ratio",.5,lambda x:x>=1,lambda n:n>=0);add("Interest Coverage",.5,lambda x:x>=2)
        add("Free Cash Flow",1,lambda x:x>0);add("Piotroski F-Score",1.5,lambda x:x>=6,lambda n:0<=n<=9)
    add("Pledged %",.5,lambda x:x<=5,lambda n:0<=n<=100)
    m={name:number(m.get(name)) for name,_,_,_ in specs}
    used=[(w,fn(m[name])) for name,w,fn,valid in specs if m[name] is not None and valid(m[name])]
    if details is not None:
        details.update({"Missing Parameters":[name for name,_,_,valid in specs if m[name] is None],
                        "Invalid Parameters":[name for name,_,_,valid in specs if m[name] is not None and not valid(m[name])],
                        "Applicable Parameters":[name for name,_,_,_ in specs]})
    denom=sum(w for w,_ in used)
    return round(10*sum(w*int(x) for w,x in used)/denom,1) if denom else None,round(100*denom/(11.5 if model=="UNKNOWN" else sum(w for _,w,_,_ in specs)),1)

def missing_from_metrics(metrics,model):
    common=["ROE","Profit YoY","Revenue YoY","Pledged %"]
    specific={"BANK":["GNPA %","NNPA %","NIM %","Capital Adequacy %"],
              "FINANCIAL":["Profit Margin","Capital Adequacy %"],
              "NON-FINANCIAL":["ROCE","Profit Margin","Debt Equity","Current Ratio","Interest Coverage","Free Cash Flow","Piotroski F-Score"]}
    missing=[];invalid=[]
    for k in common+specific.get(model,[]):
        v=number(metrics.get(k))
        if v is None:missing.append(k)
        elif (k in {"GNPA %","NNPA %","Pledged %"} and not 0<=v<=100) or (k=="Piotroski F-Score" and not 0<=v<=9) or (k in {"Capital Adequacy %","NIM %","Current Ratio","Debt Equity"} and v<0):invalid.append(k)
    return missing,invalid

def statement_margin(stmt):
    """Derive only from numerator and denominator from the same archived period."""
    for a,b,basis in (("TTM net income","TTM revenue","Matched TTM"),
                      ("Net Income","Revenue","Matched reported period")):
        r=ratio(number(stmt.get(a)),number(stmt.get(b)))
        if r is not None:
            return r,basis+" "+str(stmt.get("Statement Period") or "(period unavailable)")
    return None,None

def financial_model(sector,industry="",name=""):
    import re
    sector=str(sector or "").lower().strip();industry=str(industry or "").lower().strip();name=str(name or "").lower()
    if "bank" in industry or "bank" in sector or ("financial" in sector and re.search(r"\bbank\b",name)):return "BANK"
    if any(x in sector+" "+industry for x in ("financial","insurance","nbfc","capital market","asset management")):return "FINANCIAL"
    if not sector and not industry:return "UNKNOWN"
    return "NON-FINANCIAL"

def upgrade_cached_fundamental(value,metadata=None):
    """Recover only mathematically derivable fields from the original cached facts.
    Preserve provider, retrieval time, official facts and period. No new network
    calls, no reconstruction of missing filings or old signal outcomes.
    """
    metrics=value.get("Metrics")
    model=value.get("Financial Model")
    if not isinstance(metrics,dict) or model not in {"BANK","FINANCIAL","NON-FINANCIAL","UNKNOWN"}:return value
    profile=dict(value.get("Profile") or {});metadata=metadata or {}
    if not profile.get("sector") and metadata.get("sector"):profile.update({k:v for k,v in metadata.items() if v})
    model=financial_model(profile.get("sector"),profile.get("industry"),profile.get("shortName"))
    metrics=dict(metrics);details={}
    stmt=value.get("Statements") or {}
    recovered=dict(value.get("Recovered Financial Metrics") or {})
    def recover(name, candidate, basis):
        n=number(candidate)
        if number(metrics.get(name)) is None and n is not None:
            metrics[name]=n;recovered[name]=basis
            return True
        return False
    # Only explicit, original statement-period facts. No extrapolation from
    # provider retrieval time, a loss base, or an unrelated reporting period.
    try:period=pd.Timestamp(stmt.get("Statement Period"))
    except (TypeError,ValueError):period=pd.NaT
    if pd.notna(period) and stmt.get("Statement Period"):
        label="Archived statement ending "+str(period.date())
        pm,basis=statement_margin(stmt)
        if recover("Profit Margin",pm,basis):
            details["Profit Margin Basis"]=basis
        for name,source in (("ROE","ROE Estimate"),("ROCE","ROCE Estimate"),
                            ("Revenue YoY","Statement Revenue Growth"),("Profit YoY","Statement Profit Growth"),
                            ("Revenue QoQ","QoQ Revenue Growth"),("Profit QoQ","QoQ Profit Growth"),
                            ("Interest Coverage","Interest Coverage Estimate"),("Current Ratio","Current Ratio Statement"),
                            ("EPS TTM","EPS")):
            recover(name,stmt.get(source),label+" / "+source)
        debt=number(stmt.get("Total Debt"));equity=number(stmt.get("Equity"))
        if debt is not None and debt>=0:
            recover("Debt Equity",ratio(debt,equity),label+" / matched debt ÷ equity")
        if recover("Free Cash Flow",stmt.get("Free Cash Flow"),stmt.get("Free Cash Flow Basis") or label+" / original archived FCF"):
            details["Free Cash Flow Basis"]=stmt.get("Free Cash Flow Basis") or label+" / original archived FCF"
        if number(stmt.get("Piotroski Criteria"))==9:
            fscore=number(stmt.get("Piotroski F-Score"))
            if fscore is not None and 0<=fscore<=9 and float(fscore).is_integer():
                recover("Piotroski F-Score",fscore,label+" / all nine original criteria")
    score,coverage=evaluate_metrics(metrics,model,details)
    return {**value,**details,"Recovered Financial Metrics":recovered,"Available":score is not None,"Score":score,"Coverage":coverage,"Metrics":metrics,"Profile":profile,"Financial Model":model,"Scoring Rules":"V4.9.1"}
