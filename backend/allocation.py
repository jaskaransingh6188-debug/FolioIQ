"""User-selected, hypothetical cash-equity allocation; no orders or price forecasts."""
import math
from decimal import Decimal, ROUND_FLOOR
from datetime import date
from pydantic import BaseModel, Field
from typing import Literal

class Quote(BaseModel):
    symbol: str = Field(min_length=1,max_length=24)
    exchange: Literal['NSE','BSE']='NSE'
    sector_group: str = Field(default='Unknown',max_length=80)
    price: float = Field(gt=0,le=1e8,allow_inf_nan=False)
    volatility: float | None = Field(default=None,ge=0,le=1e6,allow_inf_nan=False)
    return_1y_pct: float | None = Field(default=None,ge=-100,le=1e9,allow_inf_nan=False)
    as_of: str | None = None

class Scenario(BaseModel):
    stocks: list[Quote] = Field(min_length=1,max_length=20)
    budget: float = Field(ge=.01,le=1e10,allow_inf_nan=False)
    method: Literal['adaptive','equal','inverse_volatility']='adaptive'


def risk_settings(r,p):
    effective=r['effective']; horizon=r['horizon_months']
    threshold=25 if effective<40 else 35 if effective<70 else 50
    alpha,beta,style=(2.0,0.0,'Risk-focused') if effective<40 else (1.0,.5,'Balanced') if effective<70 else (.25,1.0,'Performance-focused')
    # A short deadline or capital preservation reduces performance sensitivity;
    # this never promotes risk just because a target is ambitious.
    if horizon<12 or p.get('primary_goal')=='Capital preservation':
        threshold=max(25,threshold-10)
        alpha=max(alpha,1.0); beta=min(beta,.5)
        style='Risk-focused' if alpha>=2 else 'Balanced (short timeframe)' if horizon<12 else 'Balanced (capital preservation)'
    return {'alpha':alpha,'beta':beta,'style':style,'volatility_limit':threshold}


def growth(p,c,n,annual):
    i=(1+annual/100)**(1/12)-1; g=(1+i)**n
    return p*g+c*(n if abs(i)<1e-12 else (g-1)/i)


def calculate(s:Scenario,r,p,goal=None):
    budget=r.get('budget')
    if budget is None or budget<=0: raise ValueError('Confirm available investment cash in your profile first.')
    if s.budget>budget+1e-6: raise ValueError('The scenario exceeds your available cash.')
    if len({(q.exchange,q.symbol.upper()) for q in s.stocks})!=len(s.stocks): raise ValueError('Select each stock only once.')
    settings=risk_settings(r,p)
    alpha,beta=(0,0) if s.method=='equal' else (1,0) if s.method=='inverse_volatility' else (settings['alpha'],settings['beta'])
    if alpha and any(q.volatility is None or q.volatility<=0 for q in s.stocks): raise ValueError('Risk-weighted scenarios require nonzero volatility for every selected stock. Try equal allocation.')
    # A volatility floor reduces sensitivity to near-zero historical estimates.
    # Historical performance is bounded; missing history is neutral and disclosed.
    factors=[(1+max(-.8,min(1,(q.return_1y_pct or 0)/50)))**beta / (max(5,q.volatility or 5)**alpha) for q in s.stocks]
    total=sum(factors); weights=[x/total for x in factors]
    cents=lambda x: int((Decimal(str(x))*100).to_integral_value(rounding=ROUND_FLOOR))
    budget_cents=cents(s.budget); rows=[]; sector={}; spent=0
    for q,w in zip(s.stocks,weights):
        price_cents=cents(q.price)
        if price_cents<=0: raise ValueError('A selected share price is below one paisa.')
        # Provider prices are displayed to two decimals. Round up fractional paise defensively.
        if Decimal(str(q.price))*100>price_cents: price_cents+=1
        target_cents=int(budget_cents*w); quantity=target_cents//price_cents; amount=quantity*price_cents; spent+=amount
        if amount: sector[q.sector_group]=sector.get(q.sector_group,0)+amount
        rows.append({'symbol':q.symbol,'exchange':q.exchange,'sector_group':q.sector_group,'price':price_cents/100,'target_weight':round(w*100,2),'quantity':quantity,'amount':amount/100,'weight':round(amount/budget_cents*100,2),'as_of':q.as_of})
    cash=(budget_cents-spent)/100; invested=spent/100; loss=round(invested*.2,2); affordable=r.get('affordable_loss'); notes=[]
    if sum(x['quantity']>0 for x in rows)<2: notes.append('Fewer than two companies fit this scenario.')
    if sector and max(sector.values())/max(1,spent)>.5: notes.append('Over half of invested money is in one sector.')
    if rows and spent and max(x['amount'] for x in rows)/invested>.4: notes.append('Over 40% of invested money is in one company.')
    if any(x['quantity']==0 for x in rows): notes.append('Some shares cost more than their allocated amount.')
    if beta and any(q.return_1y_pct is None for q in s.stocks): notes.append('Missing historical returns use a neutral performance factor.')
    if affordable is None: notes.append('Set your affordable loss to compare this scenario.')
    elif loss>affordable: notes.append('A 20% fall exceeds your stated loss limit.')
    projection=None
    # Compare only when starting capital matches the goal; do not count unused cash twice.
    if goal and abs(s.budget-goal['available_cash'])<.01:
        n=r['horizon_months']; rate=goal.get('assumed_annual_return',8)
        final=growth(invested,goal['monthly_contribution'],n,rate)+cash
        projection={'target':goal['target_amount'],'projected':round(final,2),'gap':round(max(0,goal['target_amount']-final),2),'rate':rate,'months':n}
    return {'rows':rows,'budget':budget_cents/100,'invested':invested,'cash':cash,'stress_loss':loss,'affordable_loss':affordable,'sector_count':len(sector),'company_count':sum(x['quantity']>0 for x in rows),'notes':notes,'method':s.method,'style':settings['style'] if s.method=='adaptive' else 'Equal split' if s.method=='equal' else 'Inverse volatility','alpha':alpha,'beta':beta,'goal_projection':projection}
