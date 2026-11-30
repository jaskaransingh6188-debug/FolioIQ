"""Personal finance calculations and user-selected equity research. No trading calls."""
from datetime import date
from concurrent.futures import ThreadPoolExecutor
import math, json
import allocation
from fastapi import HTTPException, Query
from pydantic import BaseModel, Field
from typing import Literal

class Goal(BaseModel):
    name: str = Field(min_length=1,max_length=100)
    target_amount: float = Field(gt=0,le=1e10,allow_inf_nan=False)
    months: int = Field(ge=1,le=600)
    available_cash: float = Field(ge=0,le=1e10,allow_inf_nan=False)
    monthly_contribution: float = Field(ge=0,le=1e8,allow_inf_nan=False)
    assumed_annual_return: float = Field(default=8,ge=-90,le=100,allow_inf_nan=False)
    priority: Literal['High','Medium','Low']='High'
    flexibility: Literal['Fixed date','Flexible date']='Flexible date'

def num(v):
    try:
        n=float(v); return n if math.isfinite(n) else None
    except (ValueError,TypeError): return None

def readiness(p, goal, score_capacity, holdings):
    cap,reserves,surplus=score_capacity(p)
    tol={'Low':25,'Moderate':55,'High':80}.get(p['risk_tolerance'],25)
    effective=min(cap,tol)
    target_months=3 if p['income_stability']=='Fixed' else 6
    gap=max(0,p['monthly_expenses']*target_months-p['emergency_fund'])
    cash=num(p.get('dedicated_cash')); need=num(p.get('upcoming_cash_amount')); loss=num(p.get('affordable_loss'))
    budget=None if cash is None or need is None else max(0,min(cash,p['investable_capital'])-need)
    if p.get('capital_source')=='Borrowed money' and budget is not None: budget=0
    stress_surplus=surplus
    if p['occupation']=='Freelancer' and p.get('average_monthly_income',0)>0:
        stress_surplus-=max(0,p['average_monthly_income']-p.get('lowest_monthly_income',0))
    if p.get('support_reliability')!='Regular' and p.get('support_source')!='No external support':
        # score_capacity reports actual estimated inflows; uncertain support is excluded in this stress case.
        stress_surplus-=p.get('external_support_monthly',0)
    notes=[]
    if budget is None: notes.append('Confirm your unused investment cash and upcoming cash needs in your profile.')
    if surplus<=0: notes.append('You have no monthly surplus for adding new money. Your separate investment cash is assessed independently.')
    if gap>0: notes.append('Your emergency savings are below the model’s target. Keep essential expenses protected.')
    if p.get('capital_source')=='Borrowed money': notes.append('Borrowed funds can create repayment problems even if investments lose value.')
    if cash is not None and cash>p['investable_capital']: notes.append('Unused cash is capped at your stated total investment capital.')
    if need and cash is not None and need>=cash: notes.append('Your upcoming cash needs use up the stated unused cash.')
    if loss is None: notes.append('Enter how much you could afford to lose to compare risk scenarios.')
    if stress_surplus<surplus and stress_surplus<0: notes.append('A month with less income or support could leave a cash shortfall.')
    if p['liabilities']>0: notes.append('Remember to account for debt repayments in your expenses.')
    if p.get('investment_style') in ('Short-term trading','Swing trading'): notes.append('Short-term price changes are unpredictable. This planner covers cash equity scenarios only, not leverage or derivatives.')
    if p.get('investment_frequency')=='Recurring' and stress_surplus<=0: notes.append('Recurring contributions may not fit your current cash flow.')
    horizon={'Short term':6,'Medium term':24,'Long term':60}.get(p['default_horizon'],6)
    if goal: horizon=goal['months']
    return {'status':'Complete cash details' if budget is None else 'Cash needs cover your budget' if budget==0 else 'Explore your budget', 'capacity':cap,'tolerance':tol,'effective':effective,'reserve_months':reserves,'reserve_gap':round(gap,2),'reserve_target_months':target_months,'monthly_surplus':surplus,'stress_surplus':round(stress_surplus,2),'recurring_capacity':round(max(0,stress_surplus),2),'horizon_months':horizon,'notes':notes,'budget':None if budget is None else round(budget,2),'confirmed_cash':cash,'upcoming_cash':need,'affordable_loss':loss,'stated_capital':p['investable_capital'],'style':p.get('investment_style','Long-term investing'),'frequency':p.get('investment_frequency','One-time'),'capital_source':p.get('capital_source','Not specified')}

def project_goal(g,r):
    initial=g['available_cash']; n=g['months']; monthly=g['monthly_contribution']; target=g['target_amount']; scenarios=[]
    for rate in (-5,0,4,8,12):
        i=(1+rate/100)**(1/12)-1; growth=(1+i)**n; factor=n if i==0 else (growth-1)/i
        future=initial*growth+monthly*factor; required=max(0,(target-initial*growth)/factor)
        scenarios.append({'annual_return':rate,'projected_value':round(future,2),'gap':round(max(0,target-future),2),'required_monthly':round(required,2),'target_met':future>=target,'contribution_feasible':required<=r['recurring_capacity']})
    return {'goal':g,'initial_used':initial,'total_contributed':round(initial+monthly*n,2),'scenarios':scenarios,'notes':['These are hypothetical returns, not forecasts. Taxes, inflation and fees are excluded.','If the target is out of reach, compare a longer deadline, a smaller target or affordable monthly contributions.']}

def assess_stock(symbol,exchange,p,r,m,f,holdings):
    vol=num(m.get('volatility_pct')); dd=num(m.get('drawdown_6m_pct')); price=num(m.get('price'))
    fields=[num(f.get(k)) for k in ('trailingEps','returnOnEquity','revenueGrowth','earningsGrowth','trailingPE')]
    score=50; reasons=[]; cautions=[]; personal=[]
    if price is not None and price>m['ema20']>m['ema50']: score+=10; reasons.append('Price is above its recent averages.')
    elif price is not None and price<m['ema20']<m['ema50']: score-=10; cautions.append('Price is below its recent averages.')
    if m.get('macd_bullish') is True: score+=4; reasons.append('Momentum indicator is positive.')
    elif m.get('macd_bullish') is False: score-=4; cautions.append('Momentum indicator is negative.')
    if num(m.get('rsi14')) is not None and m['rsi14']>=70: score-=5; cautions.append('RSI is high; price may still fall.')
    for val,label,w in zip(fields[:4],['Earnings per share','Return on equity','Revenue growth','Earnings growth'],[8,8,6,6]):
        if val is not None and val>0: score+=w; reasons.append(label+' is positive.')
        elif val is not None and val<0: score-=w; cautions.append(label+' is negative.')
    budget=r['budget']; limit=r['affordable_loss']; threshold=allocation.risk_settings(r,p)['volatility_limit']
    if vol is not None: personal.append(f'Historical annual price volatility: {vol:.1f}%. Your illustrative comparison threshold is {threshold}%.')
    if price is not None and price>0 and budget is not None: personal.append(f'One share costs ₹{price:,.2f}; your unused scenario budget is ₹{budget:,.0f}.')
    if budget is not None and limit is not None: personal.append(f'A hypothetical 20% fall on your entire budget would be ₹{budget*.2:,.0f}, '+('above' if budget*.2>limit else 'within')+f' your stated ₹{limit:,.0f} loss limit.')
    if r['horizon_months']<36 or r['style'] in ('Short-term trading','Swing trading'): personal.append('Your timeframe or trading style is short; share prices can fall before you need the money.')
    if p['primary_goal']=='Capital preservation': personal.append('Shares cannot guarantee that your original capital will be preserved.')
    if p['primary_goal']=='Regular income': personal.append('Future dividends are not guaranteed.')
    owned=any(h['symbol'].upper().removesuffix('.NS').removesuffix('.BO')==symbol.upper().removesuffix('.NS').removesuffix('.BO') and h['exchange'].upper()==exchange for h in holdings)
    if owned: personal.append('You already own this stock; another purchase would increase exposure.')
    try: fresh=0<=(date.today()-date.fromisoformat(m['data_as_of'])).days<=7
    except (KeyError,ValueError,TypeError): fresh=False
    count=sum(x is not None for x in fields); complete=fresh and price is not None and price>0 and vol is not None and dd is not None and count>=2
    return {'symbol':symbol,'exchange':exchange,'name':f.get('longName') or symbol,'price':price,'as_of':m.get('data_as_of'),'sector':f.get('sector') or 'Unknown','market_score':max(0,min(100,score)) if complete else None,'fit_score':None,'status':'Research data' if complete else 'Limited data','reasons':reasons,'cautions':cautions,'personal':personal,'volatility':vol,'drawdown':dd,'fundamentals_count':count,'owned':owned,'pe':fields[4],'revenue_growth':fields[2],'market_cap':num(f.get('marketCap')), 'return_1y_pct':num(m.get('return_1y_pct')), 'return_basis':m.get('return_basis'), 'profile_volatility_limit':allocation.risk_settings(r,p)['volatility_limit'], 'profile_budget':budget, 'fundamentals_positive':sum(x is not None and x>0 for x in fields[:4]), 'fundamentals_observed':sum(x is not None for x in fields[:4]), 'trend':'Rising' if price is not None and price>m['ema20']>m['ema50'] and m.get('macd_bullish') else 'Falling' if price is not None and price<m['ema20']<m['ema50'] else 'Mixed'}

def candidate_rows(rows,limit=12):
    usable=[x for x in rows if x.get('series')=='EQ' and (num(x.get('price')) or 0)>0 and (num(x.get('volume')) or 0)>0]
    usable.sort(key=lambda x:x['price']*x['volume'],reverse=True)
    if not usable:return []
    upper=usable[:max(1,math.ceil(len(usable)*.6))]; chunks=[upper[:max(1,len(upper)//3)],upper[max(1,len(upper)//3):max(2,2*len(upper)//3)],upper[max(2,2*len(upper)//3):]]
    picks=[]
    for c in chunks:
        if c:
            k=min(len(c),limit//3); picks.extend(c[round(i*(len(c)-1)/max(1,k-1))] for i in range(k))
    return picks[:limit]

SECTOR_SAMPLE = {
    'Banking & finance': ['HDFCBANK','ICICIBANK','SBIN','AXISBANK','KOTAKBANK','BAJFINANCE','INDUSINDBK','FEDERALBNK','BANKBARODA','PNB','CHOLAFIN','SHRIRAMFIN'],
    'IT': ['TCS','INFY','HCLTECH','WIPRO','TECHM','LTIM','COFORGE','PERSISTENT','MPHASIS','OFSS','KPITTECH','LTTS'],
    'Healthcare': ['SUNPHARMA','DRREDDY','CIPLA','DIVISLAB','APOLLOHOSP','LUPIN','AUROPHARMA','ALKEM','TORNTPHARM','BIOCON','ZYDUSLIFE','MAXHEALTH'],
    'Energy': ['RELIANCE','ONGC','IOC','BPCL','GAIL','OIL','HINDPETRO','PETRONET','IGL','MGL','GUJGASLTD','CHENNPETRO'],
    'Consumer goods': ['ITC','HINDUNILVR','NESTLEIND','BRITANNIA','DABUR','MARICO','GODREJCP','TATACONSUM','COLPAL','EMAMILTD','UBL','VBL'],
    'Automobiles': ['MARUTI','M&M','EICHERMOT','BAJAJ-AUTO','HEROMOTOCO','TVSMOTOR','ASHOKLEY','BHARATFORG','BOSCHLTD','MOTHERSON','TIINDIA','SONACOMS'],
    'Industrials': ['LT','SIEMENS','ABB','BHEL','CUMMINSIND','HAL','BEL','CGPOWER','KEC','KALPATPOWR','AIAENG','THERMAX'],
    'Utilities': ['NTPC','POWERGRID','TATAPOWER','NHPC','JSWENERGY','TORNTPOWER','ADANIPOWER','ADANIENSOL','CESC','SJVN','NLCINDIA','RPOWER'],
    'Materials': ['TATASTEEL','JSWSTEEL','HINDALCO','VEDL','SAIL','NMDC','JINDALSTEL','ULTRACEMCO','GRASIM','AMBUJACEM','SHREECEM','DALBHARAT'],
    'Telecom & media': ['BHARTIARTL','IDEA','INDUSTOWER','TATACOMM','HFCL','ITI','ZEEL','SUNTV','PVRINOX','NETWORK18','HATHWAY','DISHTV'],
}

def sector_group(sector, industry):
    sec=(sector or '').lower(); ind=(industry or '').lower()
    if sec=='financial services': return 'Banking & finance'
    if sec=='technology': return 'IT'
    if sec=='healthcare': return 'Healthcare'
    if sec=='energy': return 'Energy'
    if sec=='consumer defensive': return 'Consumer goods'
    if sec=='consumer cyclical' and ('auto' in ind or 'vehicle' in ind or 'motorcycle' in ind): return 'Automobiles'
    if sec=='industrials': return 'Industrials'
    if sec=='utilities': return 'Utilities'
    if sec=='basic materials': return 'Materials'
    if sec=='communication services': return 'Telecom & media'
    return 'Other'

def register(app,db,get_profile,get_holdings,score_capacity,market_snapshot,research,directory):
    with db() as conn: conn.execute('CREATE TABLE IF NOT EXISTS investment_goal (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
    def goal_data():
        with db() as conn: row=conn.execute('SELECT payload FROM investment_goal WHERE id=1').fetchone()
        return json.loads(row['payload']) if row else None
    def context():
        p=get_profile()
        if not p: raise HTTPException(400,'Complete your investor profile first.')
        g=goal_data(); h=get_holdings(); return p,g,h,readiness(p,g,score_capacity,h)
    @app.get('/api/investment-plan')
    def get_plan():
        p,g,h,r=context(); r.update(allocation.risk_settings(r,p)); return {'readiness':r,'goal':g,'projection':project_goal(g,r) if g else None}
    @app.put('/api/investment-goal')
    def save_goal(goal:Goal):
        context()
        with db() as conn: conn.execute('INSERT INTO investment_goal(id,payload) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload',(json.dumps(goal.model_dump()),))
        return get_plan()
    @app.post('/api/allocation-scenario')
    def allocation_scenario(scenario:allocation.Scenario):
        p,g,h,r=context()
        try: return allocation.calculate(scenario,r,p,g)
        except ValueError as exc: raise HTTPException(422,str(exc)) from exc
    @app.get('/api/suitability/{symbol}')
    def suitability(symbol:str,exchange:str='NSE'):
        p,g,h,r=context(); ex=exchange.upper(); symbol=symbol.strip().upper(); research.ticker(symbol,ex)
        m=market_snapshot(symbol,ex); return assess_stock(symbol,ex,p,r,m,research.fundamentals(m['ticker']),h)
    @app.get('/api/discovery')
    def discovery():
        p,g,h,r=context(); report=directory.daily_movers(); rows=report.get('stocks',[]); candidates=candidate_rows(rows)
        def one(c):
            try:
                m=market_snapshot(c['symbol'],'NSE'); a=assess_stock(c['symbol'],'NSE',p,r,m,research.fundamentals(m['ticker']),h)
                if a['name']==c['symbol']: a['name']=c.get('name',c['symbol'])
                return a
            except Exception:return {'symbol':c['symbol'],'exchange':'NSE','name':c.get('name',c['symbol']),'status':'Limited data','market_score':None,'error':'Stock data unavailable.'}
        with ThreadPoolExecutor(max_workers=4) as pool: results=list(pool.map(one,candidates))
        return {'readiness':r,'results':results,'universe_count':len(rows),'sample_count':len(candidates),'ranked_count':sum(x.get('market_score') is not None for x in results),'session':report.get('movers_as_of'),'warning':report.get('movers_error')}

    @app.get('/api/opportunities')
    def opportunities(sectors: str='', profile_risk: bool=True, strong_only: bool=True):
        p,g,h,r=context()
        selected=[x for x in sectors.split(',') if x]
        if any(x not in SECTOR_SAMPLE for x in selected): raise HTTPException(422,'Unknown sector.')
        selected=list(dict.fromkeys(selected))
        # Selected sector samples are explicit; the broad mode adds the existing activity-band sample.
        report=directory.daily_movers() if not selected else {}
        rows=report.get('stocks',[])
        symbols=list(dict.fromkeys([sym for group in (selected or list(SECTOR_SAMPLE)) for sym in SECTOR_SAMPLE[group][: (12 if selected else 6)]] + ([c['symbol'] for c in candidate_rows(rows)] if not selected else [])))
        def one(symbol):
            try:
                m=market_snapshot(symbol,'NSE'); f=research.fundamentals(m['ticker']); a=assess_stock(symbol,'NSE',p,r,m,f,h)
                a['sector_group']=sector_group(f.get('sector'),f.get('industry'))
                return a
            except Exception: return None
        with ThreadPoolExecutor(max_workers=5) as pool: scanned=list(pool.map(one,symbols))
        usable=[a for a in scanned if a and a['status']=='Research data' and (not selected or a['sector_group'] in selected)]
        budget=r['budget']; threshold=allocation.risk_settings(r,p)['volatility_limit']
        def matches(a):
            return (not strong_only or (a['fundamentals_observed']>=3 and a['fundamentals_positive']>=3 and a['trend']=='Rising')) and (not profile_risk or (a['volatility'] is not None and a['volatility']<=threshold and (budget is None or budget==0 or a['price']<=budget)))
        results=[a for a in usable if matches(a)]
        # Order by observed market indicators only; profile supplies explicit optional filter, not a buy rating.
        results.sort(key=lambda a:(-(a['market_score'] or 0),a['volatility'],a['symbol']))
        # Deliver only the compact display fields, not repetitive diagnostic paragraphs.
        keys=('symbol','exchange','name','sector','sector_group','price','as_of','volatility','return_1y_pct','return_basis','fundamentals_positive','fundamentals_observed','trend')
        return {'results':[{k:a.get(k) for k in keys} for a in results[:20]],'matched_count':len(results),'sample_count':len(symbols),'available_count':len(usable),'volatility_limit':threshold,'budget':budget,'warning':report.get('movers_error'),'scope':'Selected NSE research sample' if selected else 'NSE sector sample plus trading-activity sample'}
