"""沪深全市场红利初筛。批量截面仅作为候选线索，不替代逐股财报评分。"""
from collections import defaultdict
from datetime import timedelta
import math
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from engine import CODE, day, dividends, number
from feeds import DIV, read_json

INDEXES = {'000015': ('上证红利50', 50), '000922': ('中证红利100', 100)}
INDEX_ROOT = 'https://oss-ch.csindex.com.cn/static/html/csindex/public/uploads/file/autofile/cons/'
MARKET_FIELDS = 'SECURITY_CODE,SECUCODE,SECURITY_NAME_ABBR,BOARD_NAME,TOTAL_MARKET_CAP,CLOSE_PRICE,PE_TTM,TRADE_DATE'
DIV_FIELDS = 'SECURITY_CODE,SECUCODE,PRETAX_BONUS_RMB,BONUS_IT_RATIO,BONUS_RATIO,IT_RATIO,EX_DIVIDEND_DATE,REPORT_DATE,ASSIGN_PROGRESS,IMPL_PLAN_PROFILE,NOTICE_DATE'
DEFAULT_SCREEN = dict(rate=3, cap=100, years=3)


def query(report, columns, filter_, order, sorts, size=500, page=1):
    return DIV + '?' + urlencode(dict(reportName=report, columns=columns, filter=filter_,
        sortColumns=order, sortTypes=sorts, pageNumber=page, pageSize=size, source='WEB', client='WEB'))


def batch(report, columns, filter_, order, sorts, size, progress, label, fetch=read_json):
    """完整读分页，任何页失败、总数变动或重叠整页都中止，不发布半市场结果。"""
    rows, total, pages, signatures = [], None, None, set()
    for p in range(1, 81):
        res=(fetch(query(report, columns, filter_, order, sorts, size, p),label).get('result') or {})
        data=res.get('data')
        count, pagecount=res.get('count'), res.get('pages')
        if not isinstance(data,list) or not data or type(count)!=int or type(pagecount)!=int or not 1<=pagecount<=80:
            raise ValueError(label+' · 无有效完整分页')
        if p==1:
            total,pages=count,pagecount
            if total<1 or total>40000: raise ValueError(label+' · 总记录数异常')
        if count!=total or pagecount!=pages: raise ValueError(label+' · 分页总数变化')
        sig=tuple(str(x) for x in data)
        if sig in signatures: raise ValueError(label+' · 重复分页')
        signatures.add(sig)
        rows.extend(data)
        progress(f'{label} {p}/{pages}')
        if p==pages:
            if len(rows)!=total: raise ValueError(label+' · 记录数不完整')
            return rows
        time.sleep(.35)
    raise ValueError(label+' · 超出分页上限')


def market_snapshot(now, progress, fetch=read_json):
    cutoff=now.date() if (now.hour,now.minute)>=(15,10) else now.date()-timedelta(days=1)
    params=query('RPT_VALUEANALYSIS_DET','TRADE_DATE',f'(SECURITY_CODE="601398")(TRADE_DATE<=\'{cutoff}\')','TRADE_DATE',-1,1)
    dates=(fetch(params,'东财交易日').get('result') or {}).get('data') or []
    if not dates: raise ValueError('没有已收盘估值日期')
    anchor=day(dates[0]['TRADE_DATE'])
    if anchor>cutoff or (cutoff-anchor).days>15: raise ValueError('行情日期过旧或异常')
    quotes=batch('RPT_VALUEANALYSIS_DET',MARKET_FIELDS,f"(TRADE_DATE='{anchor}')",
        'SECURITY_CODE,SECUCODE','1,1',1000,progress,'全市场行情',fetch)
    if len(quotes)<4000: raise ValueError('全市场行情覆盖不足 4000 条，保留旧结果')
    if any(day(r['TRADE_DATE'])!=anchor for r in quotes): raise ValueError('行情日期不一致')
    year=anchor.year-(1 if anchor.month>=9 else 2)
    lower=f'{year-2}-01-01'
    divs=batch('RPT_SHAREBONUS_DET',DIV_FIELDS,f"(EX_DIVIDEND_DATE>='{lower}')(EX_DIVIDEND_DATE<='{anchor}')",
        'EX_DIVIDEND_DATE,SECURITY_CODE,REPORT_DATE,NOTICE_DATE','1,1,1,1',500,progress,'分红明细',fetch)
    if len(divs)<6000: raise ValueError('多年分红覆盖不足，保留旧结果')
    return anchor,quotes,divs


def calculate(anchor, quotes, divs):
    """仅沪深普通 A 股，保留无法判断的股票及原因，便于直接搜代码。"""
    grouped=defaultdict(list)
    for x in divs:
        code=str(x.get('SECURITY_CODE',''))
        if CODE.fullmatch(code):
            grouped[code].append(x)
    rows,seen=[],set()
    year=anchor.year-(1 if anchor.month>=9 else 2)
    for q in quotes:
        code=str(q.get('SECURITY_CODE',''))
        if not CODE.fullmatch(code) or code.startswith('689') or q.get('SECUCODE')!=code+('.SH' if code.startswith('6') else '.SZ'):
            continue
        if code in seen: raise ValueError('行情存在重复 A 股代码')
        seen.add(code)
        name=str(q.get('SECURITY_NAME_ABBR') or code).strip()[:20]
        sector=str(q.get('BOARD_NAME') or '未分类').strip()[:20]
        r=dict(code=code,name=name,sector=sector,rate=None,dps=None,cap=None,pe=None,years=None,flags=[],annual=[])
        try:
            close=number(q.get('CLOSE_PRICE'))
            cap=number(q.get('TOTAL_MARKET_CAP'))/1e8
            if close<=0 or cap<=0: raise ValueError('价格或市值异常')
            r.update(close=close,cap=cap)
            try:r['pe']=number(q.get('PE_TTM'))
            except ValueError:pass
            if not grouped[code]:
                r['flags'].append('来源未返回分红记录')
            else:
                d=dividends(grouped[code],anchor)
                annual=[sum(x['adjusted'] for x in d['paid'] if x['period'].startswith(str(y)) and not x['special']) for y in range(year-2,year+1)]
                # 以连续末年为准，而不是任意三个年份正数。
                n=0
                for v in reversed(annual):
                    if v<=0: break
                    n+=1
                r.update(dps=d['dps'],rate=100*d['dps']/close,years=n,annual=annual)
        except (ValueError,TypeError,KeyError,OverflowError):
            r['flags'].append('分红或估值口径不完整')
        if name.upper().lstrip('*').startswith('ST') or '退' in name:
            r['flags'].append('风险简称')
        rows.append(r)
    return sorted(rows,key=lambda r:(-(r['rate'] if r['rate'] is not None else -1),r['code']))


def parse_index(data, code, anchor):
    # xlrd 只读取旧式 xls 单元格，不执行宏。独立源码版缺库时明确标记不可用。
    try: import xlrd
    except ImportError: raise ValueError('需要镜像版 XLS 解析依赖')
    if len(data)>2_000_000 or not data.startswith(bytes.fromhex('d0cf11e0a1b11ae1')):
        raise ValueError('成分文件不是有效 XLS')
    sh=xlrd.open_workbook(file_contents=data,on_demand=True).sheet_by_index(0)
    if sh.nrows!=INDEXES[code][1]+1 or sh.ncols>30: raise ValueError('成分数量异常')
    header=[str(v) for v in sh.row_values(0)]
    def column(label):
        ix=[i for i,x in enumerate(header) if label in x]
        if len(ix)!=1: raise ValueError('成分表字段异常')
        return ix[0]
    i_date,i_index,i_stock=map(column,('日期','指数代码','成份券代码'))
    dates,codes=set(),set()
    for i in range(1,sh.nrows):
        row=sh.row_values(i)
        ds=str(row[i_date]).strip().replace('-','')
        if len(ds)!=8 or not ds.isdigit(): raise ValueError('成分日期异常')
        dates.add(day(f'{ds[:4]}-{ds[4:6]}-{ds[6:]}'))
        if str(row[i_index]).strip()!=code: raise ValueError('指数代码不一致')
        member=str(row[i_stock]).strip()
        if not re.fullmatch(r'[0-9]{6}',member) or member in codes: raise ValueError('成分代码缺失或重复')
        codes.add(member)
    if len(dates)!=1: raise ValueError('成分日期不一致')
    dt=dates.pop()
    if dt>anchor+timedelta(days=1) or (anchor-dt).days>45: raise ValueError('成分数据日期超出范围')
    return dict(day=dt.isoformat(),codes=sorted(codes),count=len(codes))


def index_snapshot(code, anchor):
    req=Request(INDEX_ROOT+code+'cons.xls',headers={'User-Agent':'Mozilla/5.0 (compatible; DividendDesk/1.1)','Referer':'https://www.csindex.com.cn/'})
    try:
        with urlopen(req,timeout=16) as response:
            return parse_index(response.read(2_000_001),code,anchor)
    except ValueError as exc:
        raise ValueError('指数成分校验未通过 · '+str(exc)[:80]) from exc
    except Exception as exc:
        raise ValueError('指数成分暂不可用 · '+type(exc).__name__) from exc


def collect_screen(now, progress):
    anchor,quotes,divs=market_snapshot(now,progress)
    rows=calculate(anchor,quotes,divs)
    if len(rows)<4000: raise ValueError('沪深 A 股覆盖不足')
    refs={}
    for code in INDEXES:
        progress('指数参考 · '+INDEXES[code][0])
        try: refs[code]=index_snapshot(code,anchor)
        except ValueError as e: refs[code]={'error':str(e)}
    return dict(day=anchor.isoformat(),at=now.isoformat(timespec='seconds'),rows=rows,refs=refs,
                input_count=len(quotes),dividend_count=len(divs))


def criteria(obj):
    out={}
    for k,lo,hi in [('rate',0,30),('cap',0,100000),('years',0,3)]:
        try:v=float(obj.get(k,DEFAULT_SCREEN[k]))
        except (TypeError,ValueError):raise ValueError('初筛阈值无效')
        if not math.isfinite(v) or not lo<=v<=hi or (k=='years' and not v.is_integer()):raise ValueError('初筛阈值超出范围')
        out[k]=v
    return out


def reasons(r,cfg):
    fail=list(r['flags'])
    if r['rate'] is None or r['rate']<cfg['rate']:fail.append('股息率不足或未知')
    if r['cap'] is None or r['cap']<cfg['cap']:fail.append('市值不足或未知')
    if r['years'] is None or r['years']<cfg['years']:fail.append('连续常规分红不足或未知')
    if r['pe'] is None or r['pe']<=0:fail.append('滚动盈利非正或未知')
    return fail


def result_page(snap,pool,params):
    cfg=criteria(params)
    selected={s['code'] for s in pool}
    query_=str(params.get('q','')).strip()[:30].upper()
    source=params.get('source','all')
    if source not in ('all',*INDEXES):raise ValueError('指数来源无效')
    refs=snap.get('refs',{})
    usable={k:set(v.get('codes',[])) for k,v in refs.items() if not v.get('error')}
    if source!='all' and source not in usable:raise ValueError('指数成分尚未获取，不可将未知当作空名单')
    eligible=total=0
    output=[]
    for r in snap['rows']:
        fail=reasons(r,cfg)
        eligible+=not fail
        if source!='all' and r['code'] not in usable[source]:continue
        if query_ and query_ not in (r['code']+r['name']).upper():continue
        if not query_ and params.get('show','eligible')!='all' and fail:continue
        total+=1
        output.append(dict(r,why=fail,selected=r['code'] in selected,indexes=[k for k,v in usable.items() if r['code'] in v]))
    try:page=int(params.get('page',1))
    except (ValueError,TypeError):raise ValueError('页码无效')
    page=max(1,min(page,max(1,(total+49)//50)))
    stock_codes={r['code'] for r in snap['rows']}
    public_refs={k:{a:b for a,b in v.items() if a!='codes'} for k,v in refs.items()}
    for k,v in usable.items():public_refs[k]['covered']=len(v & stock_codes)
    return dict(day=snap['day'],at=snap['at'],scanned=len(snap['rows']),eligible=eligible,total=total,page=page,
                rows=output[(page-1)*50:page*50],cfg=cfg,refs=public_refs,
                input_count=snap['input_count'],dividend_count=snap['dividend_count'],pool_count=len(pool))
