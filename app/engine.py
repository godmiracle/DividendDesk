"""拾息 · 日期、风险与横截面评分。百分数统一用百分点，股息用元/股。"""
import csv
import math
import re
import statistics as stats
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from fundamentals import analyze as operating_trend
from quality import build as quality_check
from assessment import apply as assess

BASE = Path(__file__).resolve().parent
REF_DATE = '2026-12-29'
FACTORS = ('income', 'stability', 'quality', 'defense')
DEFAULT = dict(weights=[35, 30, 20, 15], top=8, buffer=4, cap=2, limit=20, floor=20)
CODE = re.compile(r'(?:60[0135]|68[89]|00[0123]|30[01])\d{3}', re.ASCII)


def settings(obj):
    if not isinstance(obj, dict):
        raise ValueError('配置格式错误')
    w = obj.get('weights')
    if not isinstance(w, list) or len(w) != 4 or any(type(i) != int or not 0 <= i <= 100 for i in w) or sum(w) != 100:
        raise ValueError('四项权重需为非负整数，合计 100%')
    cfg = {'weights': w}
    for k, lo, hi in [('top', 1, 50), ('buffer', 0, 50), ('cap', 1, 50), ('limit', 1, 100), ('floor', 0, 100)]:
        x = obj.get(k)
        if type(x) != int or not lo <= x <= hi:
            raise ValueError('分区数量或风控阈值超出范围')
        cfg[k] = x
    return cfg


def reference():
    rows = []
    with (BASE / 'reference.csv').open(encoding='utf-8') as f:
        for i, obj in enumerate(csv.DictReader(f), 1):
            r = {k: v if k in ('code','name','sector') else float(v) for k,v in obj.items()}
            r.update(rank=i, rate=r['dps'] / r['close'] * 100,
                     tier='focus' if i <= 8 else 'buffer' if i <= 12 else 'rest',
                     risks=['原站可持续分低于 20'] if r['stability'] < 20 else [],
                     notes=['仅有原站截面，未同步本地日线与年报'])
            rows.append(r)
    return rows


def number(v):
    if isinstance(v, bool):
        raise ValueError('非数字')
    f = float(v) if v not in (None, '', '-') else math.nan
    if not math.isfinite(f):
        raise ValueError('缺少数值')
    return f


def day(s):
    return date.fromisoformat(str(s)[:10])


def price_stats(points):
    if len(points) < 251:
        raise ValueError('不足 251 个交易日')
    prices = [number(x[1]) for x in points]
    if min(prices) <= 0 or [d for d,p in points] != sorted(set(d for d,p in points)):
        raise ValueError('日线价格或顺序无效')
    ret = [v/u-1 for u,v in zip(prices[-61:-1], prices[-60:])]
    peak, dd, start, end, peak_day = 0, 0, None, None, None
    curve = []
    for dt, val in points[-251:]:
        if val > peak:
            peak, peak_day = val, dt
        delta = val / peak - 1
        if delta < dd:
            dd, start, end = delta, peak_day, dt
        curve.append([dt, round(val, 4), round(100*delta, 3)])
    rolling = [100*(v/u-1) for u,v in zip(prices, prices[250:])]
    return dict(close=prices[-1], asof=points[-1][0], curve=curve,
                sigma=stats.stdev(ret)*math.sqrt(252)*100, dd=100*dd, peak=start, trough=end,
                change=rolling[-1], periods=len(rolling), worst=min(rolling),
                losses=sum(x < 0 for x in rolling), first=points[0][0])


def dividends(entries, cutoff):
    """汇总每十股派息。剔除未来除权日，送转按除权日及之后的倍数折回当前股本。"""
    seen, paid, future = set(), [], []
    for x in entries:
        if not str(x.get('ASSIGN_PROGRESS','')).startswith('实施'):
            continue
        if not x.get('EX_DIVIDEND_DATE'):
            if x.get('PRETAX_BONUS_RMB'):
                raise ValueError('已实施分红缺除息日')
            continue
        ex, report = day(x['EX_DIVIDEND_DATE']), day(x['REPORT_DATE'])
        if x.get('NOTICE_DATE') and day(x['NOTICE_DATE']) > cutoff:
            continue
        cash = number(x.get('PRETAX_BONUS_RMB') or 0)/10
        shares = number(x.get('BONUS_IT_RATIO') or 0)/10
        if shares == 0:
            shares = (number(x.get('BONUS_RATIO') or 0)+number(x.get('IT_RATIO') or 0))/10
        if not 0 <= shares <= 10 or not 0 <= cash <= 10000:
            raise ValueError('分红或送转比例异常')
        key = (ex, report, cash, shares)
        if key in seen:
            continue
        seen.add(key)
        profile = str(x.get('IMPL_PLAN_PROFILE') or '')
        special = bool(re.search('特别|特殊|一次性', profile))
        item = dict(date=ex.isoformat(), period=report.isoformat(), cash=cash,
                    shares=shares, special=special)
        (future if ex > cutoff else paid).append(item)
    paid.sort(key=lambda x:x['date'], reverse=True)
    future.sort(key=lambda x:x['date'])
    # 同日多笔派息共享当日送转比例。
    splits = {}
    for x in paid:
        if x['shares']:
            splits[x['date']] = max(splits.get(x['date'],0), x['shares'])
    for x in paid:
        ratio = math.prod(1+v for d,v in splits.items() if d >= x['date'])
        x['adjusted'] = x['cash']/ratio
    lower = cutoff - timedelta(days=365)
    trailing = [x for x in paid if day(x['date']) > lower]
    return dict(dps=sum(x['adjusted'] for x in trailing if not x['special']),
                gross=sum(x['adjusted'] for x in trailing), paid=paid, future=future)


def features(stock, market, divs, finance, cash=None, cash_error=None):
    cutoff = day(market['asof'])
    d = dividends(divs, cutoff)
    # 9 月以后使用上一财年，其余时间后移一年，避免年报或实施进度不齐。
    year = cutoff.year - (1 if cutoff.month >= 9 else 2)
    reports = {}
    for x in finance:
        dt = day(x['REPORT_DATE'])
        if (dt.month,dt.day) != (12,31) or dt.year not in range(year-2, year+1):
            continue
        if not x.get('NOTICE_DATE') or day(x['NOTICE_DATE']) > cutoff:
            continue
        if dt.year not in reports or x['NOTICE_DATE'] > reports[dt.year]['NOTICE_DATE']:
            reports[dt.year] = x
    annual = []
    for y in range(year-2,year+1):
        if y not in reports:
            raise ValueError(str(y)+' 年报缺失或未披露')
        report = reports[y]
        group = [p for p in d['paid'] if p['period'].startswith(str(y)) and not p['special']]
        annual.append(dict(year=y, dps=sum(p['adjusted'] for p in group),
                           roe=number(report.get('ROEJQ')), eps=number(report.get('EPSJB')),
                           notice=report['NOTICE_DATE'][:10]))
    a,b,c = [x['dps'] for x in annual]
    roe = stats.mean(x['roe'] for x in annual)
    risks, notes = [], []
    if min(a,b,c) <= 0:
        risks.append('三年常规派息不连续')
    if c+1e-9 < .8*b:
        risks.append('最新财年每股分红降幅超 20%')
    if not d['dps']:
        risks.append('近 365 天无常规派息')
    if annual[-1]['eps'] <= 0 or annual[-1]['roe'] <= 0 or roe <= 0:
        risks.append('盈利指标非正')
    if any(p['special'] and day(p['date']) > cutoff-timedelta(days=365*4) for p in d['paid']):
        notes.append('含特别分红标记的整笔派息已剔除')
    if any(p['shares'] and day(p['date']).year >= year for p in d['paid']):
        payout = None
        notes.append('有送转，EPS 口径需核对')
        risks.append('送转后需复核支付率')
    else:
        payout = 100*c / annual[-1]['eps'] if annual[-1]['eps'] > 0 else None
    if payout is not None and payout > 100:
        risks.append('粗估支付率超过 100%')
    if any(x['period'][:4] == str(year) for x in d['future']):
        risks.append('目标财年仍有待除息方案')
    if stock['name'].upper().lstrip('*').startswith('ST') or '退' in stock['name']:
        risks.append('证券简称含风险标记')
    keep = min(1,b/a if a>0 else 0,c/b if b>0 else 0)
    cover = 0 if payout is None or payout <= 0 else min(1,65/payout)
    stability_raw = 40 * sum(x>0 for x in [a,b,c])/3 + 40*keep + 20*cover
    operating=operating_trend(finance,cutoff,d)
    quality=quality_check(stock,market,divs,finance,roe,d,operating,cash,cash_error)
    return dict(**stock, **market, dps=d['dps'], gross=d['gross'],
                rate=100*d['dps']/market['close'], annual=annual, roe=roe,
                stability_raw=stability_raw, payout=payout, future=d['future'][:5],
                paid=d['paid'][:16], flags=risks, notes=notes, operating=operating, quality_check=quality)


def percentile(x, samples):
    # 低到高，平分取平均名次
    return 100*(sum(y<x for y in samples)+(1+sum(y==x for y in samples))/2)/len(samples)


def rank(features_list, cfg):
    rows = [dict(x) for x in features_list if not x.get('error')]
    missing = [dict(x, tier='missing', risks=[x['error']]) for x in features_list if x.get('error')]
    for key, field, sign in zip(FACTORS, ('rate','stability_raw','roe','sigma'),(1,1,1,-1)):
        vals = [r[field]*sign for r in rows]
        for r in rows:
            r[key] = percentile(sign*r[field], vals)
    for r in rows:
        r['score'] = sum(r[k]*w for k,w in zip(FACTORS,cfg['weights']))/100
        risks = list(r['flags']) + list((r.get('operating') or {}).get('flags',[]))
        if r['stability'] < cfg['floor']:
            risks.append('可持续分低于门槛')
        if r['dd'] <= -cfg['limit']+1e-9:
            risks.append('250 日回撤达到阈值')
        if len(rows) < 5:
            risks.append('可比标的少于 5 只')
        r['risks'] = risks
    rows.sort(key=lambda r:(-r['score'], -r['stability'], r['code']))
    counts = Counter()
    n = m = 0
    for i,r in enumerate(rows, 1):
        r.update(rank=i, tier='rest', notes=[note for note in r.get('notes',[]) if note!='重点区同一行业已满'])
        if r['risks']:
            r['tier'] = 'review'
        elif n < cfg['top'] and counts[r['sector']] < cfg['cap']:
            counts[r['sector']] += 1
            n += 1
            r['tier'] = 'focus'
        else:
            if counts[r['sector']] >= cfg['cap']:
                r['notes'].append('重点区同一行业已满')
            if m < cfg['buffer']:
                r['tier'] = 'buffer'
                m += 1
    return assess(rows) + sorted(missing, key=lambda r:r['code'])
