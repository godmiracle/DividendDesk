"""单容器、单写入进程。仅发布同日且通过完整性校验的截面。"""
import json
import math
import os
import re
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path

from engine import CODE, DEFAULT, REF_DATE, rank, reference, settings
from feeds import clock, collect
from screen import collect_screen, result_page, criteria, index_snapshot, INDEXES
from quality import validate_research
from engine import day


def pack(x):
    return json.dumps(x, ensure_ascii=False, separators=(',',':'),allow_nan=False)


def mini(x):
    return {k:x[k] for k in ['code','name','sector']}


def stock_input(obj):
    item = {}
    for key in ('code','name','sector'):
        v = obj.get(key)
        if (not isinstance(v,str) or not v.strip() or len(v.strip())>20
                or re.search(r'[\x00-\x1f<>]',v) or v.strip()[0] in '=+-@'):
            raise ValueError('请填写有效的代码、名称和行业')
        item[key] = v.strip()
    if not CODE.fullmatch(item['code']):
        raise ValueError('目前仅支持沪深 A 股的六位代码')
    return item


def align(rows, failures=None):
    valid = [r for r in rows if not r.get('error')]
    if not valid:
        raise ValueError('没有有效标的')
    anchor = max(r['asof'] for r in valid)
    matches = [r if r.get('error') or r['asof']==anchor else dict(mini(r),error='行情不同步 · '+r['asof']) for r in rows]
    if failures is not None:
        failures.update({r['code']:r['error'] for r in matches if r.get('error')})
    ok = sum(not r.get('error') for r in matches)
    if ok*5 < len(rows)*4:
        raise ValueError('同日有效数据不足 80%')
    return anchor, matches, ok


def is_due(now, target, last, previous, tries):
    """首次或错过交易日时补采一次，收盘任务失败后等待半小时。"""
    day = now.date()
    hm = now.strftime('%H:%M')
    weekday = now.weekday() < 5
    if weekday and '09:15' <= hm < '15:10':
        return False
    ran = last is not None and last[:10] == day.isoformat()
    if not previous and not ran:
        return True
    if weekday and hm >= target:
        if tries >= 3 or (previous and previous >= day.isoformat()):
            return False
        return not ran or last[11:16] < target or (now-datetime.fromisoformat(last)).total_seconds() >= 1800
    # 周末和盘前仅对确实错过的最近工作日补一次，避免凌晨重复覆盖同一份截面。
    wanted = day - timedelta(days=1)
    while wanted.weekday() >= 5:
        wanted -= timedelta(days=1)
    if ran or not previous or previous >= wanted.isoformat():
        return False
    return last is None or last[:10] < wanted.isoformat() or (last[:10] == wanted.isoformat() and last[11:16] < target)


class Desk:
    def __init__(self, folder, get=collect, now=clock, screen_get=collect_screen, index_get=index_snapshot):
        self.file = Path(folder)/'desk.sqlite3'
        self.file.parent.mkdir(parents=True,exist_ok=True)
        self.get, self.now = get, now
        self.screen_get = screen_get
        self.index_get = index_get
        self.scan_job = dict(running=False,stage="",error=None)
        self.scan_start = 0
        self.lock = threading.RLock()
        self.job = dict(running=False,done=0,total=0,stamp=time.time_ns()//1000000)
        self.last_start = 0
        with self.db() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS snapshot (d TEXT PRIMARY KEY, n INTEGER NOT NULL, at TEXT, cfg TEXT, rows TEXT);
            CREATE TABLE IF NOT EXISTS log (id INTEGER PRIMARY KEY, at TEXT, info TEXT);
            """)
            for k,v in [('pool', [mini(r) for r in reference()]), ('cfg',DEFAULT), ('hold',{}), ('screen',None), ('research',{})]:
                db.execute('INSERT OR IGNORE INTO kv VALUES(?,?)',(k,pack(v)))

    @contextmanager
    def db(self):
        c = sqlite3.connect(self.file, timeout=10)
        try:
            with c:
                yield c
        finally:
            c.close()

    @staticmethod
    def read(db, key):
        return json.loads(db.execute('SELECT v FROM kv WHERE k=?',(key,)).fetchone()[0])

    def edit(self, action, obj):
        if not isinstance(obj,dict):
            raise ValueError('数据格式不正确')
        with self.lock, self.db() as db:
            if self.job['running'] and action not in ('holding','research'):
                raise ValueError('正在同步，请完成后再调整候选池或规则')
            pool, hold = self.read(db,'pool'), self.read(db,'hold')
            code = obj.get('code','')
            if action == 'config':
                key,value = 'cfg', settings(obj)
            elif action == 'stock':
                item = stock_input(obj)
                key,value = 'pool', [s for s in pool if s['code']!=item['code']]+[item]
                if len(value)>100:
                    raise ValueError('最多支持 100 只股票')
            elif not isinstance(code,str) or code not in [s['code'] for s in pool]:
                raise ValueError('股票不在候选池中')
            elif action == 'research':
                research=self.read(db,'research')
                entry=validate_research(obj)
                if code not in research and len(research)>=500:raise ValueError('研究记录最多500只股票')
                entry['updated']=self.now().isoformat(timespec='seconds')
                research[code]=entry
                key,value='research',research
            elif action == 'holding':
                qty, cost = obj.get('qty'), obj.get('cost')
                if (type(qty)!=int or not 0<=qty<=100000000 or type(cost) not in (int,float)
                        or not 0<=cost<=1000000 or not math.isfinite(cost)):
                    raise ValueError('持股数应为非负整数，成本应为有效非负金额')
                if qty:
                    hold[code] = dict(qty=qty,cost=round(cost,4))
                else:
                    hold.pop(code,None)
                key,value = 'hold',hold
            elif action == 'remove':
                if code in hold or len(pool)<2:
                    raise ValueError('请先移除持仓，且候选池至少保留一只')
                key,value = 'pool',[s for s in pool if s['code']!=code]
            else:
                raise ValueError('请求无效')
            db.execute('UPDATE kv SET v=? WHERE k=?',(pack(value),key))
            self.job['stamp']=time.time_ns()//1000000

    def state(self, when=''):
        with self.lock, self.db() as db:
            pool,cfg,hold = [self.read(db,k) for k in ('pool','cfg','hold')]
            history = [dict(day=d,count=n,at=a) for d,n,a in db.execute('SELECT d,n,at FROM snapshot ORDER BY d DESC')]
            logs = [dict(at=a,**json.loads(t)) for a,t in db.execute('SELECT at,info FROM log ORDER BY id DESC LIMIT 12')]
            then = when or (history[0]['day'] if history else '')
            snap = db.execute('SELECT d,at,cfg,rows FROM snapshot WHERE d=?',(then,)).fetchone()
            if when and not snap:
                raise ValueError('未找到该日的本地截面')
            prev, prev_day = {},None
            if snap:
                dt,at,prefs,stored = snap
                cached = json.loads(stored)
                active = json.loads(prefs) if when else cfg
                if when:
                    rows = cached
                else:
                    lookup = {r['code']:r for r in cached}
                    current = [dict(lookup.get(s['code'],{'error':'新增标的，等待同步'}),**s) for s in pool]
                    rows = rank(current,active)
                before = db.execute('SELECT d,cfg,rows FROM snapshot WHERE d<? ORDER BY d DESC LIMIT 1',(dt,)).fetchone()
                if before:
                    older = json.loads(before[2])
                    keys = lambda data: {(r['code'],r['sector']) for r in data if r.get('rank')}
                    if json.loads(before[1])==active and keys(older)==keys(rows):
                        prev_day = before[0]
                        prev = {r['code']:r['rank'] for r in older if r.get('rank')}
            else:
                dt,at = REF_DATE, None
                active = dict(DEFAULT, weights=[50,20,20,10])
                ref = {x['code']:x for x in reference()}
                rows = [dict(ref.get(s['code'], dict(error='等待同步',tier='missing',risks=['等待同步'])),**s) for s in pool]
            for r in rows:
                if r['code'] in prev and r.get('rank'):
                    r['move'] = prev[r['code']]-r['rank']
            return dict(mode='live' if snap else 'reference', date=dt, at=at,
                        days=history, historic=bool(when), prev=prev_day, cfg=cfg,
                        active=active, hold=hold if not when else {}, rows=rows,
                        research={k:v for k,v in self.read(db,'research').items() if k in {x['code'] for x in pool}} if not when else {},
                        job=self.job.copy(), logs=logs, now=self.now().isoformat(timespec='seconds'),
                        auto=os.getenv('AUTO_SYNC','1')!='0', schedule=os.getenv('SYNC_AT','16:15'))

    def start(self):
        with self.lock:
            if self.scan_job['running']:
                raise ValueError('全市场初筛运行中，请稍后同步候选池')
            if self.job['running']:
                return self.job.copy()
            if self.last_start and time.monotonic()-self.last_start<45:
                raise ValueError('刷新间隔至少 45 秒')
            dt = self.now()
            if dt.weekday()<5 and (9,15)<=(dt.hour,dt.minute)<(15,10):
                raise ValueError('交易时段不使用未收盘日线，15:10 后可同步')
            with self.db() as db:
                pool,cfg = self.read(db,'pool'), self.read(db,'cfg')
            self.last_start = time.monotonic()
            self.job = dict(running=True,done=0,total=len(pool),stamp=time.time_ns()//1000000)
            threading.Thread(target=self.refresh,args=(pool,cfg,dt),daemon=True).start()
            return self.job.copy()

    def refresh(self,pool,cfg,dt):
        failures, rows = {}, []
        result = dict(ok=False,errors=failures,count=0,total=len(pool))
        try:
            with ThreadPoolExecutor(max_workers=3) as threads:
                tasks = {threads.submit(self.get,s,dt):s for s in pool}
                for task in as_completed(tasks):
                    s = tasks[task]
                    try:
                        rows.append(task.result())
                    except Exception as exc:
                        msg = str(exc)[:90] if isinstance(exc,ValueError) else '数据格式异常 · '+type(exc).__name__
                        failures[s['code']] = msg
                        rows.append(dict(s,error=msg))
                    with self.lock:
                        self.job['done']=len(rows)
            result['count']=len(rows)-len(failures)
            anchor, matches, n = align(rows,failures)
            ranked = rank(matches,cfg)
            with self.lock, self.db() as db:
                old = db.execute('SELECT d,n FROM snapshot ORDER BY d DESC LIMIT 1').fetchone()
                if old and anchor<old[0]:
                    raise ValueError('来源日期早于已有截面')
                if old and anchor==old[0] and n<old[1] and n<len(pool):
                    raise ValueError('当日已有更完整截面')
                at = self.now().isoformat(timespec='seconds')
                db.execute('INSERT OR REPLACE INTO snapshot VALUES(?,?,?,?,?)',
                           (anchor,n,at,pack(cfg),pack(ranked)))
                canonical = {r['code']:mini(r) for r in ranked}
                db.execute('UPDATE kv SET v=? WHERE k=?',(pack([canonical[s['code']] for s in pool]),'pool'))
            result.update(ok=True,count=n,message=f'{anchor} · 已保存 {n}/{len(rows)} 只')
        except Exception as exc:
            msg = str(exc) if isinstance(exc,ValueError) else '同步异常 · '+type(exc).__name__
            result['count']=max(0,len(rows)-len(failures))
            result['message']=msg+'，保留上次数据'
        finally:
            with self.lock:
                try:
                    with self.db() as db:
                        db.execute('INSERT INTO log(at,info) VALUES(?,?)',(self.now().isoformat(timespec='seconds'),pack(result)))
                        db.execute('DELETE FROM log WHERE id NOT IN (SELECT id FROM log ORDER BY id DESC LIMIT 100)')
                finally:
                    self.job.update(running=False, result=result,stamp=time.time_ns()//1000000)
                    print(self.now().isoformat(timespec='seconds'),result['message'],flush=True)

    def screen_state(self, params):
        with self.lock, self.db() as db:
            snap=self.read(db,'screen')
            pool=self.read(db,'pool')
            job=self.scan_job.copy()
        result=result_page(snap,pool,params) if snap else dict(rows=[],scanned=0,eligible=0,total=0,page=1,refs={},cfg=criteria(params),pool_count=len(pool))
        result['job']=job
        return result

    def start_screen(self):
        with self.lock:
            if self.scan_job['running']:
                return self.scan_job.copy()
            if self.job['running']:
                raise ValueError('候选池同步中，请稍后初筛')
            dt=self.now()
            if dt.weekday()<5 and (9,15)<=(dt.hour,dt.minute)<(15,10):
                raise ValueError('交易时段不扫描，收盘后再试')
            if self.scan_start and time.monotonic()-self.scan_start<300:
                raise ValueError('初筛间隔至少五分钟，可先调整已有结果的阈值')
            with self.db() as db:
                prior=self.read(db,'screen')
            same_day=prior and prior['day']==dt.date().isoformat()
            missing=[k for k in INDEXES if k not in (prior or {}).get('refs',{}) or prior['refs'][k].get('error')]
            if same_day and not missing:
                raise ValueError('已完成当日初筛，请直接调整阈值或查询个股')
            self.scan_start=time.monotonic()
            self.scan_job=dict(running=True,stage='正在读取收盘日期',error=None)
            # 同日行情已完整时仅重试缺失的指数文件，不消耗整市场请求。
            if same_day:
                target,args=self.retry_indexes,(prior,missing)
            else:
                target,args=self.refresh_screen,(dt,)
            threading.Thread(target=target,args=args,daemon=True).start()
            return self.scan_job.copy()

    def retry_indexes(self,snap,missing):
        try:
            for k in missing:
                with self.lock:self.scan_job['stage']='重试指数参考 · '+INDEXES[k][0]
                try:snap['refs'][k]=self.index_get(k,day(snap['day']))
                except ValueError as exc:snap['refs'][k]={'error':str(exc)[:120]}
            with self.lock,self.db() as db:
                db.execute('UPDATE kv SET v=? WHERE k=?',(pack(snap),'screen'))
            with self.lock:self.scan_job.update(running=False,stage='指数重试完成',error=None)
        except Exception as exc:
            with self.lock:self.scan_job.update(running=False,stage='指数重试失败，保留旧结果',error=type(exc).__name__)

    def refresh_screen(self, dt):
        def progress(stage):
            with self.lock:
                self.scan_job['stage']=stage
        try:
            snap=self.screen_get(dt,progress)
            with self.lock,self.db() as db:
                prior=self.read(db,'screen')
                if prior and snap['day']<prior['day']:
                    raise ValueError('初筛日期早于旧结果')
                if prior and snap['day']==prior['day']:
                    if len(snap['rows'])<len(prior['rows']):
                        raise ValueError('当天已有更完整初筛')
                    for k,v in prior.get('refs',{}).items():
                        if not v.get('error') and snap['refs'].get(k,{}).get('error'):
                            snap['refs'][k]=v
                db.execute('UPDATE kv SET v=? WHERE k=?',(pack(snap),'screen'))
            with self.lock:
                self.scan_job.update(running=False,stage='初筛完成',error=None)
        except Exception as exc:
            with self.lock:
                self.scan_job.update(running=False,stage='未更新，保留上次结果',
                    error=(str(exc)[:120] if isinstance(exc,ValueError) else '数据异常 · '+type(exc).__name__))

    def add_screen(self, obj):
        codes=obj.get('codes') if isinstance(obj,dict) else None
        if not isinstance(codes,list) or not 1<=len(codes)<=50 or any(not isinstance(c,str) or not CODE.fullmatch(c) for c in codes):
            raise ValueError('请选择 1 至 50 只初筛股票')
        if len(set(codes))!=len(codes): raise ValueError('股票代码重复')
        with self.lock,self.db() as db:
            if self.job['running'] or self.scan_job['running']:
                raise ValueError('正在同步或初筛，请稍后加入候选池')
            prior=self.read(db,'screen')
            if not prior: raise ValueError('尚无初筛结果')
            if obj.get('day')!=prior['day']: raise ValueError('初筛日期已变化，请重新选择')
            rows={r['code']:r for r in prior['rows']}
            if any(c not in rows for c in codes): raise ValueError('股票不在该初筛截面')
            pool=self.read(db,'pool')
            already={s['code'] for s in pool}
            additions=[stock_input(mini(rows[c])) for c in codes if c not in already]
            if len(pool)+len(additions)>100:
                raise ValueError('候选池最多100只；请手动清理无持仓标的后再加入')
            if additions:
                db.execute('UPDATE kv SET v=? WHERE k=?',(pack(pool+additions),'pool'))
                self.job['stamp']=time.time_ns()//1000000
            return dict(ok=True,added=len(additions))

    def scheduler(self):
        target = os.getenv('SYNC_AT','16:15')
        if not re.fullmatch(r'(?:1[5-9]|2[0-3]):[0-5][0-9]',target) or target<'15:10':
            raise ValueError('SYNC_AT 需在 15:10 至 23:59 之间')
        if os.getenv('AUTO_SYNC','1')=='0':
            return
        def loop():
            while True:
                try:
                    now=self.now()
                    day=now.date().isoformat()
                    with self.db() as db:
                        last=db.execute("SELECT at FROM log ORDER BY id DESC LIMIT 1").fetchone()
                        count=db.execute('SELECT COUNT(*) FROM log WHERE substr(at,1,10)=? AND substr(at,12,5)>=?',(day,target)).fetchone()[0]
                        prior=db.execute('SELECT d FROM snapshot ORDER BY d DESC LIMIT 1').fetchone()
                    if is_due(now,target,last[0] if last else None,prior[0] if prior else None,count):
                        self.start()
                except Exception as exc:
                    print('调度未执行',type(exc).__name__,flush=True)
                time.sleep(45)
        threading.Thread(target=loop,daemon=True).start()
