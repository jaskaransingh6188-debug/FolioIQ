"""Explainable holding diagnostics and neutral decision scenarios (cash equities)."""
import math, json, hashlib
from datetime import date, datetime
from calendar import monthrange
from pydantic import BaseModel, Field
from fastapi import HTTPException


def number(x):
    try:
        n=float(x); return n if math.isfinite(n) else None
    except (TypeError,ValueError): return None


def fresh(m):
    try: return 0 <= (date.today()-date.fromisoformat(m['data_as_of'])).days <= 7
    except (KeyError,TypeError,ValueError): return False


def rupee(x): return f'₹{x:,.0f}'


def deadline(start,months):
    y,m=divmod(start.year*12+start.month-1+months,12)
    return date(y,m+1,min(start.day,monthrange(y,m+1)[1]))


def fingerprint(goal):
    return hashlib.sha256(json.dumps(goal,sort_keys=True,separators=(',',':')).encode()).hexdigest()


def tracking_context(db):
    # Lazy additive migration for all pre-existing account databases.
    with db() as c:
        c.execute('CREATE TABLE IF NOT EXISTS goal_tracking (id INTEGER PRIMARY KEY CHECK(id=1), goal_key TEXT NOT NULL, cash REAL NOT NULL, started TEXT NOT NULL)')
        row=c.execute('SELECT payload FROM investment_goal WHERE id=1').fetchone()
        g=json.loads(row['payload']) if row else None
        t=c.execute('SELECT * FROM goal_tracking WHERE id=1').fetchone()
    return g,dict(t) if t and g and t['goal_key']==fingerprint(g) else None


class Tracking(BaseModel):
    enabled: bool
    cash: float=Field(default=0,ge=0,le=1e10,allow_inf_nan=False)
    apply_to_holdings: bool=False


def register(app,db,get_profile):
    @app.put('/api/goal-tracking')
    def set_tracking(data:Tracking):
        profile=get_profile()
        if not profile: raise HTTPException(400,'Complete your profile first.')
        if data.apply_to_holdings: raise HTTPException(400,'Edit individual holding plans separately from the portfolio goal.')
        g,t=tracking_context(db)
        with db() as c:
            if not data.enabled:
                c.execute('DELETE FROM goal_tracking WHERE id=1')
            else:
                if not g: raise HTTPException(400,'Save an investment goal first.')
                c.execute('INSERT INTO goal_tracking VALUES(1,?,?,?) ON CONFLICT(id) DO UPDATE SET goal_key=excluded.goal_key,cash=excluded.cash,started=excluded.started',(fingerprint(g),data.cash,t['started'] if t else date.today().isoformat()))
        return {'enabled':data.enabled}


def goal_progress(goal,tracking,results,holdings,realized=0):
    if not goal: return None
    target=goal['target_amount']; start=goal['available_cash']; planned=goal.get('monthly_contribution',0)*goal['months']
    profit_target=max(0,target-start-planned)
    base={'name':goal['name'],'target':target,'starting_cash':start,'months':goal['months'],'linked':bool(tracking),'profit_target':round(profit_target,2),'planned_contributions':round(planned,2)}
    if not tracking: return base
    end=deadline(date.fromisoformat(tracking['started']),goal['months'])
    base.update(deadline=end.isoformat(),days_left=max(0,(end-date.today()).days),started=tracking['started'],realized_pnl=round(realized,2))
    complete=len(results)==len(holdings) and all(fresh(a['market']) for a in results)
    if not complete: return {**base,'complete':False}
    unrealized=sum(a['pnl'] for a in results); profit=realized+unrealized
    return {**base,'complete':True,'unrealized_pnl':round(unrealized,2),'profit':round(profit,2),'gap':round(max(0,profit_target-profit),2),'progress_pct':round(profit/profit_target*100,2) if profit_target>0 else None}


def assess(a,h,p,m,f,portfolio_total=None,goal=None,tracking=None,company_value=None,sector_value=None):
    """Preserve legacy API fields; add independent market evidence and personal findings."""
    ctx=a['investor_context']; effective=ctx['effective_risk_score']; capacity=ctx['risk_capacity_score']
    price=a['price']; current=a['current_value']; pnl=a['pnl_pct']; vol=number(m.get('volatility_pct')); dd=number(m.get('drawdown_6m_pct'))
    horizon=h['horizon_months']; planned_end=None; remaining_days=None
    if h.get('purchase_date'):
        try:
            planned_end=deadline(date.fromisoformat(h['purchase_date']),horizon); remaining_days=(planned_end-date.today()).days
        except (ValueError,TypeError): pass
    limit=number(p.get('affordable_loss')); cap=number(p.get('investable_capital')) or 0
    threshold=25 if effective<40 else 35 if effective<70 else 50
    preservation='preservation' in (p.get('primary_goal','')+' '+h.get('objective','')).lower()
    goal_days=None
    if tracking and goal: goal_days=(deadline(date.fromisoformat(tracking['started']),goal['months'])-date.today()).days
    if preservation or (remaining_days<365 if remaining_days is not None else horizon<12): threshold=max(25,threshold-10)
    trend='Rising' if price>m['ema20']>m['ema50'] and m.get('macd_bullish') else 'Falling' if price<m['ema20']<m['ema50'] else 'Mixed'
    metrics=[(key,label,number(f.get(key))) for key,label in [('trailingEps','Earnings per share'),('returnOnEquity','Return on equity'),('revenueGrowth','Revenue growth'),('earningsGrowth','Earnings growth')]]
    known=[v for _,_,v in metrics if v is not None]; pos=sum(v>0 for v in known); neg=sum(v<0 for v in known)
    fundamental='Limited data' if len(known)<2 else 'Positive' if pos==len(known) else 'Weak' if neg>=max(2,len(known)/2) else 'Mixed'
    flags=[]
    def flag(code,title,detail,level='review'):
        flags.append({'code':code,'title':title,'detail':detail,'level':level})
    if not fresh(m): flag('stale','Price needs updating','The latest available price is more than seven days old or undated. Refresh before comparing.', 'data')
    if vol is None or dd is None: flag('risk_data','Price risk data incomplete','Historical volatility or drawdown is unavailable.','data')
    if fundamental=='Limited data': flag('fund_data','Company data incomplete','Too few financial indicators are available to judge business performance.','data')
    if portfolio_total is None: flag('partial','Portfolio data incomplete','Some holding prices are unavailable or outdated; total exposure cannot be calculated.','data')
    if p.get('capital_source')=='Borrowed money': flag('borrowed','Borrowed investment money','Repayments are still due even if share prices fall.','high')
    stress=current*.2; total_stress=portfolio_total*.2 if portfolio_total is not None else None
    if limit is None: flag('loss_unknown','Loss limit not set','Enter an affordable loss in your profile to compare your exposure.','data')
    elif stress>limit: flag('position_loss','Holding exceeds loss limit',f'A 20% fall in this holding alone would lose {rupee(stress)}, above your {rupee(limit)} limit.','high')
    elif total_stress is not None and total_stress>limit: flag('portfolio_loss','Portfolio exceeds loss limit',f'A 20% fall across your holdings would lose {rupee(total_stress)}, above your {rupee(limit)} limit.','high')
    need=number(p.get('upcoming_cash_amount')); unused=number(p.get('dedicated_cash'))
    if need is not None and need>0 and unused is not None and need>unused: flag('cash','Cash may be needed',f'Upcoming expenses exceed your stated unused cash by {rupee(need-unused)}. Compare how much cash each choice would release.','high')
    elif need is None and p.get('liquidity_need') not in (None,'No planned need'): flag('cash_unknown','Confirm upcoming cash needs','Your profile has a cash deadline but no confirmed amount.','review')
    weight=company_value/portfolio_total*100 if company_value is not None and portfolio_total else a.get('position_weight_pct')
    concentration=35 if effective<40 else 40 if effective<70 else 50
    if weight is not None and weight>concentration: flag('company','High company exposure',f'{weight:.1f}% of your tracked equity value is in this company; the model comparison level for your profile is {concentration}%.')
    elif cap and current/cap>.5: flag('capital','High capital exposure',f'This holding is {current/cap*100:.1f}% of your stated investment capital.')
    sw=sector_value/portfolio_total*100 if sector_value is not None and portfolio_total else None
    if sw is not None and sw>60: flag('sector','High sector exposure',f'{sw:.1f}% of your tracked equity value is in {a["sector"]}.')
    if vol is not None and vol>threshold: flag('volatility','Above your risk range',f'Historical volatility is {vol:.1f}%; your profile comparison level is {threshold}%.')
    if dd is not None and limit is not None and current*abs(min(dd,0))/100>limit: flag('drawdown','Past decline exceeds loss limit',f'A repeat of the observed {abs(dd):.1f}% six-month drawdown on today’s holding value would lose {rupee(current*abs(dd)/100)}.')
    if preservation: flag('preservation','Capital is not protected','Shares can lose value even if your goal is to protect capital.')
    if (remaining_days<180 if remaining_days is not None else horizon<=6): flag('short','Short timeframe','Prices may fall before the planned timeframe.')
    if remaining_days is not None and remaining_days<=0: flag('deadline','Planned duration has ended','The original holding timeframe has passed. Review whether the objective and cash needs have changed.')
    if trend=='Falling' or fundamental=='Weak': flag('market','Original reason needs review','The price trend or available financial indicators have weakened; check your original reason for investing.')
    if 'dividend' in h.get('objective','').lower() or 'income' in h.get('objective','').lower():
        dy=number(f.get('dividendYield'))
        if dy is None or dy<=0: flag('income','Income evidence unclear','A positive dividend yield was not established by available data. Future dividends are not guaranteed.')
    objective=h.get('objective',''); obj=objective.lower(); growth=[v for key,_,v in metrics if key in ('revenueGrowth','earningsGrowth') and v is not None]; dy=number(f.get('dividendYield'))
    if 'dividend' in obj or 'income' in obj:
        alignment='Reported dividend yield is positive; future payouts are uncertain.' if dy is not None and dy>0 else 'Available data does not establish dividend income.'
    elif 'short-term' in obj:
        alignment=f'The current trend is {trend.lower()}. Short-term price direction can reverse.'
    elif 'value' in obj:
        pe=number(f.get('trailingPE')); alignment=f'Reported P/E is {pe:.1f}; compare with peers and business outlook before judging value.' if pe is not None and pe>0 else 'Valuation evidence is incomplete.'
    elif 'preservation' in obj:
        alignment='Equity prices can decline; capital protection is not guaranteed.'
    elif 'growth' in obj or 'wealth' in obj or 'appreciation' in obj:
        alignment='Reported revenue and earnings growth are positive.' if len(growth)==2 and all(v>0 for v in growth) else 'Reported growth is mixed or negative.' if any(v<0 for v in growth) else 'Growth evidence is incomplete or flat.'
    else: alignment='Compare your original reason with the available financial indicators and price trend.'
    expected=number(h.get('expected_return'))
    target_state='Not set' if expected is None else 'Reached on paper' if pnl>=expected else 'Not reached yet'
    # No inference of actual purchase date from record creation, and no automated verification of free-text thesis.
    severe=next((x for x in flags if x['level']=='high'),None); review=next((x for x in flags if x['level']=='review'),None); data=next((x for x in flags if x['level']=='data'),None)
    primary=next((x for x in flags if x['code']=='stale'),None) or severe or review or data
    status=primary['title'] if primary else 'No major risk flag'
    summary=primary['detail'] if primary else 'The checked indicators are within your profile comparison limits. This does not establish safety or future gains.'
    a['insight']={'status':status,'tone':'warning' if primary else 'neutral','summary':summary,'flags':flags,'trend':trend,'fundamentals':fundamental,'fundamental_metrics':[{'label':label,'value':v,'percent':key in ('returnOnEquity','revenueGrowth','earningsGrowth')} for key,label,v in metrics], 'volatility_limit':threshold,'company_weight':round(weight,1) if weight is not None else None,'sector_weight':round(sw,1) if sw is not None else None,'portfolio_value':round(portfolio_total,2) if portfolio_total is not None else None,'position_loss_20':round(stress,2),'portfolio_loss_20':round(total_stress,2) if total_stress is not None else None,'loss_limit':limit,'quantity':h['quantity'],'average_price':h['average_price'],'objective':h.get('objective'),'horizon_months':horizon,'expected_return':expected,'target_state':target_state,'thesis':h.get('thesis') or '', 'goal_days':goal_days,'goal_months':goal['months'] if tracking and goal else None,'objective_evidence':alignment,'planned_end':planned_end.isoformat() if planned_end else None,'remaining_days':remaining_days,'risk_label':'Limited' if effective<40 else 'Moderate' if effective<70 else 'Higher','fresh':fresh(m)}
    a['insight']['decision_focus']=decision_focus(a,h,p,m,flags,trend,fundamental,threshold,concentration,weight,sw,remaining_days,goal_days)
    return a


def decision_focus(a,h,p,m,flags,trend,fundamental,threshold,concentration,weight,sw,remaining_days,goal_days):
    """Computed diagnostic headline, not a trade signal. All choices remain available."""
    by={f['code']:f for f in flags}
    def result(code,title,reason,tone='warning'):
        return dict(code=code,title=title,reason=reason,tone=tone)
    incomplete=next((f for f in flags if f['level']=='data'),None)
    if incomplete:
        return result('review','Check missing data',incomplete['detail'])
    if 'deadline' in by or 'cash' in by or 'borrowed' in by:
        f=next(by[k] for k in ('cash','borrowed','deadline') if k in by)
        return result('exit','Exit scenario — cash needed' if f['code']=='cash' else 'Exit scenario — borrowed funds' if f['code']=='borrowed' else 'Holding period ended',f['detail'])
    exposure=next((by[k] for k in ('position_loss','portfolio_loss','company','capital','sector','volatility','drawdown') if k in by),None)
    if exposure:
        return result('reduce','Reduce exposure scenario',exposure['detail'])
    # Short duration alone is a caution, not a reason to invalidate an otherwise aligned holding.
    material=[f for f in flags if f['code']!='short']
    if material:
        return result('review','Check investment rationale' if material[0]['code']=='market' else material[0]['title'],material[0]['detail'])
    if 'short' in by and (trend!='Rising' or fundamental!='Positive'):
        return result('review','Short-term risk needs attention',by['short']['detail'])
    x=a['insight']; cash=number(p.get('dedicated_cash')); need=number(p.get('upcoming_cash_amount')); price=number(a.get('price')); total=x.get('portfolio_value'); limit=x.get('loss_limit')
    # Extra exposure is only a scenario to examine, not a recommendation. One whole share is an affordability test.
    if (p.get('cash_confirmed') and cash is not None and need is not None and price and price>0 and cash-need>=price
        and total is not None and total>0 and limit is not None and (total+price)*.2<=limit
        and weight is not None and (total*weight/100+price)/(total+price)*100<=concentration
        and sw is not None and (total*sw/100+price)/(total+price)*100<=60
        and trend=='Rising' and fundamental=='Positive' and a['investor_context']['effective_risk_score']>=40
        and h['horizon_months']>=12 and (remaining_days is None or remaining_days>=365)):
        return result('add','Buy-more scenario feasible','Positive market checks and confirmed cash; compare extra exposure against your loss limit.','neutral')
    return result('hold','Hold scenario — checks aligned','No major risk warning from the available checks; your short-term target remains uncertain.' if 'short' in by else 'No major risk flag in the available checks. Future gains are not guaranteed.','neutral')
