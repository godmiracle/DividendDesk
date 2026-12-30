import sys
from pathlib import Path
from datetime import date
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from quality import build,cashflow_history,validate_research,QUAL_KEYS
from fundamentals import reports_asof
from store import Desk,pack
from engine import DEFAULT,reference,rank
from test_engine import row, FINS, NOW,STOCK,points,DIVS
from engine import price_stats
from feeds import collect
from test_service import request

CUT=date(2026,12,30)
# 合成年度财务样本，金额只是用于断言，非真实证券财报。
def annual(y,cfo=300,capex=100,**kw):
    return dict(REPORT_DATE=f'{y}-12-31',NOTICE_DATE=f'{y+1}-03-31',REPORT_TYPE_CODE='001',
                DATE_TYPE_CODE='001',NETCASH_OPERATE=cfo,CONSTRUCT_LONG_ASSET=capex,**kw)
def fin(y,cfo=300,**rest):
    return dict(REPORT_DATE=f'{y}-12-31',NOTICE_DATE=f'{y+1}-03-31',CURRENCY='CNY',ORG_TYPE='通用',
        NETCASH_OPERATE_PK=cfo,PARENTNETPROFIT=100+(y-2020)*10,TOTAL_SHARE=100,ZCFZL=39,**rest)
def div(y,cash=10,shares=100,**rest):
    return dict(EX_DIVIDEND_DATE=f'{y}-06-01',REPORT_DATE=f'{y-1}-12-31',PRETAX_BONUS_RMB=cash,
                TOTAL_SHARES=shares,ASSIGN_PROGRESS='实施分配',**rest)
F=[fin(y) for y in range(2020,2026)]
C=[annual(y) for y in range(2021,2026)]
D=[div(y) for y in range(2021,2026)]
M=dict(asof='2026-12-30',close=20)
O=dict(period='2025-12-31',earnings_per_share=2)
S=dict(code='601919',name='示例航运',sector='航运')
def full(**kwargs):
    return build(S,M,D,F,15.0,dict(dps=1),O,C,**kwargs)
def manual(growth=5):
    return dict(code='600036',judgments={k:dict(status='pass',note='合成研究依据') for k in QUAL_KEYS},
                growth=growth,growth_note='假设供测试')
class Quality(unittest.TestCase):
    def test_all_quantitative_pass_and_growth(self):
        q=full()
        self.assertEqual([m['state'] for m in q['metrics']],['pass']*5)
        self.assertEqual(len(q['cashflow']),5)
        self.assertEqual(q['cashflow'][-1]['fcf'],200)
        self.assertEqual(q['cashflow'][-1]['dividend_est'],100)
        self.assertEqual(q['cashflow'][-1]['coverage'],2)
        self.assertAlmostEqual(q['history5'],100*((150/100)**.2-1))
    def test_dividend_coverage_and_missing(self):
        c=[annual(2025,cfo=300,capex=250) if x['REPORT_DATE'].startswith('2025') else x for x in C]
        a=cashflow_history(c,reports_asof(F,CUT),D,2025,CUT)
        self.assertEqual(a[-1]['state'],'fail')
        a=cashflow_history(C,reports_asof(F,CUT),D[:-1],2025,CUT)
        self.assertIsNone(a[-1]['dividend_est']);self.assertEqual(a[-1]['state'],'unknown')
        a=cashflow_history(C,reports_asof(F,CUT),D+[div(2025,shares=200)],2025,CUT)
        self.assertEqual(a[-1]['state'],'unknown')
        a=cashflow_history(C,reports_asof(F,CUT),D+[div(2025)],2025,CUT)
        self.assertEqual(a[-1]['dividend_est'],100)
    def test_cashflow_not_profit_or_missing_capex(self):
        c=[dict(x,CONSTRUCT_LONG_ASSET=None) for x in C]
        a=cashflow_history(c,reports_asof(F,CUT),D,2025,CUT)
        self.assertIsNone(a[-1]['fcf'])
        c=[dict(x,NETCASH_OPERATE=500) for x in C]
        a=cashflow_history(c,reports_asof(F,CUT),D,2025,CUT)
        self.assertIsNone(a[-1]['fcf'])
        q=build(S,M,D,F,15,dict(dps=1),O,[],cash_error='现金流源不可用')
        self.assertEqual(q['metrics'][-1]['state'],'unknown')
        self.assertIn('不可用',q['metrics'][-1]['note'])
    def test_industry_and_debt_exception(self):
        bank=[dict(x,ORG_TYPE='银行',ZCFZL=90) for x in F]
        q=build(S,M,D,bank,15,dict(dps=1),O,C)
        self.assertEqual(q['metrics'][2]['state'],'manual')
        self.assertEqual(q['metrics'][-1]['state'],'manual')
        self.assertEqual(q['cashflow'],[])
        utility=build(dict(S,sector='电力'),M,D,F,15,dict(dps=1),O,C)
        self.assertEqual(utility['metrics'][2]['state'],'manual')
        bad=build(S,M,D,[dict(x,ZCFZL=110) for x in F],15,dict(dps=1),O,C)
        self.assertEqual(bad['metrics'][2]['state'],'fail')
    def test_growth_negative_base_and_pe(self):
        q=build(S,M,D,[dict(x,PARENTNETPROFIT=-1) if x['REPORT_DATE'].startswith('2020') else x for x in F],
                15,dict(dps=1),dict(O,earnings_per_share=-1),C)
        self.assertIsNone(q['history5']);self.assertEqual(q['metrics'][1]['state'],'fail')
        self.assertIsNone(q['metrics'][1]['value'])
    def test_manual_validation_and_migration(self):
        good=manual();self.assertEqual(validate_research(good)['growth'],5)
        bad=manual();bad['judgments']['industry']['note']=''
        with self.assertRaises(ValueError):validate_research(bad)
        for invalid in ('nan',101,True):
            with self.assertRaises(ValueError):validate_research(manual(invalid))
        blank=manual(None);blank['growth_note']=''
        self.assertIsNone(validate_research(blank)['growth'])
        with TemporaryDirectory() as tmp:
            dbpath=Path(tmp)/'desk.sqlite3'
            p=[{k:r[k] for k in ['code','name','sector']} for r in reference()]
            with sqlite3.connect(dbpath) as db:
                db.execute('CREATE TABLE kv(k TEXT PRIMARY KEY,v TEXT NOT NULL)')
                db.executemany('INSERT INTO kv VALUES(?,?)',[('pool',pack(p)),('cfg',pack(DEFAULT)),('hold',pack({'600036':{'qty':3,'cost':1}}))])
            d=Desk(tmp,now=lambda:NOW)
            self.assertEqual(d.state()['research'],{})
            self.assertEqual(request(d,'/api/research',good,auth=b'Basic x')[0],401)
            self.assertEqual(request(d,'/api/research',good,source='https://elsewhere')[0],403)
            self.assertEqual(request(d,'/api/research',good)[0],200)
            r=Desk(tmp,now=lambda:NOW).state()
            self.assertEqual(r['research']['600036']['growth'],5)
            self.assertEqual(r['hold']['600036']['qty'],3)
            self.assertEqual(len(r['rows']),37)
            good['code']='999999';self.assertEqual(request(d,'/api/research',good)[0],400)
    def test_original_rank_not_changed_by_quality(self):
        base=row()
        r=[dict(base,code=str(i),sector=str(i),rate=i+1) for i in range(6)]
        baseline=[{k:v for k,v in x.items() if k!='quality_check'} for x in r]
        r[-1]['quality_check']=dict(metrics=[dict(state='fail')])
        a,b=rank(baseline,DEFAULT),rank(r,DEFAULT)
        self.assertEqual([(x['score'],x['tier']) for x in a],[(x['score'],x['tier']) for x in b])

    def test_optional_cash_source_failure_does_not_block(self):
        ordinary=[dict(x,ORG_TYPE='通用') for x in FINS]
        with patch('feeds.kline',return_value=(price_stats(points()),True,'示例')),patch('feeds.report',side_effect=[DIVS,ordinary]),patch('feeds.cash_reports',side_effect=ValueError('模拟超时')),patch('feeds.time.sleep'):
            answer=collect(STOCK,NOW)
        self.assertAlmostEqual(answer['dps'],2.016)
        m=answer['quality_check']['metrics'][-1]
        self.assertEqual(m['state'],'unknown')
        self.assertIn('模拟超时',m['note'])
