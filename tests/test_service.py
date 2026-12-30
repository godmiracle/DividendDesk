import http.client
import io
import json
import socket
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'app'))
from engine import DEFAULT
from server import Handler
from store import Desk,align,pack
from test_engine import NOW, row, STOCK


def request(desk, path, payload=None, identity=None, auth=None, source='http://desk'):
    """通过本机 socketpair 检查完整 HTTP 字节流，无需开放端口。"""
    server=SimpleNamespace(desk=desk,auth=auth)
    left,right=socket.socketpair()
    with left,right:
        left.settimeout(8)
        worker=threading.Thread(target=Handler,args=(right,('127.0.0.1',0),server))
        worker.start()
        verb='GET' if payload is None else 'POST'
        body=b'' if payload is None else pack(payload).encode()
        headers=[f'{verb} {path} HTTP/1.1','Host: desk','Connection: close','Origin: '+source,
                 'Content-Type: application/json','X-Desk: 1',f'Content-Length: {len(body)}']
        if identity:
            headers.append('Authorization: '+identity)
        left.sendall(('\r\n'.join(headers)+'\r\n\r\n').encode()+body)
        resp=http.client.HTTPResponse(left)
        resp.begin()
        data=resp.read()
        worker.join(timeout=3)
        if worker.is_alive():
            raise RuntimeError('请求未结束')
        if resp.getheader('Content-Type','').startswith('application/json'):
            data=json.loads(data)
        return resp.status,data


class State(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp=tmp.name
        self.now=NOW
        self.desk=Desk(tmp.name,get=row,now=lambda:self.now)
        self.pool=self.desk.read
        with self.desk.db() as db:
            self.stocks=self.pool(db,'pool')[:10]
            db.execute("UPDATE kv SET v=? WHERE k='pool'",(pack(self.stocks),))

    def sync(self):
        with redirect_stdout(io.StringIO()):
            self.desk.refresh(self.stocks,self.desk.state()['cfg'],self.now)
        return self.desk.state()

    def test_hold_and_edit(self):
        d=self.desk
        self.assertEqual(d.state()['mode'],'reference')
        d.edit('holding',dict(code='600036',qty=300,cost=45.5))
        reopened=Desk(self.tmp)
        self.assertEqual(reopened.state()['hold']['600036']['qty'],300)
        self.assertRaises(ValueError,d.edit,'remove',STOCK)
        d.edit('holding',dict(code='600036',qty=0,cost=0))
        d.edit('remove',STOCK)
        self.assertFalse(d.state()['hold'])
        self.assertNotIn('600036',[r['code'] for r in d.state()['rows']])
        d.edit('stock',STOCK)
        self.assertEqual(len(d.state()['rows']),10)
        for c in ('00700','001','515450','   ','123456','../../'):
            self.assertRaises(ValueError,d.edit,'stock',dict(STOCK,code=c))
        for q in [True,1.2,-5]:
            self.assertRaises(ValueError,d.edit,'holding',dict(STOCK,qty=q,cost=10))

    def test_partial_failure_and_rollback(self):
        s=self.sync()
        self.assertEqual(s['mode'],'live')
        self.assertEqual(s['days'][0]['count'],10)
        failed={p['code'] for p in self.stocks[:2]}
        def partial(p,t):
            if p['code'] in failed:
                raise ValueError('测试数据暂缺')
            return row(p,t)
        self.desk.get=partial
        # 同日更差的结果不得覆盖。
        s=self.sync()
        self.assertFalse(s['logs'][0]['ok'])
        self.assertEqual(s['days'][0]['count'],10)
        self.now+=timedelta(days=1)
        s=self.sync()
        self.assertEqual(s['days'][0]['count'],8)
        self.assertEqual(sum(r['tier']=='missing' for r in s['rows']),2)
        self.assertIsNone(s['prev'])
        self.now+=timedelta(days=1)
        failed.add(self.stocks[2]['code'])
        s=self.sync()
        self.assertFalse(s['logs'][0]['ok'])
        self.assertEqual(s['date'],'2026-12-30')
        self.assertEqual(len(s['days']),2)

    def test_stale_or_mixed_day(self):
        self.sync()
        self.now-=timedelta(days=1)
        self.assertFalse(self.sync()['logs'][0]['ok'])
        l=[row(x,NOW) for x in self.stocks]
        l[0]['asof']='2026-12-24'
        self.assertEqual(align(l)[-1],9)
        self.assertIn('不同步',align(l)[1][0]['error'])

    def test_history_is_immutable_on_reweight(self):
        dt=self.sync()['date']
        self.now+=timedelta(days=1)
        self.assertEqual(self.sync()['prev'],dt)
        self.desk.edit('config',dict(DEFAULT,weights=[0,100,0,0]))
        s=self.desk.state()
        self.assertEqual(s['active']['weights'],[0,100,0,0])
        self.assertIsNone(s['prev'])
        self.assertEqual(self.desk.state(dt)['active'],DEFAULT)
        self.assertRaises(ValueError,self.desk.state,'2000-01-01')
        self.desk.edit('stock',dict(code='601919',name='中远海控',sector='交通运输'))
        self.assertEqual(self.desk.state()['rows'][-1]['tier'],'missing')
        self.assertEqual(len(self.desk.state(dt)['rows']),10)

    def test_during_market(self):
        self.now=self.now.replace(hour=11)
        self.assertRaises(ValueError,self.desk.start)

    def test_http_surface(self):
        d=self.desk
        for path in ['/','/style.css','/ui.js','/mark.svg','/healthz','/api/status']:
            status,body=request(d,path)
            self.assertEqual(status,200)
            self.assertTrue(body)
        self.assertEqual(request(d,'/not-found')[0],404)
        self.assertEqual(request(d,'/api/state')[1]['date'],'2026-12-29')
        self.assertEqual(request(d,'/api/state?day=2026-12-28')[0],400)
        self.assertEqual(request(d,'/api/holding',{'code':'600036','qty':80,'cost':43})[0],200)
        self.assertEqual(request(d,'/api/state')[1]['hold']['600036']['qty'],80)
        self.assertEqual(request(d,'/api/config',dict(DEFAULT,top=-1))[0],400)
        self.assertEqual(request(d,'/api/config',dict(DEFAULT,top=6))[0],200)
        self.assertEqual(request(d,'/api/stock',dict(code='601919',name='中远海控',sector='交通运输'))[0],200)
        self.assertEqual(request(d,'/api/remove',dict(code='601919'))[0],200)
        self.sync()
        self.assertEqual(len(request(d,'/api/state?day=2026-12-29')[1]['rows']),10)

    def test_auth(self):
        self.assertEqual(request(self.desk,'/api/state',auth=b'Basic example')[0],401)
        self.assertEqual(request(self.desk,'/api/state',auth=b'Basic example',identity='Basic example')[0],200)
        self.assertEqual(request(self.desk,'/healthz',auth=b'Basic example')[0],200)
        self.assertEqual(request(self.desk,'/api/config',DEFAULT,source='http://example.org')[0],403)

    def test_background_single_flight(self):
        d=self.desk
        pause=threading.Event()
        stop=threading.Event()
        def slow(p,t):
            pause.wait(timeout=4)
            return row(p,t)
        d.get=slow
        orig=d.refresh
        def run(*args):
            try:
                orig(*args)
            finally:
                stop.set()
        d.refresh=run
        with redirect_stdout(io.StringIO()):
            self.assertEqual(request(d,'/api/refresh',{})[0],202)
            self.assertTrue(d.start()['running'])
            self.assertRaises(ValueError,d.edit,'config',DEFAULT)
            pause.set()
            self.assertTrue(stop.wait(timeout=5))
        self.assertTrue(d.job['result']['ok'])
        self.assertRaises(ValueError,d.start)


if __name__=='__main__':
    unittest.main()
