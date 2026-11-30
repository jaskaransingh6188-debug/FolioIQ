"""Offline regression tests for compact opportunity explorer. Synthetic prices only."""
import unittest
from datetime import date
from unittest.mock import patch
from test_planning import client,base,main,planning,directory

class Opportunities(unittest.TestCase):
 def test_sector_and_profile_filters(self):
    def snapshot(sym,ex='NSE'):
        return {'ticker':sym+'.NS','price':100,'ema20':95,'ema50':90,'macd_bullish':True,'rsi14':55,'volatility_pct':32 if sym=='TCS' else 20,'drawdown_6m_pct':-12,'data_as_of':date.today().isoformat(),'return_1y_pct':12.5}
    def fundamentals(ticker):
        return {'longName':ticker,'sector':'Technology','trailingEps':5,'returnOnEquity':.15,'revenueGrowth':.1,'earningsGrowth':.08,'trailingPE':20,'available':True}
    student={**base,'dedicated_cash':20000,'affordable_loss':5000}
    worker={**student,'occupation':'Salaried professional','income_stability':'Fixed','monthly_income':80000,'monthly_expenses':30000,'external_support_monthly':0,'support_source':'No external support','emergency_fund':200000,'total_savings':350000,'risk_tolerance':'High','liquidity_need':'No planned need'}
    # Replace the closure's market adapter via the existing history/fundamentals functions instead
    # of touching application routes. Directly call a newly registered test router with fake snapshot.
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    a=FastAPI(); current=[student]
    with patch.object(main.research,'fundamentals',side_effect=fundamentals):
        planning.register(a,main.db,lambda:current[0],lambda:[],main.score_capacity,snapshot,main.research,directory)
        c=TestClient(a)
        s=c.get('/api/opportunities',params={'sectors':'IT'}).json()
        self.assertEqual(s['sample_count'],12); self.assertEqual(s['budget'],20000);self.assertEqual(s['volatility_limit'],25)
        self.assertEqual(len(s['results']),11);self.assertNotIn('TCS',[x['symbol'] for x in s['results']]);self.assertTrue(all(x['sector_group']=='IT' for x in s['results']))
        self.assertEqual(s['results'][0]['return_1y_pct'],12.5); self.assertNotIn('personal',s['results'][0]); self.assertNotIn('fit_score',s['results'][0])
        current[0]=worker
        w=c.get('/api/opportunities',params={'sectors':'IT'}).json();self.assertEqual(len(w['results']),12);self.assertIn('TCS',[x['symbol'] for x in w['results']])
        current[0]=student
        relaxed=c.get('/api/opportunities',params={'sectors':'IT','profile_risk':False}).json();self.assertEqual(len(relaxed['results']),12)
        self.assertEqual(c.get('/api/opportunities',params={'sectors':'not-a-sector'}).status_code,422)
        self.assertGreater(c.get('/api/opportunities').json()['sample_count'],12)
        self.assertEqual(c.get('/api/opportunities',params={'sectors':'Healthcare'}).json()['results'],[])
        print('Sector filters, risk range, dedicated budget, compact results and broad sample passed.')
if __name__=='__main__':unittest.main(verbosity=2)
