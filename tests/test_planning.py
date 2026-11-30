"""Offline checks for FolioIQ 1.4. Synthetic market input; no network."""
import os,sys,tempfile,types,unittest,sqlite3
from pathlib import Path
from datetime import date
import pandas as pd
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
tmp=tempfile.TemporaryDirectory(); os.environ['FOLIOIQ_DB']=str(Path(tmp.name)/'test.db')
# Simulate a database created before the new profile fields were added.
with sqlite3.connect(os.environ['FOLIOIQ_DB']) as c:
    c.execute('CREATE TABLE profile(id INTEGER PRIMARY KEY, age INTEGER, occupation TEXT, employment_status TEXT, income_stability TEXT, monthly_income REAL, monthly_expenses REAL, monthly_savings REAL, total_savings REAL, emergency_fund REAL, liabilities REAL, investable_capital REAL, liquidity_need TEXT, risk_tolerance TEXT, investment_experience TEXT, primary_goal TEXT, default_horizon TEXT, updated_at TEXT)')
    c.execute("INSERT INTO profile(id,age,occupation) VALUES(1,21,'Student')")
class FakeTicker:
    def __init__(self,t): self.t=t
    def history(self,**kw):
        idx=pd.bdate_range(end=date.today(),periods=180); c=[80+i*.1+((i%5)-2)*.25 for i in range(180)]
        return pd.DataFrame({'Open':c,'High':[x+1 for x in c],'Low':[x-1 for x in c],'Close':c,'Volume':[100000]*180},index=idx)
    def get_info(self): return {'longName':'Test Company','sector':'Technology','trailingPE':20,'trailingEps':5,'earningsGrowth':.1,'revenueGrowth':.08,'returnOnEquity':.15}
sys.modules['yfinance']=types.SimpleNamespace(Ticker=FakeTicker)
import main,planning,directory
client=TestClient(main.app)
registration=client.post("/api/auth/register",json={"username":"testuser","password":"test-password-123"})
assert registration.status_code==200,registration.text
client.headers.update({"Authorization":"Bearer "+registration.json()["token"]})
base={'age':21,'occupation':'Student','income_stability':'Irregular','monthly_income':5000,'monthly_expenses':15000,'monthly_savings':0,'total_savings':5000,'emergency_fund':5000,'liabilities':0,'investable_capital':20000,'liquidity_need':'Within 3 months','risk_tolerance':'High','investment_experience':'Beginner','primary_goal':'Long-term wealth creation','default_horizon':'Long term','external_support_monthly':10000,'support_source':'Parents / family','dedicated_cash':20000,'upcoming_cash_amount':0,'affordable_loss':1500,'support_reliability':'Regular','capital_source':'Parents / family'}
report={'stocks':[{'symbol':f'TEST{i}','name':f'Test {i}','series':'EQ','price':100+i,'volume':10000+i*1000} for i in range(150)],'movers_as_of':date.today().isoformat(),'movers_error':None}
directory.daily_movers=lambda:report
class Planning(unittest.TestCase):
 def test_end_to_end(self):
    self.assertEqual(client.get('/api/profile').json()['age'],21)
    self.assertIsNone(client.get('/api/profile').json()['dedicated_cash'])
    self.assertEqual(client.put('/api/profile',json=base).status_code,200)
    r=client.get('/api/investment-plan').json()['readiness']; self.assertEqual(r['budget'],20000); self.assertEqual(r['monthly_surplus'],0); self.assertEqual(r['reserve_gap'],85000); self.assertEqual(r['recurring_capacity'],0)
    a=client.get('/api/suitability/TCS').json();self.assertEqual(a['status'],'Research data');self.assertIsNone(a['fit_score'])
    g={'name':'Education','target_amount':500000,'months':60,'available_cash':20000,'monthly_contribution':5000}
    res=client.put('/api/investment-goal',json=g);self.assertEqual(res.status_code,200,res.text);d=res.json();self.assertEqual(d['projection']['scenarios'][1]['projected_value'],320000);self.assertEqual(client.get('/api/investment-plan').json()['goal']['name'],'Education')
    self.assertEqual(client.put('/api/investment-goal',json={**g,'months':0}).status_code,422)
    h={'symbol':'TCS','exchange':'NSE','quantity':100,'average_price':100,'objective':'Long-term wealth creation','horizon_months':24,'expected_return':12,'thesis':'Long-term earnings growth'}
    self.assertEqual(client.post('/api/holdings',json=h).status_code,200)
    s=client.get('/api/analysis').json()['analyses'][0];self.assertEqual(s['recommendation'],'Loss limit exceeded');self.assertIn('above',s['personal_factors'][0])
    p={**base,'occupation':'Salaried professional','income_stability':'Fixed','monthly_income':60000,'monthly_expenses':30000,'external_support_monthly':0,'support_source':'No external support','emergency_fund':180000,'total_savings':300000,'liquidity_need':'No planned need','investable_capital':100000,'dedicated_cash':60000,'affordable_loss':10000}
    self.assertEqual(client.put('/api/profile',json=p).status_code,200)
    b=client.get('/api/suitability/TCS').json();self.assertEqual(a['market_score'],b['market_score']);self.assertNotEqual(a['personal'],b['personal'])
    t=client.get('/api/analysis').json()['analyses'][0];self.assertEqual(s['market_score'],t['market_score']);self.assertNotEqual(s['recommendation'],t['recommendation'])
    x=client.get('/api/discovery').json();self.assertEqual(x['sample_count'],12);self.assertEqual(len({i['symbol'] for i in x['results']}),12)
    for change,expected in [({'upcoming_cash_amount':7000},13000),({'capital_source':'Borrowed money'},0),({'dedicated_cash':None},None)]:
        self.assertEqual(client.put('/api/profile',json={**base,**change}).status_code,200)
        self.assertEqual(client.get('/api/investment-plan').json()['readiness']['budget'],expected)
    m=main.market_snapshot('TCS'); m['data_as_of']='2000-01-01'; f=main.research.fundamentals('TCS.NS'); r=planning.readiness(p,None,main.score_capacity,[]);self.assertEqual(planning.assess_stock('TCS','NSE',p,r,m,f,[])['status'],'Limited data')
    self.assertEqual(client.get('/api/suitability/TCS?exchange=NYSE').status_code,422)
    print('Student budget 20000 without monthly surplus; holding flags:',s['recommendation'],'vs',t['recommendation'])
if __name__=='__main__':unittest.main(verbosity=2)
