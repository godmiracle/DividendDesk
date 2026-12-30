"""稳健红利评分回归，合成样本不冒充股票实际数据。"""
import sys
from pathlib import Path
from datetime import date
import unittest
from copy import deepcopy

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from assessment import apply,base,inputs,scale
from test_quality import F,C,D,M,O,S,full
from quality import build
from test_engine import row
from engine import rank,DEFAULT

def sample(code='601919',sector='航运',kind='通用'):
    r=row()
    r.update(code=code,name='合成样本',sector=sector,asof=M['asof'],annual=[dict(dps=1,roe=12)]*3,rate=4,payout=45,sigma=15,dd=-10)
    fin=[dict(x,ORG_TYPE=kind,NEWCAPITALADER=18,NONPERLOAN=1.2,BLDKBBL=200,INTEREST_DEBT_RATIO=48) for x in F]
    fin.append(dict(fin[-1],REPORT_DATE='2026-09-30',NOTICE_DATE='2026-10-30'))
    r['quality_check']=build(dict(S,sector=sector),M,D,fin,12,dict(dps=1),O,C)
    return r

class Steady(unittest.TestCase):
    def test_bank_and_sector(self):
        r=sample(sector='银行',kind='银行')
        a=apply([r])[0]['assessment']
        self.assertEqual(a['kind'],'bank')
        self.assertEqual(a['coverage'],100)
        self.assertIsNotNone(a['score'])
        self.assertEqual([x['label'] for x in a['factors']['fundamentals']['items']][2:],['总资本充足率','不良贷款率','拨备覆盖率'])
        self.assertEqual(r['quality_check']['metrics'][2]['state'],'manual')
    def test_utility_cycle_and_exceptions(self):
        for sector,kind,label in [('电力','utility','有息负债率'),('煤炭','cyclical','资产负债率'),('家电','ordinary','资产负债率')]:
            r=sample(sector=sector);a=apply([r])[0]['assessment']
            self.assertEqual(a['kind'],kind)
            self.assertEqual(a['factors']['fundamentals']['items'][2]['label'],label)
            self.assertEqual(a['coverage'],100)
        r=sample(sector='保险',kind='保险')
        a=apply([r])[0]['assessment']
        self.assertIsNone(a['score']);self.assertEqual(a['coverage'],75)
    def test_missing_and_old(self):
        r=sample(sector='银行',kind='银行')
        r['quality_check']['assessment_inputs']['capital']=None
        a=apply([r])[0]['assessment']
        self.assertIsNone(a['score']);self.assertEqual(a['coverage'],75)
        r['quality_check'].pop('assessment_inputs')
        self.assertNotIn('assessment',apply([r])[0])
        r=sample();r['sector']='未同步的行业'
        self.assertNotIn('assessment',apply([r])[0])
    def test_comparison_and_original_ranking(self):
        rows=[sample(str(601390+i),sector='银行',kind='银行') for i in range(5)]
        for i,r in enumerate(rows):r['rate']=i+1
        before=rank(deepcopy(rows),DEFAULT)
        no=[dict(r,quality_check={}) for r in rows]
        after=rank(no,DEFAULT)
        self.assertEqual([(r['score'],r['tier']) for r in before],[(r['score'],r['tier']) for r in after])
        f=before[0]['assessment']['factors']['valuation'];self.assertEqual(f['peers'],5);self.assertIsNotNone(f['percentile'])
        only=apply([deepcopy(rows[0])])[0]['assessment']['factors']['valuation']
        self.assertIsNone(only['percentile']);self.assertEqual(only['score'],only['absolute'])
    def test_risk_not_erased_and_negative_prices(self):
        r=sample();r['risks']=['原风险'];r['payout']=120
        a=apply([r])[0]['assessment']
        self.assertIn('原风险',a['review']);self.assertIn('派息率超过100%',a['review'])
        r['sigma']=None;self.assertIsNone(apply([r])[0]['assessment']['score'])
        self.assertEqual(scale(30,30,8),0)
