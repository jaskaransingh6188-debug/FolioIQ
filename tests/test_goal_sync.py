from test_holding_intelligence import main,client,register,p,professional,h,market
import unittest
from datetime import date
class GoalSync(unittest.TestCase):
 def test_update(self):
    a,b=register('syncstudent'),register('syncprofessional')
    original={**h,'objective':'Long-term wealth creation','horizon_months':5,'expected_return':12,'purchase_date':date.today().isoformat()}
    for auth,profile in [(a,p),(b,professional)]:
        self.assertEqual(client.put('/api/profile',headers=auth,json=profile).status_code,200)
        self.assertEqual(client.post('/api/holdings',headers=auth,json=original).status_code,200)
    g={'name':'Capital appreciation','target_amount':25000,'months':12,'available_cash':20000,'monthly_contribution':0,'assumed_annual_return':12}
    self.assertEqual(client.put('/api/investment-goal',headers=a,json=g).status_code,200)
    before=client.get('/api/holdings',headers=a).json()[0]
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':True}).status_code,200)
    self.assertEqual(client.get('/api/holdings',headers=a).json()[0],before)
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':True,'apply_to_holdings':True}).status_code,400)
    self.assertEqual(client.get('/api/holdings',headers=a).json()[0],before)
    self.assertEqual(client.get('/api/holdings',headers=b).json()[0]['horizon_months'],5)
    x=client.get('/api/analysis',headers=a).json()['analyses'][0]['insight']
    self.assertEqual(x['goal_months'],12);self.assertEqual(x['horizon_months'],5)
    self.assertEqual(client.put('/api/investment-goal',headers=a,json={**g,'months':1}).status_code,200)
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':True}).status_code,200)
    y=client.get('/api/analysis',headers=a).json()['analyses'][0]['insight']
    self.assertEqual(y['decision_focus'],x['decision_focus']);self.assertEqual(y['volatility_limit'],x['volatility_limit'])
    self.assertEqual(client.get('/api/holdings',headers=a).json()[0],before)
 def test_short_positive(self):
    m={**market('TCS','NSE'),'volatility_pct':20};f=main.research.fundamentals('TCS')
    x=main.analyze_holding({**h,'id':1,'horizon_months':5},professional,m,40000,f,company_value=9000,sector_value=9000)['insight']
    self.assertEqual(x['decision_focus']['code'],'hold');self.assertIn('short',[f['code'] for f in x['flags']])
if __name__=='__main__':unittest.main(verbosity=2)
