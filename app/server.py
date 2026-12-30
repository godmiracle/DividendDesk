"""单用户局域网服务，仅提供固定资源与本地 JSON 接口。"""
import base64
import hmac
import json
import ipaddress
import os
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from engine import BASE
from store import Desk, pack

STATIC = {'/':('index.html','text/html'),'/style.css':('style.css','text/css'),
          '/ui.js':('ui.js','application/javascript'),'/mark.svg':('mark.svg','image/svg+xml')}


LOCAL_NETS=tuple(ipaddress.ip_network(net) for net in (
    '10.0.0.0/8','172.16.0.0/12','192.168.0.0/16','127.0.0.0/8','100.64.0.0/10',
    '::1/128','fc00::/7','fe80::/10'
))


def inside_network(host):
    addr=ipaddress.ip_address(host)
    addr=getattr(addr,'ipv4_mapped',None) or addr
    return any(addr in net for net in LOCAL_NETS)


class Handler(BaseHTTPRequestHandler):
    server_version = 'DividendDesk/1.3'
    sys_version = ''

    def setup(self):
        super().setup()
        self.connection.settimeout(20)

    def log_message(self, *args):
        pass

    def send(self,status,data,kind='application/json'):
        body = data if isinstance(data,bytes) else pack(data).encode()
        self.send_response(status)
        self.send_header('Content-Type',kind+'; charset=utf-8')
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Content-Security-Policy',
                         "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if status==401:
            self.send_header('WWW-Authenticate','Basic realm="DividendDesk", charset="UTF-8"')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        if self.command!='HEAD':
            self.wfile.write(body)

    def handle_api(self):
        url=urlsplit(self.path)
        path=url.path
        desk=self.server.desk
        if path=='/healthz' and self.command in ('GET','HEAD'):
            with desk.db() as db:
                db.execute('SELECT 1 FROM kv LIMIT 1').fetchone()
            return self.send(200,{'ok':True})
        if not inside_network(self.client_address[0]):
            return self.send(403,{'error':'仅接受内网请求'})
        if self.server.auth and not hmac.compare_digest(self.headers.get('Authorization','').encode(), self.server.auth):
            return self.send(401,{'error':'需要登录'})
        if self.command in ('GET','HEAD'):
            if path in STATIC:
                file, kind=STATIC[path]
                return self.send(200,(BASE/'static'/file).read_bytes(),kind)
            if path=='/api/state':
                return self.send(200,desk.state(parse_qs(url.query).get('day',[''])[0]))
            if path=='/api/screen':
                params={k:v[0] for k,v in parse_qs(url.query).items() if v}
                return self.send(200,desk.screen_state(params))
            if path=='/api/status':
                with desk.lock:
                    job=desk.job.copy()
                return self.send(200,job)
        elif self.command=='POST':
            if self.headers.get_content_type()!='application/json' or self.headers.get('X-Desk')!='1':
                return self.send(403,{'error':'请从本机页面提交'})
            origin=self.headers.get('Origin')
            if origin and urlsplit(origin).netloc.lower()!=self.headers.get('Host','').lower():
                return self.send(403,{'error':'请求来源与服务地址不符'})
            size=int(self.headers.get('Content-Length','0'))
            if self.headers.get('Transfer-Encoding') or not 0<size<=8192:
                return self.send(413,{'error':'请求大小不正确'})
            obj=json.loads(self.rfile.read(size))
            if path=='/api/refresh':
                return self.send(202,desk.start())
            if path=='/api/screen/scan':
                return self.send(202,desk.start_screen())
            if path=='/api/screen/add':
                return self.send(200,desk.add_screen(obj))
            op=path.removeprefix('/api/')
            if op in ('config','holding','stock','remove','research') and path=='/api/'+op:
                desk.edit(op,obj)
                return self.send(200,{'ok':True})
        return self.send(404,{'error':'没有此资源'})

    def process(self):
        try:
            self.handle_api()
        except (ConnectionError,TimeoutError):
            pass
        except (ValueError,OverflowError) as exc:
            self.send(400,{'error':str(exc)[:120]})
        except Exception as exc:
            print('服务异常',type(exc).__name__,file=sys.stderr,flush=True)
            self.send(500,{'error':'操作未完成，请检查数据目录权限或服务器日志'})

    do_GET=do_HEAD=do_POST=process


def main():
    desk=Desk(Path(os.getenv('DATA_DIR','./data')))
    address=(os.getenv('HOST','127.0.0.1'),int(os.getenv('PORT','8080')))
    server=ThreadingHTTPServer(address,Handler)
    server.desk=desk
    pw=os.getenv('DESK_PASSWORD','')
    server.auth=b'Basic '+base64.b64encode(('desk:'+pw).encode()) if pw else None
    desk.scheduler()
    print(f'拾息 1.3 · {address[0]}:{address[1]} · '+('口令已启用' if pw else '未设口令，仅限可信局域网'),flush=True)
    server.serve_forever()


if __name__=='__main__':
    main()
