"""仅用标准库构建独立 Compose 和离线预览。"""
import base64
import hashlib
import io
import json
from pathlib import Path
import sys
import textwrap
import zipfile

ROOT=Path(__file__).resolve().parents[1]
APP=ROOT/'app'
FILES=['engine.py','fundamentals.py','quality.py','assessment.py','feeds.py','store.py','server.py','screen.py','reference.csv','static/index.html','static/ui.js','static/style.css','static/mark.svg']

def app_bytes():
    target=io.BytesIO()
    with zipfile.ZipFile(target,'w') as z:
        for file in FILES:
            item=zipfile.ZipInfo(file,date_time=(2026,12,29,0,0,0))
            item.external_attr=0o644<<16
            z.writestr(item,(APP/file).read_bytes(),compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
    return target.getvalue()


def compose():
    raw=app_bytes()
    armoured=textwrap.indent('\n'.join(textwrap.wrap(base64.b64encode(raw).decode(),100)),'        ')
    digest=hashlib.sha256(raw).hexdigest()
    return '''# 拾息 1.4.1 · 绿联 Docker「项目」直接导入本文件即可，无需 build、pip 或配套代码挂载。
# 可修改端口左侧 18686。持久化目录相对于本项目目录，更新时保留 data。
# 仅限可信内网使用。口令默认为空，设置后用户名为 desk。
# 内嵌压缩包是 app/ 源码。可运行 tools/package.py 重新生成，未包含用户数据。
services:
  dividend-desk:
    image: python:3.13-slim
    restart: unless-stopped
    ports:
      - "18686:8080"
    volumes:
      - "./data:/data"
    environment:
      HOST: "0.0.0.0"
      PORT: "8080"
      DATA_DIR: "/data"
      AUTO_SYNC: "1"
      SYNC_AT: "16:15"
      DESK_PASSWORD: ""
      PYTHONDONTWRITEBYTECODE: "1"
      PYTHONUNBUFFERED: "1"
    read_only: true
    tmpfs:
      - /tmp:rw,nosuid,nodev,noexec,size=16m,mode=1777
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    pids_limit: 96
    healthcheck:
      test: ["CMD", "python", "-B", "-c", "import urllib.request as u;u.urlopen('http://127.0.0.1:8080/healthz',timeout=4).read()"]
      interval: 45s
      timeout: 8s
      retries: 3
      start_period: 15s
    logging:
      driver: json-file
      options:
        max-size: "5m"
        max-file: "3"
    command:
      - python
      - -B
      - -c
      - |
        import base64, hashlib, io, os, sys, tempfile, zipfile
        os.umask(0o077)
        payload=base64.b64decode("""
'''+armoured+'''
        """)
        if hashlib.sha256(payload).hexdigest() != "'''+digest+'''":
            raise SystemExit("Incomplete application package")
        root=tempfile.mkdtemp(prefix="desk-",dir="/tmp")
        with zipfile.ZipFile(io.BytesIO(payload)) as z:
            z.extractall(root)
        os.execv(sys.executable,[sys.executable,"-B",root+"/server.py"])
'''


def preview():
    sys.path.insert(0,str(APP))
    from engine import DEFAULT, REF_DATE, reference
    state=dict(mode='reference',date=REF_DATE,at=None,days=[],historic=False,prev=None,cfg=DEFAULT,
               active=dict(DEFAULT,weights=[50,20,20,10]),hold={},rows=reference(),
               job=dict(running=False,done=0,total=0),logs=[],now=REF_DATE+'T16:00:00+08:00',auto=False,schedule='16:15')
    html=(APP/'static/index.html').read_text(encoding='utf8')
    css=(APP/'static/style.css').read_text(encoding='utf8')
    js=(APP/'static/ui.js').read_text(encoding='utf8')
    mark=base64.b64encode((APP/'static/mark.svg').read_bytes()).decode()
    return (html.replace('/mark.svg','data:image/svg+xml;base64,'+mark)
            .replace('<link rel="stylesheet" href="/style.css">','<style>'+css+'</style>')
            .replace('<script src="/ui.js"></script>','<script>window.DeskPreview='+json.dumps(state,ensure_ascii=False).replace('<',r'\u003c')+';\n'+js+'</script>'))


if __name__=='__main__':
    (ROOT/'compose.yaml').write_text(compose(),encoding='utf8')
    (ROOT/'preview.html').write_text(preview(),encoding='utf8')
    print('Generated compose.yaml and preview.html')
