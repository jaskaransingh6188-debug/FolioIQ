"""Offline contract/smoke tests using synthetic provider data; not live-market validation."""
import os,sys,tempfile,types,unittest
from pathlib import Path
import pandas as pd
from fastapi.testclient import TestClient
from datetime import date
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root/'backend'))
tmp=tempfile.TemporaryDirectory();os.environ['FOLIOIQ_DB']=str(Path(tmp.name)/'test.db')
class FakeTicker:
    def __init__(self,t): self.t=t
    def history(self,**kwargs):
        idx=pd.bdate_range(end=date.today(),periods=180)
        closes=[80+i*.1+((i%5)-2)*.25 for i in range(180)]
        return pd.DataFrame({'Open':[c-.3 for c in closes],'High':[c+1 for c in closes],'Low':[c-1 for c in closes],'Close':closes,'Volume':[100000+i for i in range(180)]},index=idx)
    def get_info(self): return {'longName':'Test Company','sector':'Technology','marketCap':100000000,'trailingPE':20,'earningsGrowth':.1,'revenueGrowth':.08,'returnOnEquity':.15,'financialCurrency':'INR'}
sys.modules['yfinance']=types.SimpleNamespace(Ticker=FakeTicker)
import main
main.directory.daily_movers=lambda:{'stocks':[],'movers_as_of':date.today().isoformat(),'movers_error':None}
client=TestClient(main.app)
registration=client.post("/api/auth/register",json={"username":"testuser","password":"test-password-123"})
assert registration.status_code==200,registration.text
client.headers.update({"Authorization":"Bearer "+registration.json()["token"]})
class Smoke(unittest.TestCase):
 def test_workflow(self):
    self.assertEqual(client.get('/api/health').json()['service'],'FolioIQ API')
    self.assertIsNone(client.get('/api/profile').json())
    p={'age':22,'occupation':'Student','income_stability':'Irregular','monthly_income':5000,'monthly_expenses':15000,'monthly_savings':0,'total_savings':5000,'emergency_fund':5000,'liabilities':0,'investable_capital':20000,'liquidity_need':'Within 3 months','risk_tolerance':'Moderate','investment_experience':'Beginner','primary_goal':'Long-term wealth creation','default_horizon':'Long term','external_support_monthly':10000,'support_source':'Parents / family'}
    self.assertEqual(client.put('/api/profile',json=p).status_code,200)
    self.assertEqual(client.get('/api/profile-assessment').json()['monthly_surplus'],0)
    h={'symbol':'TCS','exchange':'NSE','quantity':10,'average_price':100,'objective':'Long-term wealth creation','horizon_months':24,'thesis':'Long-term earnings growth'}
    r=client.post('/api/holdings',json=h);self.assertEqual(r.status_code,200,r.text);id=r.json()['id']
    a=client.get('/api/analysis');self.assertEqual(a.status_code,200,a.text);a=a.json()['analyses'][0];self.assertEqual(a['recommendation'],'Upcoming cash needs');self.assertEqual(a['position_weight_pct'],100)
    self.assertTrue(a['personal_factors']);self.assertTrue(a['thesis_review'])
    p.update({'occupation':'Salaried professional','income_stability':'Fixed','monthly_income':60000,'monthly_expenses':30000,'external_support_monthly':0,'support_source':'No external support','emergency_fund':180000,'total_savings':300000,'risk_tolerance':'High','liquidity_need':'No planned need'})
    self.assertEqual(client.put('/api/profile',json=p).status_code,200)
    b=client.get('/api/analysis').json()['analyses'][0];self.assertNotEqual(a['recommendation'],b['recommendation']);self.assertEqual(a['market_score'],b['market_score'])
    self.assertEqual(client.put(f'/api/holdings/{id}',json={**h,'quantity':20}).json()['quantity'],20)
    scenario=client.post('/api/scenario',json={'holding_id':id,'price_change_pct':-10,'additional_investment':1000,'cash_needed':500}).json();self.assertGreater(scenario['projected_value'],scenario['remaining_after_cash'])
    self.assertEqual(client.get('/api/stock/TCS').status_code,200);self.assertEqual(len(client.get('/api/stock/TCS').json()['bars']),180)
    self.assertEqual(len(client.get('/api/overview').json()['indices']),3)
    self.assertEqual(client.put('/api/watchlist/TCS').json()[0]['symbol'],'TCS');self.assertEqual(client.delete('/api/watchlist/TCS').json(),[])
    self.assertGreaterEqual(len(client.get('/api/assessment-history').json()),2)
    demo=client.get('/api/personalization-demo').json()['cases'];self.assertNotEqual(demo[0]['analysis']['recommendation'],demo[1]['analysis']['recommendation'])
    self.assertEqual(client.delete(f'/api/holdings/{id}').status_code,200)
if __name__=='__main__':unittest.main(verbosity=2)
