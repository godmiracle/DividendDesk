"""独立稳健红利研究分：绝对锚点 + 同行业相对比较，不影响原四因子及持仓。
所有锚点仅为研究假设，缺失值不得用零或自动通过代替。
"""
from datetime import date
from statistics import mean, pstdev
from fundamentals import num, reports_asof, date_value

WEIGHTS={'distribution':30,'fundamentals':25,'valuation':25,'risk':20}
LABELS={'distribution':'分红持续性','fundamentals':'财务质量','valuation':'股息与估值','risk':'价格风险'}
MIN_PEERS=5

def scale(v,bad,good):
    v=num(v)
    return None if v is None else max(0,min(100,100*(v-bad)/(good-bad)))

def average(values):
    return mean(values) if values and all(v is not None for v in values) else None

def metric(label,value,score,note,unit='%'):
    return dict(label=label,value=value,score=score,note=note,unit=unit)

def inputs(stock,finance,cutoff):
    reports=reports_asof(finance,cutoff)
    latest=reports[max(reports)] if reports else {}
    org=latest.get('ORG_TYPE')
    sector=str(stock.get('sector',''))
    if org=='银行':kind='bank'
    elif org!='通用' or not sector or sector=='未分类':kind='manual'
    elif any(w in sector for w in ('公用事业','电力','供水','水务','燃气','热力','水电','火电','核电','绿电')):kind='utility'
    elif any(w in sector for w in ('航运','煤炭','石油','钢铁','有色','化工','采掘')):kind='cyclical'
    else:kind='ordinary'
    # 只使用截至价格日期已发布、人民币财报；最新财报过旧则不评分。
    fresh=bool(reports and (cutoff-max(reports)).days<=210 and latest.get('CURRENCY')=='CNY')
    year=max((d.year for d in reports if d.month==12),default=None)
    profits=[]
    for y in range(year-4,year+1) if year else ():
        r=reports.get(date(y,12,31),{})
        profits.append(num(r.get('PARENTNETPROFIT')) if r.get('CURRENCY')=='CNY' else None)
    def pick(k):return num(latest.get(k)) if fresh else None
    return dict(kind=kind,sector=sector,report=max(reports).isoformat() if reports else None,fresh=fresh,
        capital=pick('NEWCAPITALADER'),npl=pick('NONPERLOAN'),provision=pick('BLDKBBL'),
        debt=pick('ZCFZL'),interest_debt=pick('INTEREST_DEBT_RATIO'),profits=profits)

def base(row):
    q=row.get('quality_check') or {}
    i=q.get('assessment_inputs')
    if not isinstance(i,dict) or i.get('sector')!=str(row.get('sector','')):return None
    kind=i['kind']; annual=row.get('annual') or []
    flags=[]
    m={k:[] for k in WEIGHTS}
    dp=[num(x.get('dps')) for x in annual]
    ro=[num(x.get('roe')) for x in annual]
    complete=len(dp)==3 and all(x is not None and x>=0 for x in dp)
    continuity=sum(x>0 for x in dp) if complete else None
    retention=min(1,*[b/a if a>0 else 0 for a,b in zip(dp,dp[1:])]) if complete else None
    payout=num(row.get('payout'))
    payout_score=None if payout is None else (0 if payout<=0 else 100 if payout<=75 else scale(payout,110,75))
    m['distribution']=[metric('连续分红年度',continuity,scale(continuity,0,3),'最近三个完整财年','年'),
        metric('最差年度分红保留率',retention*100 if retention is not None else None,scale(retention,0,1),'相邻年度最低保留比例，上限100%'),
        metric('最近财年派息率',payout,payout_score,'0～75%获得满分，超过75%逐步下降；不等于监管标准')]
    if continuity is not None and continuity<3:flags.append('连续分红不足三年')
    if payout is not None and payout>100:flags.append('派息率超过100%')
    roe=mean(ro) if len(ro)==3 and all(x is not None for x in ro) else None
    variability=pstdev(ro) if roe is not None else None
    m['fundamentals']=[metric('三年平均ROE',roe,scale(roe,0,15),'连续评分，15%是研究高分锚点而非门槛'),
        metric('三年ROE波动',variability,scale(variability,15,0),'年度ROE标准差，越低越稳定','百分点')]
    safety=[]
    if kind=='bank':
        for key,label,bad,good in [('capital','总资本充足率',8,15),('npl','不良贷款率',3,1),('provision','拨备覆盖率',100,200)]:
            v=num(i.get(key))
            if v is not None and v<0:v=None
            safety.append(metric(label,v,scale(v,bad,good),'银行独立研究锚点；总资本充足率不是核心一级资本充足率'))
        if i.get('capital') is not None and i['capital']<10.5:flags.append('总资本充足率偏低，核对适用监管要求')
        if i.get('npl') is not None and i['npl']>2:flags.append('不良贷款率超过2%')
        if i.get('provision') is not None and i['provision']<150:flags.append('拨备覆盖率低于150%，核对适用监管要求')
    elif kind in ('ordinary','utility','cyclical'):
        debt=num(i.get('interest_debt') if kind=='utility' else i.get('debt'))
        if debt is not None and debt<0:debt=None
        safety.append(metric('有息负债率' if kind=='utility' else '资产负债率',debt,scale(debt,85,40),
            '公用事业使用来源有息负债率；普通企业使用资产负债率，非硬淘汰线'))
        cash=q.get('cashflow') or []
        recent=cash[-3:]
        # 资本密集企业允许单年投入波动，使用三年合计覆盖而非逐年强制通过。
        fcfs=[num(x.get('fcf')) for x in recent]; divs=[num(x.get('dividend_est')) for x in recent]
        coverage=(sum(fcfs)/sum(divs)) if len(recent)==3 and all(v is not None for v in fcfs+divs) and all(v>0 for v in divs) else None
        safety.append(metric('三年累计FCF覆盖派息',coverage,scale(coverage,0,1.5),'三年合计自由现金流 / 估算派息，允许单年资本开支波动','倍'))
        if coverage is not None and coverage<1:flags.append('三年累计自由现金流未覆盖估算派息')
        if kind=='cyclical':
            p=i.get('profits') or []
            positive=sum(x>0 for x in p) if len(p)==5 and all(x is not None for x in p) else None
            safety.append(metric('五年盈利年度',positive,scale(positive,0,5),'五年实际盈利记录，不代表完整经济周期','年'))
            if positive is not None and positive<5:flags.append('五年内出现亏损，需复核周期风险')
    # 未确认类型/保险券商不能被普通工业或银行规则替代，明确待复核。
    if not safety:safety=[metric('行业财务安全',None,None,'暂未建立该行业专用规则','')]
    m['fundamentals']+=safety
    if not i.get('fresh'):flags.append('最新财报不足或过旧')
    pe=next((x for x in q.get('metrics',[]) if x['key']=='pe'),{})
    p=num(pe.get('value'))
    pe_score=scale(p,30,8) if p is not None and p>0 else 0 if pe.get('state')=='fail' else None
    y=num(row.get('rate'))
    m['valuation']=[metric('滚动常规股息率',y,scale(y,0,6),'近365天实际除息，不预测股息率'),
                    metric('滚动粗估PE',p,pe_score,'低估值锚点8倍，高估值锚点30倍','倍')]
    sigma=num(row.get('sigma'));dd=num(row.get('dd'))
    m['risk']=[metric('60日年化波动率',sigma,scale(sigma,45,10),'价格波动，非未来风险预测'),
               metric('250日最大回撤',abs(dd) if dd is not None else None,scale(abs(dd) if dd is not None else None,40,5),'历史价格最大回撤绝对值')]
    factors={}
    for k,items in m.items():
        scores=[x['score'] for x in items]
        value=average(scores)
        if k=='fundamentals':
            # 盈利能力与财务安全各占一半，不按指标数量改变权重。
            value=average([average(scores[:2]),average(scores[2:])]) if i.get('fresh') else None
        factors[k]=dict(label=LABELS[k],weight=WEIGHTS[k],absolute=value,score=value,items=items)
    return dict(kind=kind,sector=i['sector'],report=i.get('report'),flags=flags,factors=factors)

def apply(rows):
    # 只在已同步、同一截面、同一行业/财报类型的样本中做相对评价。
    for r in rows:
        r.pop('assessment',None)
        a=base(r)
        if a:r['assessment']=a
    for r in rows:
        a=r.get('assessment')
        if not a:continue
        for key,f in a['factors'].items():
            v=f['absolute']
            peers=[x['assessment']['factors'][key]['absolute'] for x in rows
                   if x.get('assessment') and x.get('sector')==r.get('sector') and x['assessment']['kind']==a['kind']
                   and x.get('asof')==r.get('asof') and x['assessment']['factors'][key]['absolute'] is not None]
            f['peers']=len(peers);f['percentile']=None
            if v is not None and len(peers)>=MIN_PEERS:
                percentile=100*(sum(p<v for p in peers)+.5*sum(p==v for p in peers))/len(peers)
                f['percentile']=percentile;f['score']=.7*v+.3*percentile
        a['score']=sum(f['weight']*f['score']/100 for f in a['factors'].values()) if all(f['score'] is not None for f in a['factors'].values()) else None
        a['coverage']=sum(f['weight'] for f in a['factors'].values() if f['score'] is not None)
        a['review']=list(dict.fromkeys(a['flags']+r.get('risks',[])+r.get('flags',[])+(r.get('operating') or {}).get('flags',[])))
    return rows
