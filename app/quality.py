"""优质红利股独立检查表；区分事实、估算、行业例外与用户主观假设。"""
from datetime import date
from fundamentals import reports_asof,num,date_value
from assessment import inputs as assessment_inputs

QUAL_KEYS={'industry':'行业长期需求','model':'商业模式','management':'管理层和资本配置','moat':'护城河'}
STATUS=('unknown','pass','fail')


def item(key,label,value,target,state,note=''):
    return dict(key=key,label=label,value=value,target=target,state=state,note=note)


def cashflow_history(records,finance,divs,last_year,cutoff):
    """普通企业自由现金流近似=合并经营净现金流−购建长期资产支付现金。
    派息以日历年度已除息金额×来源总股本粗估（含特别分红），不冒充实际到账。
    """
    reports=reports_asof([r for r in records if r.get('REPORT_TYPE_CODE')=='001' and r.get('DATE_TYPE_CODE')=='001'],cutoff)
    annual=[]
    for y in range(last_year-4,last_year+1):
        dt=date(y,12,31)
        cash=reports.get(dt,{})
        fin=finance.get(dt,{})
        cfo,capex=num(cash.get('NETCASH_OPERATE')),num(cash.get('CONSTRUCT_LONG_ASSET'))
        cfcheck=num(fin.get('NETCASH_OPERATE_PK')) if fin.get('CURRENCY')=='CNY' else None
        verified=(cfcheck is not None and cfo is not None and abs(cfcheck-cfo)<=max(1,abs(cfcheck)*.01))
        fcf=cfo-capex if verified and capex is not None and capex>=0 else None
        events={}
        bad=False
        for v in divs:
            if not str(v.get('ASSIGN_PROGRESS','')).startswith('实施'):continue
            ex,notice,period=map(date_value,[v.get('EX_DIVIDEND_DATE'),v.get('NOTICE_DATE'),v.get('REPORT_DATE')])
            if not ex or ex.year!=y or ex>cutoff or (notice and notice>cutoff):continue
            amount=num(v.get('PRETAX_BONUS_RMB'));shares=num(v.get('TOTAL_SHARES'))
            if amount==0:continue
            if amount is None or amount<0 or shares is None or shares<=0 or not period:
                bad=True;continue
            key=(ex,period)
            val=(amount,shares)
            if key in events and events[key]!=val:bad=True
            events[key]=val
        dist=sum(a*s/10 for a,s in events.values()) if events and not bad else None
        state='unknown'
        if fcf is not None and (fcf<=0 or (dist is not None and fcf<dist)):
            state='fail'
        elif fcf is not None and dist is not None and fcf>=dist:
            state='pass'
        annual.append(dict(year=y,cfo=cfo if verified else None,capex=capex if verified else None,fcf=fcf,
            dividend_est=dist,coverage=(fcf/dist if fcf is not None and dist and dist>0 else None),state=state,
            note='现金流口径未交叉核对' if not verified else '派息数据缺失或冲突' if dist is None else '以除息日及来源总股本估算'))
    return annual


def history_cagr(entries,year,span):
    def value(y):
        r=entries.get(date(y,12,31),{})
        return num(r.get('PARENTNETPROFIT')) if r.get('CURRENCY')=='CNY' else None
    a,b=value(year-span),value(year)
    if a is None or b is None or a<=0 or b<=0:return None
    return num(100*((b/a)**(1/span)-1))


def build(stock,market,divs,finance,roe,d,operating,cash=None,cash_error=None):
    cutoff=date_value(market['asof'])
    entries=reports_asof(finance,cutoff)
    latest=entries[max(entries)] if entries else {}
    all_years=[day.year for day in entries if day.month==12]
    year=max(all_years) if all_years else None
    ratio=num(latest.get('ZCFZL'))
    if ratio is not None and ratio<0:ratio=None
    org=str(latest.get('ORG_TYPE') or '')
    sector=str(stock.get('sector',''))
    ordinary=org=='通用'
    utility=any(word in sector for word in ('公用事业','电力','供水','水务','燃气','热力','水电','火电','核电','绿电'))
    eps=num(operating.get('earnings_per_share'))
    close=num(market.get('close'))
    pe=num(close/eps) if eps is not None and eps>0 and close is not None else None
    rate=100*d['dps']/close if close and close>0 else None
    metrics=[
      item('roe','三年平均 ROE',roe,'≥15%', 'pass' if roe>=15 else 'fail'),
      item('pe','滚动粗估 PE',pe,'0～15 倍','pass' if pe is not None and 0<pe<=15 else 'fail' if pe is not None or (eps is not None and eps<=0) else 'unknown','收盘价 ÷ 按最新报告总股本折算的滚动归母利润；并非交易所精确PE'),
      item('debt','资产负债率',ratio,'≤40%', 'manual' if not ordinary or utility else 'unknown' if ratio is None else 'pass' if ratio<=40 else 'fail',
           '金融、未确认类型或公用事业单独复核，40%阈值不直接适用' if not ordinary or utility else '最新已披露期末总负债 / 总资产'),
      item('yield','常规股息率',rate,'≥4.5%','unknown' if rate is None else 'pass' if rate>=4.5 else 'fail','近365天已除息常规税前派息')]
    annual=cashflow_history(cash or [],entries,divs,year,cutoff) if ordinary and year else []
    recent=annual[-3:]
    state='manual' if not ordinary else 'unknown'
    if ordinary and recent:
        if any(x['state']=='fail' for x in recent):state='fail'
        elif len(recent)==3 and all(x['state']=='pass' for x in recent):state='pass'
    metrics.append(item('fcf','近三年自由现金流及分红覆盖',None,'每年为正且覆盖估算派息',state,
        ('金融或未确认企业类型不套普通经营现金流规则' if not ordinary else
         cash_error or '展示最近五个已披露年度，默认最近三个年度均须为正且覆盖估算全部派息')))
    return dict(date=market['asof'],report=operating.get('period'),metrics=metrics,cashflow=annual,
        history3=history_cagr(entries,year,3) if year else None,history5=history_cagr(entries,year,5) if year else None,
        cagr_end=year,assessment_inputs=assessment_inputs(stock,finance,cutoff))


def validate_research(obj):
    """所有研究结论来自用户明确填写；非未知结论必须有证据，不允许冒充自动评估。"""
    if not isinstance(obj,dict):raise ValueError('研究格式无效')
    if not isinstance(obj.get('judgments'),dict) or set(obj['judgments'])!=set(QUAL_KEYS):raise ValueError('研究项不完整')
    out={}
    for k,v in obj['judgments'].items():
        if not isinstance(v,dict) or v.get('status') not in STATUS:raise ValueError('研究状态无效')
        note=v.get('note','')
        if not isinstance(note,str) or len(note)>300 or ('\x00' in note):raise ValueError('研究依据最多300字')
        note=note.strip()
        if v['status']!='unknown' and not note:raise ValueError(QUAL_KEYS[k]+'需要填写判断依据')
        out[k]=dict(status=v['status'],note=note)
    growth=obj.get('growth')
    evidence=obj.get('growth_note','')
    if not isinstance(evidence,str) or len(evidence)>300 or '\x00' in evidence:raise ValueError('增长依据最多300字')
    if growth is not None:
        growth=num(growth)
        if growth is None or not -99<=growth<=100:raise ValueError('十年年均增长假设应在 -99% 至100%')
        if not evidence.strip():raise ValueError('请填写十年增长假设的研究依据')
    return dict(judgments=out,growth=growth,growth_note=evidence.strip())
