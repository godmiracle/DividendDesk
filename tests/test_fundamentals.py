import sys
import unittest
from datetime import date
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from fundamentals import analyze, compare
from engine import rank, DEFAULT, features, price_stats
from test_engine import row, FINS, points, DIVS, STOCK, NOW

CUT=date(2026,12,30)
# 合成独立财务示例; 除息数据与官方实际财报不同。
DIV=dict(dps=3,gross=3.5,paid=[])
def fin(period,notice,rev,profit,deduct,cash,**rest):
    r=dict(REPORT_DATE=period,NOTICE_DATE=notice,CURRENCY='CNY',ORG_TYPE='通用',TOTAL_SHARE=100,
           TOTALOPERATEREVE=rev,PARENTNETPROFIT=profit,KCFJCXSYJLR=deduct,NETCASH_OPERATE_PK=cash)
    r.update(rest);return r
RECORDS=[
 fin('2026-09-30','2026-10-27',900,160,140,150),
 fin('2026-06-30','2026-08-27',650,120,110,100),
 fin('2025-12-31','2026-04-29',1300,300,280,380),
 fin('2025-09-30','2025-10-30',1000,200,180,300),
 fin('2025-06-30','2025-08-29',650,120,110,200)]
class OperatingTrend(unittest.TestCase):
    def test_quarter_ytd_ttm_and_cover(self):
        d=analyze(RECORDS,CUT,DIV)
        self.assertEqual(d['period'],'2026-09-30')
        self.assertEqual(d['notice'],'2026-10-27')
        self.assertEqual(d['metrics']['profit']['quarter'],40)
        self.assertAlmostEqual(d['metrics']['profit']['quarter_yoy'],-50)
        self.assertAlmostEqual(d['metrics']['profit']['ytd_yoy'],-20)
        self.assertEqual(d['metrics']['profit']['ttm'],260)
        self.assertAlmostEqual(d['metrics']['cash']['ytd_yoy'],-50)
        self.assertEqual(d['metrics']['cash']['ttm'],230)
        self.assertAlmostEqual(d['earnings_per_share'],2.6)
        self.assertAlmostEqual(d['payout'],3/2.6*100)
        self.assertTrue(any('常规派息超过滚动归母' in x for x in d['flags']))
        self.assertTrue(any('经营现金流' in x for x in d['flags']))
        self.assertEqual(d['status'],'review')
    def test_latest_unpublished_and_duplicate_revision(self):
        future=fin('2026-12-31','2027-04-01',1,1,1,1)
        amendment=dict(RECORDS[0],NOTICE_DATE='2026-12-01',PARENTNETPROFIT=161)
        after=dict(amendment,NOTICE_DATE='2027-01-01',PARENTNETPROFIT=999)
        d=analyze(RECORDS+[future,amendment,after],CUT,DIV)
        self.assertEqual(d['metrics']['profit']['ytd'],161)
        self.assertEqual(d['notice'],'2026-12-01')
    def test_missing_not_zero_and_negative_base(self):
        records=[dict(r) for r in RECORDS]
        records[0]['KCFJCXSYJLR']=None
        records[3]['PARENTNETPROFIT']=-20
        d=analyze(records,CUT,DIV)
        self.assertIsNone(d['metrics']['deduct']['ytd'])
        self.assertIsNone(d['metrics']['deduct']['quarter'])
        self.assertIsNone(d['metrics']['profit']['ytd_yoy'])
        self.assertTrue(any('数据不完整' in f for f in d['flags']))
        self.assertIsNone(compare(10,-1))
        self.assertIsNone(compare(10,0))
        missing=analyze([],CUT,DIV)
        self.assertEqual(missing['status'],'unknown')
        self.assertIsNone(missing['payout'])
    def test_financial_cashflow_display_only(self):
        records=[dict(r,ORG_TYPE='银行',PARENTNETPROFIT=100,KCFJCXSYJLR=100,TOTALOPERATEREVE=1000)
                 for r in RECORDS]
        d=analyze(records,CUT,dict(dps=0,gross=0,paid=[]))
        self.assertFalse(d['ordinary'])
        self.assertAlmostEqual(d['metrics']['cash']['ytd_yoy'],-50)
        self.assertFalse(any('现金流' in x for x in d['flags']))
        self.assertTrue(any('金融' in x for x in d['notes']))
    def test_currency_and_split(self):
        records=[dict(r) for r in RECORDS]
        records[0]['CURRENCY']='USD'
        d=analyze(records,CUT,DIV)
        self.assertIsNone(d['metrics']['revenue']['ytd'])
        self.assertIsNone(d['payout'])
        d=analyze(RECORDS,CUT,dict(DIV,paid=[dict(date='2026-09-01',shares=1)]))
        self.assertIsNone(d['payout'])
        self.assertTrue(any('送转' in n for n in d['notes']))
    def test_q1_and_q4(self):
        all_=RECORDS+[fin('2026-12-31','2027-03-28',1250,280,260,300)]
        d=analyze(all_,date(2027,4,1),DIV)
        self.assertEqual(d['metrics']['profit']['quarter'],120)
        self.assertEqual(d['metrics']['profit']['ttm'],280)
        q1=fin('2026-03-31','2026-04-29',300,60,59,60)
        old=fin('2025-03-31','2025-04-29',300,55,54,59)
        d=analyze([q1,old,RECORDS[2]],date(2026,5,1),DIV)
        self.assertEqual(d['metrics']['profit']['quarter'],60)
        self.assertEqual(d['metrics']['profit']['ttm'],305)
    def test_rank_without_changing_four_factors_and_old_rows(self):
        base=row()
        old=[dict(base,code=str(i),sector=str(i),rate=i+1) for i in range(6)]
        for x in old:x.pop('operating',None)
        current=[dict(x) for x in old]
        current[-1]['operating']=analyze(RECORDS,CUT,DIV)
        a=rank(old,DEFAULT);b=rank(current,DEFAULT)
        self.assertEqual([r['score'] for r in a],[r['score'] for r in b])
        self.assertEqual(a[0]['tier'],'focus');self.assertEqual(b[0]['tier'],'review')
        self.assertTrue(any('经营趋势' in x for x in b[0]['risks']))
        self.assertNotIn('operating',a[0])
