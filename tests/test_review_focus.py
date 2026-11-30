from test_holding_intelligence import main,p,professional,h,market
from datetime import date,timedelta
import unittest
class Review(unittest.TestCase):
 def test_categories(self):
    f=main.research.fundamentals('TCS'); m=market('TCS','NSE'); hold={**h,'id':1}
    def focus(profile,holding=hold,quote=m,company=9000,sector=9000):
      return main.analyze_holding(holding,profile,quote,30000,f,company_value=company,sector_value=sector)['insight']['decision_focus']['code']
    self.assertEqual(focus(p),'reduce')
    self.assertEqual(focus(professional),'hold')
    self.assertEqual(focus({**professional,'cash_confirmed':True,'dedicated_cash':2000}),'add')
    self.assertEqual(focus({**p,'upcoming_cash_amount':3000}),'exit')
    self.assertEqual(focus(professional,quote={**m,'data_as_of':(date.today()-timedelta(days=15)).isoformat()}),'review')
    self.assertEqual(focus({**professional,'cash_confirmed':True,'dedicated_cash':0}),'hold')
    self.assertEqual(focus({**professional,'cash_confirmed':True,'dedicated_cash':2000,'affordable_loss':6000}),'hold')
    self.assertEqual(focus(professional,holding={**hold,'purchase_date':(date.today()-timedelta(days=800)).isoformat()}),'exit')
if __name__=='__main__':unittest.main(verbosity=2)
