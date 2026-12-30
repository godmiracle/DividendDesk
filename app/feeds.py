"""仅读取公开数据。请求中不带持仓、成本或策略设置。"""
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from engine import CODE, day, features, number, price_stats

SH = timezone(timedelta(hours=8))
TX = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
EM_KLINE = 'https://push2his.eastmoney.com/api/qt/stock/kline/get'
DIV = 'https://datacenter-web.eastmoney.com/api/data/v1/get'
FIN = 'https://datacenter.eastmoney.com/securities/api/data/v1/get'


def clock():
    return datetime.now(SH)


def read_json(url, source, attempts=2, timeout=9):
    headers = {'User-Agent':'Mozilla/5.0 (compatible; DividendDesk/1.0)',
               'Accept':'application/json,text/plain,*/*',
               'Referer': 'https://gu.qq.com/' if url.startswith(TX) else
                          'https://emweb.securities.eastmoney.com/' if url.startswith(FIN) else 'https://data.eastmoney.com/'}
    for attempt in range(attempts):
        try:
            with urlopen(Request(url,headers=headers),timeout=timeout) as response:
                raw = response.read(5_000_001)
            if len(raw)>5_000_000:
                raise ValueError('数据过大')
            doc = json.loads(raw.decode('utf-8-sig'))
            if not isinstance(doc,dict):
                raise ValueError('格式异常')
            return doc
        except HTTPError as exc:
            why = 'HTTP '+str(exc.code)
            if exc.code < 500 or exc.code==501:
                break
        except (URLError, OSError, TimeoutError):
            why = '请求失败或超时'
        except (ValueError, UnicodeError):
            why = '返回格式异常'
        if attempt+1<attempts:
            time.sleep(1.2)
    raise ValueError(source+' · '+why)


def tencent_kline(code, now):
    symbol = ('sh' if code.startswith('6') else 'sz') + code
    for length in (640, 320):
        q = read_json(TX+f'?param={symbol},day,,,{length},qfq', '腾讯日线')
        block = (q.get('data') or {}).get(symbol) or {}
        arr = block.get('qfqday') or block.get('day')
        if isinstance(arr, list) and arr:
            break
    else:
        raise ValueError('腾讯日线缺失')
    prices = [(day(x[0]).isoformat(), number(x[2])) for x in arr]
    dt = day(prices[-1][0])
    if dt>now.date() or (dt==now.date() and (now.hour,now.minute)<(15,10)):
        raise ValueError('尚无当日完整收盘价')
    if (now.date()-dt).days>15:
        raise ValueError('日线已滞后超过 15 天')
    qt = (block.get('qt') or {}).get(symbol) or []
    if len(qt)>2 and str(qt[2])!=code:
        raise ValueError('行情代码不匹配')
    return dict(price_stats(prices),price_source='腾讯日线'), bool(block.get('qfqday')), (qt[1] if len(qt)>2 else None)


def eastmoney_kline(code, now):
    """公开日线备用源：复权类型显式指定，校验证券、日期、窗口及末日收盘。
    每次完整使用一个来源的连续序列，不拼接两家复权价格。
    """
    market='1' if code.startswith('6') else '0'
    upper=now.date()
    if (now.hour,now.minute)<(15,10):upper-=timedelta(days=1)
    lower=upper-timedelta(days=365*4)
    def fetch(fqt,beg,end):
        params=dict(secid=market+'.'+code,fields1='f1,f2,f3,f4,f5,f6',
            fields2='f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61',klt=101,
            fqt=fqt,beg=beg.strftime('%Y%m%d'),end=end.strftime('%Y%m%d'),lmt=640)
        doc=read_json(EM_KLINE+'?'+urlencode(params),'东财日线',attempts=2,timeout=9)
        d=doc.get('data')
        if doc.get('rc')!=0 or not isinstance(d,dict) or str(d.get('code'))!=code or str(d.get('market'))!=market:
            raise ValueError('东财日线证券或市场不匹配')
        arr=d.get('klines')
        if not isinstance(arr,list) or not arr or len(arr)>1500:raise ValueError('东财日线缺失或长度异常')
        prices=[]
        for line in arr:
            parts=line.split(',') if isinstance(line,str) else []
            if len(parts)<3:raise ValueError('东财日线字段异常')
            dt=day(parts[0])
            if not beg<=dt<=end:raise ValueError('东财日线日期越界')
            prices.append((dt.isoformat(),number(parts[2])))
        dates=[x[0] for x in prices]
        if dates!=sorted(set(dates)):raise ValueError('东财日线重复或乱序')
        return d.get('name'),prices
    name,prices=fetch(1,lower,upper)
    last=day(prices[-1][0])
    if (now.date()-last).days>15:raise ValueError('东财日线已滞后超过15天')
    stats=price_stats(prices[-640:])
    # 同源不复权最新收盘交叉验证，防止前复权末日价格异常影响股息率。
    _,raw=fetch(0,last,last)
    if len(raw)!=1 or raw[0][0]!=last.isoformat() or abs(raw[0][1]-stats['close'])>0.011:
        raise ValueError('东财前复权与不复权末日收盘不一致')
    return dict(stats,price_source='东方财富前复权日线'),True,name


def kline(code, now):
    """腾讯优先；不可用或数据校验失败才切换独立的备用行情源。"""
    if not CODE.fullmatch(code):raise ValueError('不支持的 A 股代码')
    try:
        return tencent_kline(code,now)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError) as exc:
        first=str(exc)[:80]
    try:
        return eastmoney_kline(code,now)
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OverflowError) as exc:
        raise ValueError('腾讯日线：'+first+'；东财备用：'+str(exc)[:65]) from exc


def report(code, kind):
    div = kind=='div'
    sec = code + ('.SH' if code[0]=='6' else '.SZ')
    params = dict(reportName='RPT_SHAREBONUS_DET' if div else 'RPT_F10_FINANCE_MAINFINADATA',
                  columns='ALL', filter=f'(SECURITY_CODE="{code}")' if div else f'(SECUCODE="{sec}")',
                  sortColumns='REPORT_DATE',sortTypes=-1,pageNumber=1,pageSize=40 if div else 24,
                  source='WEB' if div else 'HSF10',client='WEB' if div else 'PC')
    label = '东财分红' if div else '东财财报'
    doc = read_json((DIV if div else FIN)+'?'+urlencode(params),label)
    rows = (doc.get('result') or {}).get('data')
    if not rows or not isinstance(rows,list):
        raise ValueError(label+'缺失')
    if any(x.get('SECURITY_CODE')!=code for x in rows):
        raise ValueError(label+'代码不匹配')
    return rows


def cash_reports(code):
    """公开合并年度现金流量表：仅请求少量年度记录。"""
    sec=code+('.SH' if code.startswith('6') else '.SZ')
    params=dict(reportName='RPT_DMSK_FN_CASHFLOW',columns='ALL',
                filter=f'(SECUCODE="{sec}")(REPORT_TYPE_CODE="001")(DATE_TYPE_CODE="001")',
                sortColumns='REPORT_DATE',sortTypes=-1,pageNumber=1,pageSize=8,source='HSF10',client='PC')
    doc=read_json(FIN+'?'+urlencode(params),'东财年度现金流',attempts=1,timeout=7)
    rows=(doc.get('result') or {}).get('data')
    if not isinstance(rows,list) or not rows or any(not isinstance(r,dict) or r.get('SECURITY_CODE')!=code or r.get('SECUCODE')!=sec for r in rows):
        raise ValueError('年度现金流缺失或证券代码不符')
    return rows


def collect(stock, now):
    code = stock['code']
    if not CODE.fullmatch(code):
        raise ValueError('不支持的 A 股代码')
    m, adjusted, name = kline(code, now)
    time.sleep(.25)
    ds = report(code,'div')
    time.sleep(.3)
    fs = report(code,'fin')
    if not adjusted:
        for p in ds:
            if (p.get('EX_DIVIDEND_DATE') and str(p.get('ASSIGN_PROGRESS','')).startswith('实施')
                    and m['first'] < p['EX_DIVIDEND_DATE'][:10] <= m['asof']):
                raise ValueError('区间有除权事件，但缺少前复权日线')
    clean = dict(stock)
    if name and isinstance(name,str) and len(name.strip())<=20:
        clean['name'] = name.strip()
    cash=None;cash_error=None
    eligible=[x for x in fs if x.get('NOTICE_DATE') and day(x['NOTICE_DATE'])<=day(m['asof']) and day(x['REPORT_DATE'])<=day(m['asof'])]
    latest=max(eligible,key=lambda x:(x['REPORT_DATE'],x['NOTICE_DATE'])) if eligible else {}
    if latest.get('ORG_TYPE')=='通用':
        try:
            time.sleep(.25)
            cash=cash_reports(code)
        except (ValueError,TypeError,KeyError,OverflowError) as exc:
            cash_error='年度现金流暂不可用：'+str(exc)[:70]
    return features(clean, m, ds, fs,cash=cash,cash_error=cash_error)
