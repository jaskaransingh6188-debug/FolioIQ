from test_holding_intelligence import client,register,p,h,quotes
import unittest
class CashProfit(unittest.TestCase):
 def test_cash_and_profit(self):
    a,b=register('cashstudent'),register('cashother')
    for headers in (a,b):
        self.assertEqual(client.put('/api/profile',headers=headers,json={**p,'dedicated_cash':20000}).status_code,200)
    r=client.post('/api/holdings?record_purchase=true',headers=a,json={**h,'quantity':100,'average_price':100});self.assertEqual(r.status_code,200,r.text);hid=r.json()['id']
    self.assertEqual(client.get('/api/profile',headers=a).json()['dedicated_cash'],10000)
    g={'name':'Capital growth','target_amount':25000,'months':5,'available_cash':20000,'monthly_contribution':0,'assumed_annual_return':8}
    self.assertEqual(client.put('/api/investment-goal',headers=a,json=g).status_code,200)
    self.assertEqual(client.put('/api/goal-tracking',headers=a,json={'enabled':True,'cash':10000}).status_code,200)
    def progress():return client.get('/api/analysis',headers=a).json()['goal_progress']
    self.assertEqual(progress()['profit'],-1000);self.assertEqual(progress()['progress_pct'],-20)
    # Sale at same quote transfers unrealized loss into realized; combined profit unchanged.
    r=client.post(f'/api/holdings/{hid}/sale',headers=a,json={'quantity':50,'sale_price':90});self.assertEqual(r.status_code,200,r.text)
    self.assertEqual(r.json()['cash'],14500);self.assertEqual(r.json()['realized_pnl'],-500)
    self.assertEqual(progress()['profit'],-1000);self.assertEqual(progress()['unrealized_pnl'],-500)
    self.assertEqual(client.put('/api/investment-cash',headers=a,json={'amount':15000}).status_code,200)
    self.assertEqual(progress()['profit'],-1000)
    r=client.post('/api/holdings?record_purchase=true',headers=a,json={**h,'quantity':1000});self.assertEqual(r.status_code,400,r.text)
    self.assertEqual(client.get('/api/profile',headers=a).json()['dedicated_cash'],15000)
    self.assertEqual(client.post(f'/api/holdings/{hid}/sale',headers=a,json={'quantity':51,'sale_price':90}).status_code,422)
    self.assertEqual(client.post(f'/api/holdings/{hid}/sale',headers=a,json={'quantity':50,'sale_price':110}).status_code,200)
    self.assertEqual(progress()['profit'],0);self.assertEqual(progress()['progress_pct'],0)
    self.assertEqual(client.get('/api/profile',headers=b).json()['dedicated_cash'],20000)
    self.assertEqual(client.get('/api/holdings',headers=b).json(),[])
    # A legacy confirmed amount is manually reconciled; deposit or cash balance changes never count as gains.
    self.assertEqual(client.get('/api/profile',headers=a).json()['dedicated_cash'],20500)
if __name__=='__main__':unittest.main(verbosity=2)
