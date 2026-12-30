"""经营趋势复核：基于已披露财报的累计数，独立于历史四因子评分。"""
from datetime import date, timedelta
import math

FIELDS={'revenue':('TOTALOPERATEREVE','营业总收入'),
        'profit':('PARENTNETPROFIT','归母净利润'),
        'deduct':('KCFJCXSYJLR','扣非归母净利润'),
        'cash':('NETCASH_OPERATE_PK','经营活动现金流净额')}
END={3:31,6:30,9:30,12:31}
RULES={'revenue':(-10,-15),'profit':(-15,-25),'deduct':(-15,-25),'cash':(-30,None)}


def num(value):
    """无数据、布尔、非法浮点与零不同；避免将缺失填零。"""
    if isinstance(value,bool) or value is None:return None
    try:
        x=float(value)
        return x if math.isfinite(x) and abs(x)<=1e20 else None
    except (TypeError,ValueError,OverflowError):return None


def date_value(value):
    try:return date.fromisoformat(str(value)[:10])
    except (ValueError,TypeError):return None


def reports_asof(records,cutoff):
    entries={}
    for row in records:
        dt,notice=date_value(row.get('REPORT_DATE')),date_value(row.get('NOTICE_DATE'))
        if not dt or not notice or END.get(dt.month)!=dt.day or not dt<=notice<=cutoff:
            continue
        # 同一财年末 / 季末只保留截至收盘已公告的最新版本。
        old=entries.get(dt)
        if old is None or str(row['NOTICE_DATE'])>str(old['NOTICE_DATE']):entries[dt]=row
    return entries


def compare(current,previous):
    if current is None or previous is None or previous<=0:return None
    return num(100*(current-previous)/previous)


def minus(x,y):
    return x-y if x is not None and y is not None else None


def ttm(current,last_full,last_ytd,month):
    if month==12:return current
    return current+last_full-last_ytd if None not in (current,last_full,last_ytd) else None


def analyze(records,cutoff,dividend_info):
    entries=reports_asof(records,cutoff)
    if not entries:
        return dict(status='unknown',period=None,notice=None,metrics={},flags=['经营趋势数据未披露或缺失，待核对'],notes=[],payout=None)
    last=max(entries)
    latest=entries[last]
    kind=str(latest.get('ORG_TYPE') or '')
    ordinary=kind=='通用'
    currency=latest.get('CURRENCY')
    note=[]
    if not ordinary:
        note.append('金融或未确认企业类型：经营现金流仅展示，不按普通工业企业现金流规则复核；每股利润折算可能未扣优先股等分配')
    if (cutoff-last).days>210:
        note.append('最近已披露报告期距离收盘日超过210天')
    same=date(last.year-1,last.month,last.day)
    prev=date(last.year,last.month-3,END[last.month-3]) if last.month>3 else None
    prev_same=date(last.year-1,last.month-3,END[last.month-3]) if last.month>3 else None
    annual=date(last.year-1,12,31)
    def pick(dt,field):
        r=entries.get(dt,{})
        # 来源已确认采用 CNY；拒绝跨币种累计数相减。
        return num(r.get(field)) if r.get('CURRENCY')=='CNY' else None
    values={}
    flags=[]
    missing=False
    for key,(field,label) in FIELDS.items():
        current,previous=pick(last,field),pick(same,field)
        q=minus(current,pick(prev,field)) if prev else current
        qp=minus(previous,pick(prev_same,field)) if prev_same else previous
        rolling=ttm(current,pick(annual,field),previous,last.month)
        yoy,qyoy=compare(current,previous),compare(q,qp)
        values[key]=dict(ytd=current,previous=previous,ytd_yoy=yoy,quarter=q,
                         previous_quarter=qp,quarter_yoy=qyoy,ttm=rolling)
        # 负基数不造同比百分比：显示绝对值及同比不可比提示。
        if previous is not None and previous<=0:
            note.append(label+'上年同期基数非正，同比百分比不适用')
        if qp is not None and qp<=0:
            note.append(label+'上年同季基数非正，单季同比百分比不适用')
        if key!='cash' or ordinary:
            if key in ('revenue','profit','deduct') and (current is None or previous is None or q is None or qp is None):
                missing=True
            if key=='cash' and (current is None or previous is None):
                missing=True
            yr,qr=RULES[key]
            triggered=[]
            if yoy is not None and yoy<=yr:triggered.append(f'累计同比 {yoy:.1f}%')
            if qr is not None and qyoy is not None and qyoy<=qr:triggered.append(f'单季同比 {qyoy:.1f}%')
            if triggered:flags.append('经营趋势：'+label+'下降（'+'，'.join(triggered)+'）')
    for key,label in [('profit','归母净利润'),('deduct','扣非净利润')]:
        m=values[key]
        if m['quarter'] is not None and m['quarter']<=0:flags.append('经营趋势：最新单季'+label+'非正')
        if m['ttm'] is not None and m['ttm']<=0:flags.append('经营趋势：滚动12个月'+label+'非正')
        if m['ttm'] is None:missing=True
    if ordinary and values['cash']['ttm'] is not None and values['cash']['ttm']<=0:
        flags.append('经营趋势：滚动12个月经营现金流非正')
    if ordinary and values['cash']['ttm'] is None:missing=True
    if currency!='CNY':note.append('报告币种不明或非人民币，暂不计算可比金额')
    if missing or (cutoff-last).days>210:flags.append('经营趋势数据不完整或滞后，待核对')
    # 以总股本折算滚动归母利润，而非简单相加不同股本口径下的披露EPS。
    # 最近除息送转或缺少同期股本时不可直接解释派息覆盖。
    shares=pick(last,'TOTAL_SHARE')
    profit=values['profit']['ttm'];cash=values['cash']['ttm']
    split=any(x.get('shares') and date_value(x.get('date')) and date_value(x['date'])>cutoff-timedelta(days=365) for x in dividend_info.get('paid',[]))
    earnings_per_share=profit/shares if shares is not None and shares>0 and profit is not None and not split else None
    cash_per_share=cash/shares if shares is not None and shares>0 and cash is not None and not split else None
    regular=num(dividend_info.get('dps'));gross=num(dividend_info.get('gross'))
    payout=num(100*regular/earnings_per_share) if earnings_per_share is not None and earnings_per_share>0 and regular is not None else None
    gross_payout=num(100*gross/earnings_per_share) if earnings_per_share is not None and earnings_per_share>0 and gross is not None else None
    cash_payout=num(100*regular/cash_per_share) if cash_per_share is not None and cash_per_share>0 and regular is not None else None
    if payout is not None and payout>100:
        flags.append('经营趋势：近一年常规派息超过滚动归母利润折算值')
    if ordinary and cash_payout is not None and cash_payout>100:
        flags.append('经营趋势：近一年常规派息超过滚动经营现金流折算值')
    if split:note.append('近一年发生送转，滚动每股覆盖口径需人工复核')
    elif shares is None or shares<=0:note.append('最新报告总股本缺失，无法折算覆盖')
    if gross_payout is not None and gross_payout>100 and (payout is None or payout<=100):
        note.append('含特别分红的实际派息超过滚动归母利润折算值，需单独核对')
    return dict(period=last.isoformat(),notice=date_value(latest['NOTICE_DATE']).isoformat(),
                status='review' if flags else 'normal',metrics=values,flags=flags,notes=note,
                currency=currency,ordinary=ordinary,shares=shares,earnings_per_share=earnings_per_share,
                cash_per_share=cash_per_share,payout=payout,gross_payout=gross_payout,cash_payout=cash_payout)
