"""Synthetic offline 1.8 integration tests. Never touches actual investor databases."""
import os,sys,tempfile,types,unittest,sqlite3
from pathlib import Path
from datetime import date,timedelta
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
tmp=tempfile.TemporaryDirectory();os.environ['FOLIOIQ_DB']=str(Path(tmp.name)/'investor_intelligence.db')
sys.modules['yfinance']=types.SimpleNamespace(Ticker=lambda *a,**k:None)
import main
p=dict(age=21,occupation='Student',income_stability='Irregular',monthly_income=5000,monthly_expenses=15000,monthly_savings=0,total_savings=5000,emergency_fund=5000,liabilities=0,investable_capital=20000,liquidity_need='No planned need',risk_tolerance='High',investment_experience='Beginner',primary_goal='Capital appreciation',default_horizon='Long term',external_support_monthly=10000,support_source='Parents / family',dedicated_cash=2000,upcoming_cash_amount=0,affordable_loss=1500,capital_source='Parents / family',support_reliability='Regular')
professional={**p,'occupation':'Salaried professional','income_stability':'Fixed','monthly_income':60000,'monthly_expenses':30000,'external_support_monthly':0,'support_source':'No external support','emergency_fund':180000,'total_savings':300000,'investable_capital':100000,'affordable_loss':15000}
h=dict(symbol='TCS',exchange='NSE',quantity=100,average_price=100,objective='Capital appreciation',horizon_months=12,expected_return=15,thesis='Revenue and earnings growth')
quotes={'TCS':90,'INFY':90}
old=set();missing=set()
def market(symbol,exchange):
    if symbol in missing: raise main.HTTPException(502,'Unavailable')
    return {'ticker':symbol,'price':quotes[symbol],'ema20':85,'ema50':80,'macd_bullish':True,'rsi14':55,'drawdown_6m_pct':-24,'volatility_pct':32,'data_as_of':(date.today()-timedelta(days=10 if symbol in old else 0)).isoformat()}
main.market_snapshot=market
main.research.fundamentals=lambda t:{'available':True,'earningsGrowth':.08,'revenueGrowth':.06,'trailingEps':5,'returnOnEquity':.14,'sector':'Technology' if t=='TCS' else 'Healthcare'}
client=TestClient(main.app)
def register(name):
    r=client.post('/api/auth/register',json={'username':name,'password':'offline-test-password'});assert r.status_code==200,r.text
    return {'Authorization':'Bearer '+r.json()['token']}
class Test(unittest.TestCase):
 def test_integration(self):
    a,b=register('student'),register('professional')
    for headers,profile in ((a,p),(b,professional)):
        self.assertEqual(client.put('/api/profile',headers=headers,json=profile).status_code,200)
        for symbol in quotes:
            r=client.post('/api/holdings',headers=headers,json={**h,'symbol':symbol});self.assertEqual(r.status_code,200,r.text)
    # Simulate an existing second account whose 1.7 schema did not have a purchase date.
    workspace=next((Path(tmp.name)/'investor_intelligence_workspaces').glob('*.sqlite3'))
    with sqlite3.connect(workspace) as db: db.execute('ALTER TABLE holdings DROP COLUMN purchase_date')
    self.assertIsNone(client.get('/api/holdings',headers=b).json()[0]['purchase_date'])
    data1=client.get('/api/analysis',headers=a).json();data2=client.get('/api/analysis',headers=b).json()
    x,y=data1['analyses'][0],data2['analyses'][0]
    self.assertEqual(x['market_only'],y['market_only']);self.assertEqual(x['insight']['trend'],y['insight']['trend']);self.assertNotEqual(x['insight']['status'],y['insight']['status'])
    self.assertEqual(x['insight']['status'],'Holding exceeds loss limit');self.assertEqual(y['insight']['status'],'No major risk flag')
    self.assertEqual(x['insight']['portfolio_loss_20'],3600);self.assertEqual(x['insight']['company_weight'],50)
    self.assertGreater(len(x['insight']['flags']),1)
    self.assertIn('positive',x['insight']['objective_evidence'])
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':True,'cash':2000}).status_code,400)
    g={'name':'Capital growth','target_amount':25000,'months':5,'available_cash':2000,'monthly_contribution':0,'assumed_annual_return':8}
    self.assertEqual(client.put('/api/investment-goal',headers=a,json=g).status_code,200)
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':True,'cash':2000}).status_code,200)
    progress=client.get('/api/analysis',headers=a).json()['goal_progress'];self.assertEqual(progress['profit'],-2000);self.assertEqual(progress['gap'],25000);self.assertAlmostEqual(progress['progress_pct'],-8.70);self.assertEqual(progress['unrealized_pnl'],-2000)
    self.assertIsNone(client.get('/api/analysis',headers=b).json()['goal_progress'])
    old.add('TCS');res=client.get('/api/analysis',headers=a).json();self.assertFalse(res['goal_progress']['complete']);self.assertTrue(any(x['insight']['status']=='Price needs updating' for x in res['analyses']));old.clear()
    missing.add('TCS');res=client.get('/api/analysis',headers=a).json();self.assertFalse(res['goal_progress']['complete']);self.assertEqual(len(res['errors']),1);missing.clear()
    self.assertEqual(client.put('/api/investment-goal',headers=a,json={**g,'target_amount':30000}).status_code,200);self.assertFalse(client.get('/api/analysis',headers=a).json()['goal_progress']['linked'])
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':True,'cash':1000}).status_code,200)
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':False}).status_code,200);self.assertFalse(client.get('/api/analysis',headers=a).json()['goal_progress']['linked'])
    hold=client.get('/api/holdings',headers=b).json()[0];past=(date.today()-timedelta(days=800)).isoformat();r=client.put(f"/api/holdings/{hold['id']}",headers=b,json={**hold,'purchase_date':past});self.assertEqual(r.status_code,200,r.text)
    z=next(x for x in client.get('/api/analysis',headers=b).json()['analyses'] if x['holding_id']==hold['id']);self.assertIn('deadline',[x['code'] for x in z['insight']['flags']]);self.assertLess(z['insight']['remaining_days'],0)
    self.assertEqual(client.put(f"/api/holdings/{hold['id']}",headers=b,json={**hold,'purchase_date':'2999-01-01'}).status_code,422)
    print('Same market:',x['market_only'],'| Student:',x['insight']['status'],'| Professional:',y['insight']['status'])
    print('Goal linked and isolated, stale/partial data guarded, deadline migration and validation passed.')
if __name__=='__main__':unittest.main(verbosity=2)
