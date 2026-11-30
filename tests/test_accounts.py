"""Offline local-account migration, isolation, session and persistence tests."""
import os, sys, tempfile, types, sqlite3, unittest
from pathlib import Path
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
# Run independently; all files in a temporary directory, no real student data touched.
tmp=tempfile.TemporaryDirectory()
os.environ['FOLIOIQ_DB']=str(Path(tmp.name)/'investor_intelligence.db')
sys.modules['yfinance']=types.SimpleNamespace(Ticker=lambda *a,**kw:None)
import main
p=dict(age=21,occupation='Student',income_stability='Irregular',monthly_income=5000,monthly_expenses=15000,monthly_savings=0,total_savings=5000,emergency_fund=5000,liabilities=0,investable_capital=20000,liquidity_need='No planned need',risk_tolerance='High',investment_experience='Beginner',primary_goal='Capital appreciation',default_horizon='Long term',external_support_monthly=10000,support_source='Parents / family',dedicated_cash=20000,upcoming_cash_amount=0,affordable_loss=5000,capital_source='Parents / family',support_reliability='Regular')
h=dict(symbol='KOTAKBANK',exchange='NSE',quantity=10,average_price=300,objective='Capital appreciation',horizon_months=12,expected_return=12,thesis='Test thesis')
g=dict(name='Capital growth',target_amount=25000,months=5,available_cash=20000,monthly_contribution=0,assumed_annual_return=12)
# Populate the original workspace as if 1.6 were already used.
main.save_profile(main.ProfileIn(**p))
for symbol in ('KOTAKBANK','SBIN','SUNPHARMA'):main.add_holding(main.HoldingIn(**{**h,'symbol':symbol}))
main.add_watchlist('TCS')
with main.db() as c:
    import json
    c.execute('INSERT INTO investment_goal VALUES(1,?)',(json.dumps(g),))
    c.execute('INSERT INTO assessment_history(generated_at,holding_id,symbol,recommendation,summary) VALUES(?,?,?,?,?)',(date.today().isoformat(),1,'KOTAKBANK','No selected risk flags','Test history'))
old_profile=main.get_profile();old_holdings=main.get_holdings()

class Accounts(unittest.TestCase):
 def test_migration_and_isolation(self):
    c=TestClient(main.app)
    self.assertTrue(c.get('/api/auth/status').json()['first_setup'])
    for path in ('/api/profile','/api/holdings','/api/watchlist','/api/assessment-history','/api/investment-plan','/api/analysis','/api/opportunities','/api/auth/me'):
        self.assertEqual(c.get(path).status_code,401,path)
    self.assertEqual(c.delete('/api/holdings/1').status_code,401)
    r=c.post('/api/auth/register',json={'username':'student','password':'demo-student-123'})
    self.assertEqual(r.status_code,200,r.text);self.assertTrue(r.json()['existing_workspace'])
    student={'Authorization':'Bearer '+r.json()['token']}
    self.assertEqual(c.get('/api/profile',headers=student).json(),old_profile)
    self.assertEqual(c.get('/api/holdings',headers=student).json(),old_holdings)
    self.assertEqual(c.get('/api/watchlist',headers=student).json()[0]['symbol'],'TCS')
    self.assertEqual(c.get('/api/investment-plan',headers=student).json()['goal'],g)
    self.assertEqual(len(c.get('/api/assessment-history',headers=student).json()),1)
    self.assertEqual(c.post('/api/auth/register',json={'username':'STUDENT','password':'demo-student-123'}).status_code,409)
    r=c.post('/api/auth/register',json={'username':'professional','password':'demo-professional-123'})
    self.assertEqual(r.status_code,200,r.text);self.assertFalse(r.json()['existing_workspace'])
    other={'Authorization':'Bearer '+r.json()['token']}
    self.assertIsNone(c.get('/api/profile',headers=other).json());self.assertEqual(c.get('/api/holdings',headers=other).json(),[])
    self.assertEqual(c.get('/api/watchlist',headers=other).json(),[]);self.assertEqual(c.get('/api/assessment-history',headers=other).json(),[])
    self.assertEqual(c.delete('/api/holdings/1',headers=other).status_code,404)
    self.assertEqual(c.put('/api/profile',headers=other,json={**p,'occupation':'Salaried professional','monthly_income':80000}).status_code,200)
    self.assertEqual(c.get('/api/investment-plan',headers=other).json()['goal'],None)
    self.assertEqual(c.post('/api/holdings',headers=other,json={**h,'symbol':'INFY'}).status_code,200)
    self.assertEqual(c.put('/api/investment-goal',headers=other,json={**g,'target_amount':30000}).status_code,200)
    self.assertEqual(c.get('/api/investment-plan',headers=student).json()['goal']['target_amount'],25000)
    # Concurrent requests remain scoped to the correct database.
    with ThreadPoolExecutor(max_workers=6) as pool:
        values=list(pool.map(lambda i:c.get('/api/profile',headers=student if i%2==0 else other).json()['occupation'],range(20)))
    self.assertEqual(values,['Student','Salaried professional']*10)
    self.assertEqual(c.post('/api/auth/logout',headers=student).status_code,200)
    self.assertEqual(c.get('/api/holdings',headers=student).status_code,401)
    self.assertEqual(c.post('/api/auth/login',json={'username':'student','password':'wrong-password'}).status_code,401)
    # New TestClient simulates returning to the application with no browser state.
    with TestClient(main.app) as returned:
        r=returned.post('/api/auth/login',json={'username':'student','password':'demo-student-123'})
        self.assertEqual(r.status_code,200,r.text)
        token={'Authorization':'Bearer '+r.json()['token']}
        self.assertEqual(returned.get('/api/profile',headers=token).json(),old_profile)
        self.assertEqual(returned.get('/api/holdings',headers=token).json(),old_holdings)
    registry=Path(tmp.name)/'investor_intelligence_accounts.sqlite3'
    with sqlite3.connect(registry) as db:
        self.assertNotIn('demo-student-123',str(db.execute('SELECT * FROM users').fetchall()))
        self.assertEqual(db.execute('SELECT COUNT(*) FROM users').fetchone()[0],2)
        db.execute('UPDATE sessions SET expires=0')
    self.assertEqual(c.get('/api/profile',headers=other).status_code,401)
    print('Original student profile, 3 holdings, goal, watchlist and history preserved; new account isolated; logout, login and expiry verified.')
if __name__=='__main__':unittest.main(verbosity=2)
