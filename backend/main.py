from __future__ import annotations

import json
import math
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np
import pandas as pd
import yfinance as yf
import research
import directory
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, field_validator

import os
import accounts
import cashbook
import holding_intelligence as hi
DB_PATH = Path(os.environ.get("FOLIOIQ_DB", str(Path(__file__).with_name("investor_intelligence.db"))))

app = FastAPI(title="FolioIQ API", version="1.8.4", description="Profile-aware investment decision support for Indian equity investors.")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

@contextmanager
def db():
    conn = sqlite3.connect(accounts.active_db.get() or DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with db() as conn:
        conn.execute("""CREATE TABLE IF NOT EXISTS profile (
            id INTEGER PRIMARY KEY CHECK (id=1), age INTEGER, occupation TEXT, employment_status TEXT,
            income_stability TEXT, monthly_income REAL, monthly_expenses REAL, monthly_savings REAL,
            total_savings REAL, emergency_fund REAL, liabilities REAL, investable_capital REAL,
            liquidity_need TEXT, risk_tolerance TEXT, investment_experience TEXT, primary_goal TEXT,
            default_horizon TEXT, updated_at TEXT, external_support_monthly REAL DEFAULT 0,
            support_source TEXT DEFAULT 'No external support', stipend_monthly REAL DEFAULT 0,
            variable_pay_monthly REAL DEFAULT 0, average_monthly_income REAL DEFAULT 0,
            lowest_monthly_income REAL DEFAULT 0, business_owner_draw REAL DEFAULT 0,
            pension_monthly REAL DEFAULT 0)""")
        # Backward-compatible schema migration for databases created by earlier app versions.
        existing = {row[1] for row in conn.execute("PRAGMA table_info(profile)").fetchall()}
        additions = {
            "external_support_monthly": "REAL DEFAULT 0", "support_source": "TEXT DEFAULT 'No external support'",
            "stipend_monthly": "REAL DEFAULT 0", "variable_pay_monthly": "REAL DEFAULT 0",
            "average_monthly_income": "REAL DEFAULT 0", "lowest_monthly_income": "REAL DEFAULT 0",
            "business_owner_draw": "REAL DEFAULT 0", "pension_monthly": "REAL DEFAULT 0",
            "dedicated_cash": "REAL", "upcoming_cash_amount": "REAL", "affordable_loss": "REAL",
            "capital_source": "TEXT DEFAULT 'Not specified'", "support_reliability": "TEXT DEFAULT 'Not specified'",
            "investment_style": "TEXT DEFAULT 'Long-term investing'", "investment_frequency": "TEXT DEFAULT 'One-time'"
        }
        for column, definition in additions.items():
            if column not in existing:
                conn.execute(f"ALTER TABLE profile ADD COLUMN {column} {definition}")
        conn.execute("""CREATE TABLE IF NOT EXISTS holdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT, symbol TEXT NOT NULL, exchange TEXT NOT NULL DEFAULT 'NSE',
            quantity REAL NOT NULL, average_price REAL NOT NULL, objective TEXT NOT NULL,
            horizon_months INTEGER NOT NULL, expected_return REAL, thesis TEXT, created_at TEXT)""")

        holding_columns={r[1] for r in conn.execute('PRAGMA table_info(holdings)')}
        if 'purchase_date' not in holding_columns: conn.execute('ALTER TABLE holdings ADD COLUMN purchase_date TEXT')
        conn.execute("CREATE TABLE IF NOT EXISTS watchlist (symbol TEXT, exchange TEXT, PRIMARY KEY(symbol,exchange))")
        conn.execute("CREATE TABLE IF NOT EXISTS assessment_history (id INTEGER PRIMARY KEY AUTOINCREMENT, generated_at TEXT, holding_id INTEGER, symbol TEXT, recommendation TEXT, summary TEXT)")
        conn.execute('CREATE TABLE IF NOT EXISTS investment_goal (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')

init_db()

class ProfileIn(BaseModel):
    age: int = Field(ge=18, le=100)
    occupation: str
    employment_status: str = ""
    income_stability: str
    monthly_income: float = Field(ge=0)
    monthly_expenses: float = Field(ge=0)
    monthly_savings: float = Field(ge=0)
    total_savings: float = Field(ge=0)
    emergency_fund: float = Field(ge=0)
    liabilities: float = Field(ge=0)
    investable_capital: float = Field(ge=0)
    liquidity_need: str
    risk_tolerance: str
    investment_experience: str
    primary_goal: str
    default_horizon: str
    external_support_monthly: float = Field(default=0, ge=0)
    support_source: str = "No external support"
    stipend_monthly: float = Field(default=0, ge=0)
    variable_pay_monthly: float = Field(default=0, ge=0)
    average_monthly_income: float = Field(default=0, ge=0)
    lowest_monthly_income: float = Field(default=0, ge=0)
    business_owner_draw: float = Field(default=0, ge=0)
    pension_monthly: float = Field(default=0, ge=0)
    dedicated_cash: Optional[float] = Field(default=None, ge=0, le=1e10, allow_inf_nan=False)
    upcoming_cash_amount: Optional[float] = Field(default=None, ge=0, le=1e10, allow_inf_nan=False)
    affordable_loss: Optional[float] = Field(default=None, ge=0, le=1e10, allow_inf_nan=False)
    capital_source: str = "Not specified"
    support_reliability: str = "Not specified"
    investment_style: str = "Long-term investing"
    investment_frequency: str = "One-time"

class HoldingIn(BaseModel):
    symbol: str = Field(min_length=1, max_length=20)
    exchange: str = "NSE"
    quantity: float = Field(gt=0)
    average_price: float = Field(gt=0)
    objective: str
    horizon_months: int = Field(ge=1, le=600)
    expected_return: Optional[float] = None
    thesis: str = ""
    purchase_date: Optional[str] = None

    @field_validator('purchase_date')
    @classmethod
    def validate_purchase_date(cls,value):
        if not value: return None
        try: parsed=date.fromisoformat(value)
        except ValueError: raise ValueError('Enter a valid purchase date.')
        if parsed>date.today() or parsed.year<1900: raise ValueError('Purchase date must be in the past or today.')
        return parsed.isoformat()

class ScenarioIn(BaseModel):
    holding_id: int
    price_change_pct: float = Field(ge=-100, le=300)
    additional_investment: float = Field(default=0, ge=0)
    cash_needed: float = Field(default=0, ge=0)


def get_profile():
    with db() as conn:
        row = conn.execute("SELECT * FROM profile WHERE id=1").fetchone()
        return {**dict(row), **cashbook.state(conn,dict(row))} if row else None


def ensure_holding_date(conn):
    # Serialize additive migration for existing account workspaces.
    if 'purchase_date' not in {r[1] for r in conn.execute('PRAGMA table_info(holdings)')}:
        conn.execute('BEGIN IMMEDIATE')
        if 'purchase_date' not in {r[1] for r in conn.execute('PRAGMA table_info(holdings)')}: conn.execute('ALTER TABLE holdings ADD COLUMN purchase_date TEXT')


def get_holdings():
    with db() as conn:
        ensure_holding_date(conn)
        return [dict(r) for r in conn.execute("SELECT * FROM holdings ORDER BY id DESC").fetchall()]


def ticker_for(symbol: str, exchange: str):
    s = symbol.strip().upper()
    if "." in s:
        return s
    return s + (".NS" if exchange.upper() == "NSE" else ".BO")


def market_snapshot(symbol: str, exchange: str = "NSE"):
    ticker = research.ticker(symbol, exchange)
    try:
        hist = research.history(ticker)
        if hist is None or hist.empty or len(hist["Close"].dropna()) < 50:
            raise ValueError("Insufficient recent price history returned by the market-data provider.")
        close = hist["Close"].dropna()
        volume = hist["Volume"].fillna(0)
        last = float(close.iloc[-1])
        prev = float(close.iloc[-2])
        ema20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
        ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1])
        delta = close.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = -delta.clip(upper=0).rolling(14).mean()
        rs = gain / loss.replace(0, np.nan)
        rsi_series = 100 - (100 / (1 + rs))
        rsi = (100.0 if gain.iloc[-1] > 0 and loss.iloc[-1] == 0 else float(rsi_series.iloc[-1]) if not pd.isna(rsi_series.iloc[-1]) else 50.0)
        macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
        signal = macd.ewm(span=9, adjust=False).mean()
        rolling_peak = close.tail(126).cummax()
        drawdown = float(((close.tail(126) / rolling_peak) - 1).min() * 100)
        avg_volume = float(volume.tail(20).mean())
        # A one-year price series may contain fewer than 252 sessions. Require roughly a year of coverage.
        adjusted = hist.get("Adj Close", close).dropna()
        year_return = None
        if len(adjusted) >= 2 and (adjusted.index[-1] - adjusted.index[0]).days >= 330 and adjusted.iloc[0] > 0:
            year_return = round(float((adjusted.iloc[-1] / adjusted.iloc[0] - 1) * 100), 2)
        return {
            "return_1y_pct": year_return,
            "return_basis": "Adjusted price change" if "Adj Close" in hist else "Price change",
            "symbol": symbol.upper(), "ticker": ticker, "price": round(last, 2),
            "daily_change_pct": round((last / prev - 1) * 100, 2),
            "ema20": round(ema20, 2), "ema50": round(ema50, 2), "rsi14": round(rsi, 1),
            "macd_bullish": bool(macd.iloc[-1] > signal.iloc[-1]),
            "drawdown_6m_pct": round(drawdown, 2), "avg_volume_20d": round(avg_volume, 0),
            "data_as_of": hist.index[-1].strftime("%Y-%m-%d"), "source": "Yahoo Finance via yfinance",
            "sma50": round(float(close.tail(50).mean()),2), "volatility_pct": round(float(close.pct_change().dropna().tail(63).std()*np.sqrt(252)*100),2), "macd": round(float(macd.iloc[-1]),3), "macd_signal": round(float(signal.iloc[-1]),3)
        }
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Market data unavailable for {ticker}: {str(exc)[:180]}. Check the symbol/exchange or try again later.")


def score_capacity(p):
    # Transparent screening heuristic, not a regulated suitability assessment.
    # Count dependable resources separately from the investor's own earned income.
    personal_income = p.get("monthly_income", 0)
    if p.get("occupation") == "Freelancer" and p.get("average_monthly_income", 0) > 0:
        personal_income = p["average_monthly_income"]
    if p.get("occupation") == "Business owner" and p.get("business_owner_draw", 0) > 0:
        personal_income = max(personal_income, p["business_owner_draw"])
    occupation = p.get("occupation")
    support = p.get("external_support_monthly", 0) if p.get("support_source") != "No external support" else 0
    monthly_resources = (personal_income + support +
                         (p.get("stipend_monthly", 0) if occupation == "Student" else 0) +
                         (p.get("variable_pay_monthly", 0) if occupation == "Salaried professional" else 0) +
                         (p.get("pension_monthly", 0) if occupation == "Retired" else 0))
    monthly_surplus = monthly_resources - p["monthly_expenses"]
    emergency_months = p["emergency_fund"] / max(p["monthly_expenses"], 1)
    savings_ratio = p["total_savings"] / max(monthly_resources * 12, 1)
    score = 50
    stability = p["income_stability"]
    if p.get("occupation") == "Freelancer" and p.get("average_monthly_income", 0) > 0 and p.get("lowest_monthly_income", 0) > 0:
        stability = "Variable" if p["lowest_monthly_income"] >= p["average_monthly_income"] * 0.6 else "Irregular"
    score += 15 if stability == "Fixed" else (5 if stability == "Variable" else -10)
    score += 15 if emergency_months >= 6 else (5 if emergency_months >= 3 else -15)
    score += 10 if monthly_surplus > 0 else -15
    score += 10 if p["liabilities"] <= monthly_resources * 6 else -10
    score += 5 if savings_ratio >= .25 else 0
    return max(0, min(100, int(score))), round(emergency_months, 1), round(monthly_surplus, 2)


def _legacy_analyze_holding(h, p, m=None, portfolio_total=None, f=None):
    m = m or market_snapshot(h['symbol'],h['exchange'])
    f = f if f is not None else research.fundamentals(m['ticker'])
    invested=h['quantity']*h['average_price']; current=h['quantity']*m['price']; pnl=current-invested; pnl_pct=pnl/invested*100
    capacity, reserves, surplus=score_capacity(p)
    tolerance={'Low':25,'Moderate':55,'High':80}.get(p['risk_tolerance'],50)
    effective=min(capacity,tolerance); horizon=h['horizon_months']; reasons=[]; cautions=[]; personal=[]; thesis=[]
    score=50
    if m['price']>m['ema20']>m['ema50']: score+=18; reasons.append('Price is above the 20- and 50-day EMAs.')
    elif m['price']<m['ema20']<m['ema50']: score-=18; cautions.append('Price is below both moving averages; trend is weak.')
    else: cautions.append('Moving-average trend is mixed.')
    if m['macd_bullish']: score+=8; reasons.append('MACD is above its signal line.')
    else: score-=6; cautions.append('MACD is below its signal line.')
    if m['rsi14']>=70: score-=8; cautions.append('RSI is elevated; pullbacks remain possible.')
    if m['rsi14']<=30: cautions.append('RSI is low, but does not establish recovery.')
    for key,label in [('earningsGrowth','earnings growth'),('revenueGrowth','revenue growth')]:
        v=f.get(key)
        if v is not None:
            if v<0: score-=6; cautions.append(f'Reported {label} is negative ({v:.1%}).')
            elif v>0: score+=4; reasons.append(f'Reported {label} is positive ({v:.1%}).')
    if not f.get('available'): cautions.append('Fundamental data is unavailable; long-term conclusions are limited.')
    weight=current/portfolio_total*100 if portfolio_total and portfolio_total>0 else None
    personal.append(f"Your {p['occupation'].lower()} profile has an estimated monthly surplus of ₹{surplus:,.0f} and {reserves:.1f} months of emergency reserves.")
    personal.append(f'Financial capacity {capacity}/100 and stated tolerance {tolerance}/100 give an effective screening score of {effective}/100.')
    liquidity={'Within 3 months':3,'Within 6 months':6,'Within 1 year':12}.get(p['liquidity_need'])
    liquidity_conflict=liquidity is not None and liquidity<=horizon and (p.get('upcoming_cash_amount') is None or p.get('upcoming_cash_amount',0)>0)
    if liquidity_conflict: personal.append(f'Your cash requirement within {liquidity} months conflicts with or overlaps the {horizon}-month holding horizon.')
    if reserves<3: personal.append('Emergency reserves are below three months of stated expenses.')
    if surplus<=0: personal.append('Recurring financial resources do not exceed stated monthly expenses.')
    capital=p.get('investable_capital',0)
    if capital and current/capital>.5: personal.append('This holding exceeds half of your stated investable capital.')
    if weight is not None and weight>35: personal.append(f'This position is {weight:.1f}% of the tracked equity portfolio; concentration increases exposure.')
    volatility=m.get('volatility_pct'); risky=(m['drawdown_6m_pct']<-20 or (volatility is not None and volatility>35))
    if risky and effective<50: personal.append('Historical price risk is elevated relative to your effective risk score.')
    preservation=p['primary_goal']=='Capital preservation' or h['objective']=='Capital preservation'
    short=horizon<=6 or p['default_horizon']=='Short term' or 'Short-term' in h['objective']
    if preservation and risky: personal.append('Historical equity risk conflicts with the stated capital preservation objective.')
    if short and score<60: personal.append('Mixed or weak market evidence conflicts with a short investment horizon.')
    if h.get('expected_return') is not None: thesis.append(f"Recorded return target: {h['expected_return']:.1f}%; current unrealised return: {pnl_pct:.1f}%. A target is not a forecast.")
    if h.get('thesis'): thesis.append('Original rationale: '+h['thesis']+'. Review the stated assumptions against the reported earnings, revenue and trend evidence; free-text claims are not automatically verified.')
    else: thesis.append('No original thesis recorded; add one before assessing whether its assumptions still hold.')
    if score<42: thesis.append('Weak market/fundamental signals warrant reviewing the original thesis, not waiting for the purchase price.')
    if short and pnl_pct<0: thesis.append('A longer holding period does not guarantee recovery.')
    score=max(0,min(100,score)); market_only='Positive market indicators' if score>=62 else 'Weak market indicators' if score<42 else 'Mixed market indicators'
    loss_limit=p.get('affordable_loss'); stress_loss=current*.2
    limit_breach=loss_limit is not None and stress_loss>loss_limit
    if loss_limit is not None: personal.insert(0,f'A hypothetical 20% fall would lose ₹{stress_loss:,.0f}, '+('above' if limit_breach else 'within')+f' your stated ₹{loss_limit:,.0f} loss limit.')
    need=p.get('upcoming_cash_amount'); unused=p.get('dedicated_cash')
    cash_conflict=liquidity_conflict and (need is None or (need>0 and (unused is None or need>unused)))
    concentrated=(weight is not None and weight>35) or (capital>0 and current/capital>.5)
    try: stale=not 0<=(date.today()-date.fromisoformat(m['data_as_of'])).days<=7
    except (KeyError,ValueError,TypeError): stale=True
    if stale: recommendation='Price data is outdated'; summary='Refresh the price before using these figures.'
    elif cash_conflict: recommendation='Upcoming cash needs'; summary='Your cash needs may overlap with this investment. Compare the cash and loss scenarios.'
    elif limit_breach: recommendation='Loss limit exceeded'; summary='The example price fall exceeds the loss you said you could afford.'
    elif concentrated: recommendation='Concentrated position'; summary='A large share of your money is exposed to this one company.'
    elif (risky and effective<50) or (preservation and risky): recommendation='Higher price risk'; summary='Past price movements are large compared with your stated risk profile.'
    elif score<42 or (short and score<62): recommendation='Original goal needs review'; summary='Market indicators are weak or mixed. Check the reason you originally invested.'
    elif not f.get('available'): recommendation='Limited company data'; summary='Company financial data is incomplete.'
    else: recommendation='No selected risk flags'; summary='No additional flag from these checks. The stock can still lose value.'
    return {'holding_id':h['id'],'symbol':h['symbol'],'exchange':h['exchange'],'price':m['price'],'invested_value':round(invested,2),'current_value':round(current,2),'pnl':round(pnl,2),'pnl_pct':round(pnl_pct,2),'position_weight_pct':round(weight,2) if weight is not None else None,'market':m,'sector':f.get('sector') or 'Unknown','market_score':score,'market_only':market_only,'recommendation':recommendation,'summary':summary,'supporting_factors':reasons,'cautions':cautions,'personal_factors':personal,'thesis_review':thesis,'investor_context':{'risk_capacity_score':capacity,'risk_tolerance':p['risk_tolerance'],'effective_risk_score':effective,'emergency_fund_months':reserves,'monthly_surplus':surplus},'disclaimer':'Hypothetical comparisons, not trading instructions.'}

def analyze_holding(h,p,m=None,portfolio_total=None,f=None,goal=None,tracking=None,company_value=None,sector_value=None):
    m=m if m is not None else market_snapshot(h['symbol'],h['exchange'])
    f=f if f is not None else research.fundamentals(m['ticker'])
    a=_legacy_analyze_holding(h,p,m,portfolio_total,f)
    return hi.assess(a,h,p,m,f,portfolio_total,goal,tracking,company_value,sector_value)


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "FolioIQ API", "timestamp": datetime.now(timezone.utc).isoformat()}

@app.get("/api/profile")
def read_profile():
    return get_profile()

@app.put("/api/profile")
def save_profile(profile: ProfileIn):
    values = profile.model_dump()
    values["updated_at"] = datetime.now(timezone.utc).isoformat()
    cols = ",".join(["id"] + list(values.keys()))
    placeholders = ",".join(["?"] * (len(values) + 1))
    updates = ",".join([f"{k}=excluded.{k}" for k in values.keys()])
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        first = not conn.execute("SELECT 1 FROM profile WHERE id=1").fetchone()
        conn.execute(f"INSERT INTO profile ({cols}) VALUES ({placeholders}) ON CONFLICT(id) DO UPDATE SET {updates}", [1] + list(values.values()))
        if first and values.get("dedicated_cash") is not None and not conn.execute("SELECT 1 FROM holdings LIMIT 1").fetchone():
            cashbook.confirm(conn,values["dedicated_cash"])
    return {"saved": True, "profile": get_profile()}

@app.get("/api/holdings")
def read_holdings():
    return get_holdings()

@app.post("/api/holdings")
def add_holding(holding: HoldingIn, record_purchase: bool=False):
    data = holding.model_dump()
    research.ticker(data["symbol"],data["exchange"])
    data["symbol"] = data["symbol"].strip().upper()
    data["exchange"] = data["exchange"].upper()
    data["created_at"] = datetime.now(timezone.utc).isoformat()
    with db() as conn:
        ensure_holding_date(conn)
        if not conn.in_transaction: conn.execute("BEGIN IMMEDIATE")
        if record_purchase: cashbook.change_cash(conn,-cashbook.money(data["quantity"]*data["average_price"]))
        cur = conn.execute("INSERT INTO holdings (symbol,exchange,quantity,average_price,objective,horizon_months,expected_return,thesis,purchase_date,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)", list(data.values()))
        new_id = cur.lastrowid
    return next(h for h in get_holdings() if h["id"] == new_id)

@app.put('/api/investment-cash')
def confirm_investment_cash(data:cashbook.CashIn):
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        cashbook.confirm(conn,data.amount)
    return get_profile()

@app.post('/api/holdings/{holding_id}/sale')
def record_sale(holding_id:int,data:cashbook.SaleIn):
    with db() as conn:
        conn.execute('BEGIN IMMEDIATE')
        return cashbook.sell(conn,holding_id,data)

@app.delete("/api/holdings/{holding_id}")
def delete_holding(holding_id: int):
    with db() as conn:
        cur = conn.execute("DELETE FROM holdings WHERE id=?", (holding_id,))
        if cur.rowcount == 0:
            raise HTTPException(404, "Holding not found")
    return {"deleted": True}

@app.get("/api/market/{symbol}")
def get_market(symbol: str, exchange: str = "NSE"):
    return market_snapshot(symbol, exchange)

@app.get("/api/analysis")
def get_analysis():
    p = get_profile()
    if not p:
        raise HTTPException(400, "Complete your investor profile before requesting personalized analysis.")
    holdings = get_holdings()
    goal,tracking=hi.tracking_context(db)
    results, errors = [], []
    def retrieve(h):
        try:
            m=market_snapshot(h['symbol'],h['exchange'])
            if hi.number(m.get('price')) is None or m['price']<=0: raise ValueError('Invalid price')
            try: f=research.fundamentals(m['ticker']) or {}
            except Exception: f={'available':False}
            return h,m,f,None
        except Exception as e: return h,None,None,e.detail if isinstance(e,HTTPException) else 'Market data unavailable.'
    with ThreadPoolExecutor(max_workers=5) as pool: snapshots=list(pool.map(retrieve,holdings))
    total=sum(h['quantity']*m['price'] for h,m,f,e in snapshots if m) if all(m for h,m,f,e in snapshots) else None
    risk_total=total if all(m and hi.fresh(m) for h,m,f,e in snapshots) else None
    companies={}; sectors={}
    for h,m,f,e in snapshots:
        if not m: continue
        v=h['quantity']*m['price']; key=h['symbol'].upper().removesuffix('.NS').removesuffix('.BO')
        companies[key]=companies.get(key,0)+v
        sector=f.get('sector')
        if sector: sectors[sector]=sectors.get(sector,0)+v
    for h,m,f,e in snapshots:
        if e: errors.append({'holding_id':h['id'],'symbol':h['symbol'],'error':e}); continue
        try:
            key=h['symbol'].upper().removesuffix('.NS').removesuffix('.BO')
            results.append(analyze_holding(h,p,m,risk_total,f,goal,tracking,companies[key],sectors.get(f.get('sector'))))
        except Exception:
            errors.append({'holding_id':h['id'],'symbol':h['symbol'],'error':'Unable to assess this holding with the available data.'})
    now=datetime.now(timezone.utc).isoformat()
    with db() as conn:
        for a in results:
            status=a['insight']['status']; summary=a['insight']['summary']
            last=conn.execute('SELECT recommendation FROM assessment_history WHERE holding_id=? ORDER BY id DESC LIMIT 1',(a['holding_id'],)).fetchone()
            if not last or last['recommendation']!=status:
                conn.execute('INSERT INTO assessment_history(generated_at,holding_id,symbol,recommendation,summary) VALUES(?,?,?,?,?)',(now,a['holding_id'],a['symbol'],status,summary))
        realized=cashbook.realized(conn)
    return {'profile':p,'analyses':results,'errors':errors,'generated_at':now,'complete_valuation':total is not None and len(results)==len(holdings),'goal_progress':hi.goal_progress(goal,tracking,results,holdings,realized)}

@app.post("/api/scenario")
def scenario(s: ScenarioIn):
    p = get_profile()
    if not p:
        raise HTTPException(400, "Complete your investor profile first.")
    h = next((x for x in get_holdings() if x["id"] == s.holding_id), None)
    if not h:
        raise HTTPException(404, "Holding not found")
    m = market_snapshot(h["symbol"], h["exchange"])
    projected_price = m["price"] * (1 + s.price_change_pct / 100)
    projected_value = (h["quantity"] + s.additional_investment / m["price"]) * projected_price
    invested = h["quantity"] * h["average_price"] + s.additional_investment
    cash_shortfall = max(0, s.cash_needed - projected_value)
    return {"symbol": h["symbol"], "current_price": m["price"], "projected_price": round(projected_price, 2), "projected_value": round(projected_value, 2), "projected_pnl": round(projected_value - invested, 2), "additional_investment": s.additional_investment, "cash_needed": s.cash_needed, "cash_shortfall": round(cash_shortfall, 2), "remaining_after_cash": round(max(0, projected_value - s.cash_needed), 2), "note": "Hypothetical calculation, not a forecast. Assumes additional investment at the latest retrieved price, fractional shares for illustration, then the entered price change and any cash withdrawal from this position. Excludes taxes and fees."}


@app.get('/api/search')
def search_stocks(q:str='',exchange:str='ALL',limit:int=30,offset:int=0):
    if exchange not in ('ALL','NSE','BSE') or len(q)>100 or not 1<=limit<=100 or offset<0:
        raise HTTPException(422,'Invalid stock search parameters.')
    return directory.search(q.strip(),exchange,limit,offset)

@app.get('/api/index-chart')
def index_chart(symbol:str='^NSEI'):
    return research.index_chart(symbol)

@app.get('/api/overview')
def market_overview(): return research.overview()

@app.get('/api/stock/{symbol}')
def stock_research(symbol:str,exchange:str='NSE'):
    d=research.stock_detail(symbol,exchange)
    try: d['technical']=market_snapshot(symbol,exchange)
    except HTTPException: d['technical']=None
    return d

@app.get('/api/watchlist')
def get_watchlist():
    with db() as conn: return [dict(r) for r in conn.execute('SELECT * FROM watchlist ORDER BY symbol')]

@app.put('/api/watchlist/{symbol}')
def add_watchlist(symbol:str,exchange:str='NSE'):
    research.ticker(symbol,exchange)
    with db() as conn: conn.execute('INSERT OR IGNORE INTO watchlist VALUES (?,?)',(symbol.upper(),exchange.upper()))
    return get_watchlist()

@app.delete('/api/watchlist/{symbol}')
def delete_watchlist(symbol:str,exchange:str='NSE'):
    with db() as conn: conn.execute('DELETE FROM watchlist WHERE symbol=? AND exchange=?',(symbol.upper(),exchange.upper()))
    return get_watchlist()

@app.put('/api/holdings/{holding_id}')
def update_holding(holding_id:int,holding:HoldingIn):
    data=holding.model_dump(); research.ticker(data['symbol'],data['exchange']); data['symbol']=data['symbol'].strip().upper(); data['exchange']=data['exchange'].upper()
    with db() as conn:
        ensure_holding_date(conn)
        cur=conn.execute('UPDATE holdings SET '+','.join(k+'=?' for k in data)+' WHERE id=?',list(data.values())+[holding_id])
        if not cur.rowcount: raise HTTPException(404,'Holding not found')
    return next(h for h in get_holdings() if h['id']==holding_id)

@app.get('/api/assessment-history')
def assessment_history():
    with db() as conn: rows=[dict(r) for r in conn.execute('SELECT * FROM assessment_history ORDER BY id DESC LIMIT 50')]
    for row in rows:
        if row['recommendation'] in ('HOLD / MONITOR','REASSESS POSITION','REVIEW / REDUCE RISK'):
            row['recommendation']='Earlier version assessment'; row['summary']='Recorded before the risk-diagnostics update.'
    return rows

@app.get('/api/profile-assessment')
def profile_assessment():
    p=get_profile()
    if not p: return None
    score,reserves,surplus=score_capacity(p)
    return {'capacity':score,'reserves_months':reserves,'monthly_surplus':surplus,'tolerance':{'Low':25,'Moderate':55,'High':80}.get(p['risk_tolerance'],50)}


@app.get('/api/personalization-demo')
def personalization_demo():
    # Explicitly synthetic and separate from market endpoints and user data.
    m={'ticker':'DEMO','price':90,'ema20':85,'ema50':80,'macd_bullish':True,'rsi14':55,'drawdown_6m_pct':-24,'volatility_pct':32,'data_as_of':date.today().isoformat()}
    f={'available':True,'earningsGrowth':.08,'revenueGrowth':.06,'sector':'Illustrative sector','trailingEps':5,'returnOnEquity':.14}
    h={'id':0,'symbol':'DEMO','exchange':'Illustrative','quantity':100,'average_price':100,'horizon_months':24,'objective':'Long-term wealth creation','expected_return':12,'thesis':'Long-term earnings growth'}
    base={'occupation':'Student','monthly_income':5000,'monthly_expenses':15000,'external_support_monthly':10000,'support_source':'Parents / family','income_stability':'Irregular','total_savings':5000,'emergency_fund':5000,'liabilities':0,'investable_capital':20000,'liquidity_need':'Within 3 months','risk_tolerance':'Moderate','primary_goal':'Long-term wealth creation','default_horizon':'Long term','affordable_loss':1500,'dedicated_cash':1000,'upcoming_cash_amount':3000}
    other={**base,'occupation':'Salaried professional','monthly_income':60000,'monthly_expenses':30000,'external_support_monthly':0,'support_source':'No external support','income_stability':'Fixed','total_savings':300000,'emergency_fund':180000,'investable_capital':150000,'liquidity_need':'No planned need','risk_tolerance':'High','affordable_loss':15000,'dedicated_cash':10000,'upcoming_cash_amount':0}
    return {'note':'Synthetic teaching scenario: identical market and holding inputs, different financial profiles. Not live stock data or actual advice. Does not modify your portfolio.','cases':[{'profile':p,'analysis':analyze_holding(h,p,m,18000,f)} for p in [base,other]]}

# FolioIQ 1.3: pre-investment planning, persisted goals and opportunity screening.
import planning
import directory
planning.register(app, db, get_profile, get_holdings, score_capacity, market_snapshot, research, directory)

hi.register(app, db, get_profile)
accounts.register(app, DB_PATH, init_db)
