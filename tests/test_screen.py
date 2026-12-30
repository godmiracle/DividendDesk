import sys
from pathlib import Path
import unittest
from datetime import date, datetime
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs,urlsplit
from unittest.mock import patch
import json
import sqlite3

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from engine import DEFAULT, reference
from feeds import SH
from screen import batch, calculate, criteria, result_page, reasons
from store import Desk,pack
from test_service import request

DAY=date(2026,12,30)
NOW=datetime(2026,12,30,17,0,tzinfo=SH)
def quote(code='601919',name='示例航运',pe=8,price=20,cap=2e11):
    return dict(SECURITY_CODE=code,SECUCODE=code+('.SH' if code.startswith('6') else '.SZ'),
        SECURITY_NAME_ABBR=name,BOARD_NAME='航运',TOTAL_MARKET_CAP=cap,CLOSE_PRICE=price,PE_TTM=pe,TRADE_DATE='2026-12-30')
def dividend(code='601919',year=2025,cash=10,ex=None):
    return dict(SECURITY_CODE=code,SECUCODE=code+'.SH',REPORT_DATE=f'{year}-12-31',
        EX_DIVIDEND_DATE=ex or f'{year+1}-06-30',NOTICE_DATE=f'{year+1}-05-01',
        ASSIGN_PROGRESS='实施分配',PRETAX_BONUS_RMB=cash,BONUS_IT_RATIO=0,IMPL_PLAN_PROFILE='每10股现金')
def snapshot():
    d=calculate(DAY,[quote(),quote('600001','示例甲',pe=-1),quote('600002','示例乙')],
        [dividend(year=y) for y in [2023,2024,2025]]+[dividend('600001',y) for y in [2023,2024,2025]])
    return dict(day=DAY.isoformat(),at=NOW.isoformat(),rows=d,refs={'000015':{'codes':['601919'],'count':1,'day':'2026-12-29'},
        '000922':{'error':'暂不可用'}},input_count=3,dividend_count=6)

class Screens(unittest.TestCase):
    def test_full_market_semantics(self):
        s=snapshot(); p=result_page(s,[],{})
        self.assertEqual(p['scanned'],3);self.assertEqual(p['eligible'],1)
        self.assertEqual(p['rows'][0]['rate'],5);self.assertEqual(p['rows'][0]['years'],3)
        self.assertEqual(p['rows'][0]['indexes'],['000015'])
        self.assertEqual(p['refs']['000015']['covered'],1)
        p=result_page(s,[],{'q':'600001'})
        self.assertIn('滚动盈利非正或未知',p['rows'][0]['why'])
        p=result_page(s,[],{'q':'600002'})
        self.assertIsNone(p['rows'][0]['rate']);self.assertIn('来源未返回分红记录',p['rows'][0]['why'])
        with self.assertRaises(ValueError):result_page(s,[],{'source':'000922'})
        self.assertEqual(result_page(s,[],{'source':'000015','show':'all'})['total'],1)
        self.assertEqual(result_page(s,[{'code':'601919'}],{})['rows'][0]['selected'],True)

    def test_split_special_and_future(self):
        d=dividend(year=2025,cash=10); d['BONUS_IT_RATIO']=10
        special=dividend(year=2025,cash=100,ex='2026-08-01');special['IMPL_PLAN_PROFILE']='特别分红'
        future=dividend(year=2026,cash=500,ex='2027-06-30');future['NOTICE_DATE']='2026-12-01'
        r=calculate(DAY,[quote()],[dividend(year=2023),dividend(year=2024),d,special,future])[0]
        self.assertEqual(r['dps'],.5);self.assertEqual(r['rate'],2.5);self.assertEqual(r['years'],3)

    def test_duplicate_and_market_scope(self):
        with self.assertRaises(ValueError):calculate(DAY,[quote(),quote()],[])
        self.assertEqual(calculate(DAY,[quote('920001'),quote('689009')],[]),[])

    def test_paging_integrity(self):
        def get(url,label):
            page=int(parse_qs(urlsplit(url).query)['pageNumber'][0])
            return {'result':{'count':3,'pages':2,'data':[{'n':1},{'n':2}] if page==1 else [{'n':3}]}}
        with patch('screen.time.sleep'):
            self.assertEqual(len(batch('x','x','x','x',1,2,lambda s:None,'测试',get)),3)
            def duplicate(url,label):return {'result':{'count':4,'pages':2,'data':[{'n':1},{'n':2}]}}
            with self.assertRaises(ValueError):batch('x','x','x','x',1,2,lambda s:None,'测试',duplicate)
            def partial(url,label):return {'result':{'count':5,'pages':1,'data':[{'n':1}]}}
            with self.assertRaises(ValueError):batch('x','x','x','x',1,2,lambda s:None,'测试',partial)

    def test_invalid_threshold(self):
        for x in ({'rate':'nan'},{'years':'1.5'},{'cap':-1}):
            with self.assertRaises(ValueError):criteria(x)

    def test_migration_addition_preserves_user_data(self):
        with TemporaryDirectory() as tmp:
            f=Path(tmp)/'desk.sqlite3'
            with sqlite3.connect(f) as db:
                db.execute('CREATE TABLE kv(k TEXT PRIMARY KEY,v TEXT NOT NULL)')
                pool=[{k:r[k] for k in ['code','name','sector']} for r in reference()]
                db.executemany('INSERT INTO kv VALUES(?,?)',[('pool',pack(pool)),('cfg',pack(DEFAULT)),('hold',pack({'600036':{'qty':2,'cost':10}}))])
            desk=Desk(tmp,now=lambda:NOW)
            self.assertEqual(desk.screen_state({})['scanned'],0)
            with desk.db() as db:db.execute("UPDATE kv SET v=? WHERE k='screen'",(pack(snapshot()),))
            old=desk.state()
            self.assertEqual(desk.add_screen({'codes':['601919'],'day':DAY.isoformat()})['added'],1)
            self.assertEqual(desk.add_screen({'codes':['601919'],'day':DAY.isoformat()})['added'],0)
            self.assertEqual(desk.state()['hold'],old['hold'])
            self.assertEqual(len(desk.state()['rows']),38)
            with self.assertRaises(ValueError):desk.add_screen({'codes':['600003'],'day':DAY.isoformat()})
            with self.assertRaises(ValueError):desk.add_screen({'codes':['600002'],'day':'2026-12-29'})
            desk.screen_get=lambda now,progress:(_ for _ in ()).throw(ValueError('模拟中途失败'))
            desk.refresh_screen(NOW)
            self.assertEqual(desk.screen_state({})['scanned'],3)
            self.assertIn('模拟中途失败',desk.screen_state({})['job']['error'])
            self.assertEqual(Desk(tmp,now=lambda:NOW).screen_state({})['scanned'],3)

    def test_http_routes_and_guard(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp,now=lambda:NOW,screen_get=lambda now,progress:snapshot())
            self.assertEqual(request(desk,'/api/screen')[1]['scanned'],0)
            self.assertEqual(request(desk,'/api/screen',auth=b'Basic example')[0],401)
            self.assertEqual(request(desk,'/api/screen/scan',{},source='http://other')[0],403)
            desk.refresh_screen(NOW)
            status,data=request(desk,'/api/screen?q=601919')
            self.assertEqual(status,200);self.assertEqual(data['rows'][0]['code'],'601919')
            self.assertEqual(request(desk,'/api/screen/add',{'codes':['601919'],'day':DAY.isoformat()})[1]['added'],1)
            self.assertEqual(request(desk,'/api/screen/add',{'codes':['999999'],'day':DAY.isoformat()})[0],400)
            self.assertEqual(request(desk,'/api/screen?source=000922')[0],400)
            desk.scan_job['running']=True
            self.assertEqual(request(desk,'/api/refresh',{})[0],400)

    def test_reference_retry_only(self):
        with TemporaryDirectory() as tmp:
            desk=Desk(tmp,now=lambda:NOW,index_get=lambda code,anchor:{'codes':['601919','920001'],'count':2,'day':'2026-12-29'})
            snap=snapshot()
            with desk.db() as db:db.execute("UPDATE kv SET v=? WHERE k='screen'",(pack(snap),))
            desk.retry_indexes(snap,['000922'])
            data=desk.screen_state({'source':'000922','show':'all'})
            self.assertEqual(data['refs']['000922']['count'],2)
            self.assertEqual(data['refs']['000922']['covered'],1)
            self.assertEqual(data['rows'][0]['code'],'601919')
            self.assertEqual(data['scanned'],3)
