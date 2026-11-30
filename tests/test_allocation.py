"""Synthetic-data tests of adaptive allocation and goal-linked screening."""
import unittest, sys
from pathlib import Path
from datetime import date
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import allocation
from test_planning import main,planning,base,client

quotes=[dict(symbol='A',price=250,volatility=15,return_1y_pct=12,sector_group='IT'),dict(symbol='B',price=500,volatility=20,return_1y_pct=18,sector_group='Healthcare'),dict(symbol='C',price=800,volatility=30,return_1y_pct=28,sector_group='Energy')]
def scenario(**kw):return allocation.Scenario(**{'budget':20000,'stocks':quotes,**kw})
class AdaptiveTests(unittest.TestCase):
 def test_profiles(self):
    p={'primary_goal':'Capital appreciation'}
    out=[allocation.calculate(scenario(),{'effective':x,'horizon_months':60,'budget':20000,'affordable_loss':5000},p) for x in (20,55,80)]
    for a in out:
        self.assertAlmostEqual(a['invested']+a['cash'],20000,places=2)
        self.assertTrue(all(isinstance(x['quantity'],int) for x in a['rows']))
        self.assertEqual(a['company_count'],3)
    self.assertLess(out[0]['rows'][2]['target_weight'],out[1]['rows'][2]['target_weight'])
    self.assertLess(out[1]['rows'][2]['target_weight'],out[2]['rows'][2]['target_weight'])
    self.assertEqual(out[2]['style'],'Performance-focused')
    self.assertGreater(out[2]['rows'][2]['target_weight'],out[2]['rows'][0]['target_weight'])
    print('C weights by risk:',[x['rows'][2]['target_weight'] for x in out])
 def test_edge_cases(self):
    p={'primary_goal':'Capital preservation'}; r={'effective':80,'horizon_months':5,'budget':20000,'affordable_loss':500}
    a=allocation.calculate(scenario(),r,p); self.assertEqual(a['alpha'],1);self.assertIn('A 20% fall exceeds your stated loss limit.',a['notes'])
    for b in (0,None,1000):
        with self.assertRaises(ValueError): allocation.calculate(scenario(),{**r,'budget':b},p)
    with self.assertRaises(ValueError): allocation.calculate(scenario(stocks=[quotes[0],quotes[0]]),r,p)
    with self.assertRaises(ValueError): allocation.calculate(scenario(stocks=[{**quotes[0],'volatility':None}]),r,p)
    a=allocation.calculate(scenario(stocks=[{**quotes[0],'price':50000}],method='equal'),r,p);self.assertEqual(a['cash'],20000);self.assertEqual(a['company_count'],0)
    a=allocation.calculate(scenario(stocks=[{**quotes[0],'price':0.011}],method='equal'),r,p);self.assertLessEqual(a['invested'],20000)
    a=allocation.calculate(scenario(stocks=[{**quotes[0],'return_1y_pct':None}],method='adaptive'),r,p);self.assertIn('Missing historical returns use a neutral performance factor.',a['notes'])
 def test_professions_and_goal(self):
    # All supported professions share a financial-data based engine; risk is not set by job name.
    for occupation in ['Student','Salaried professional','Freelancer','Business owner','Self-employed','Homemaker','Retired','Other']:
        for tolerance in ['Low','Moderate','High']:
            profile={**base,'occupation':occupation,'risk_tolerance':tolerance,'affordable_loss':5000}
            r=planning.readiness(profile,None,main.score_capacity,[])
            a=allocation.calculate(scenario(),r,profile)
            self.assertEqual(a['budget'],20000)
    worker={**base,'occupation':'Salaried professional','income_stability':'Fixed','monthly_income':80000,'monthly_expenses':30000,'external_support_monthly':0,'support_source':'No external support','emergency_fund':200000,'total_savings':350000,'risk_tolerance':'High','liquidity_need':'No planned need','affordable_loss':5000}
    self.assertEqual(client.put('/api/profile',json=worker).status_code,200)
    g={'name':'Growth','target_amount':25000,'months':5,'available_cash':20000,'monthly_contribution':0,'assumed_annual_return':12}
    self.assertEqual(client.put('/api/investment-goal',json=g).status_code,200)
    plan=client.get('/api/investment-plan').json();self.assertEqual(plan['goal']['assumed_annual_return'],12);self.assertEqual(plan['readiness']['horizon_months'],5);self.assertEqual(plan['readiness']['volatility_limit'],40)
    res=client.post('/api/allocation-scenario',json=scenario().model_dump());self.assertEqual(res.status_code,200,res.text);a=res.json();self.assertEqual(a['goal_projection']['target'],25000);self.assertEqual(a['goal_projection']['rate'],12);self.assertEqual(a['style'],'Balanced (short timeframe)')
    self.assertEqual(client.put('/api/investment-goal',json={**g,'months':60}).status_code,200);self.assertEqual(client.get('/api/investment-plan').json()['readiness']['volatility_limit'],50)
    self.assertEqual(client.put('/api/profile',json={**worker,'capital_source':'Borrowed money'}).status_code,200);self.assertEqual(client.post('/api/allocation-scenario',json=scenario().model_dump()).status_code,422)
if __name__=='__main__':unittest.main(verbosity=2)
