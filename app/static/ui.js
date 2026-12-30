
'use strict';
const $=id=>document.getElementById(id);
const glyphs={
 settings:'M3 6h5m4 0h9M3 18h10m4 0h4M3 12h12m4 0h2M8 4v4h4V4zM15 10v4h4v-4zM13 16v4h4v-4z',
 refresh:'M20.5 10a8.5 8.5 0 00-15-3L3 10m0-6v6h6m-6 4a8.5 8.5 0 0015 3l2.5-3m0 6v-6h-6',
 plus:'M12 4v16M4 12h16',down:'M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5',
 list:'M4 5h16M4 12h16M4 19h16',plot:'M3 3v18h18M7 14h1m4-4h1m2 6h1m2-11h1',
 more:'M9 5l7 7-7 7',x:'M6 6l12 12M18 6 6 18',
 search:'M17 10a7 7 0 11-14 0 7 7 0 0114 0zm-2 5 6 6',
 info:'M22 12a10 10 0 11-20 0 10 10 0 0120 0zM12 11v5m0-9v.4',
 edit:'M4 16v4h4L21 7l-4-4L4 16Zm10-10 4 4',log:'M3 6v5h5M3 11a9 9 0 119 10 9 9 0 01-8-5M12 7v5l3 2'
};
const icon=k=>`<svg class="icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"><path d="${glyphs[k]}"/></svg>`;
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const finite=x=>typeof x==='number' && Number.isFinite(x);
const fmt=(n,k=2)=>finite(n)?n.toLocaleString('zh-CN',{minimumFractionDigits:k,maximumFractionDigits:k}):'—';
const pct=(n,k=2)=>finite(n)?fmt(n,k)+'%':'—';
const money=n=>finite(n)?'¥'+fmt(n):'—';
const total=(rows,f)=>rows.reduce((a,r)=>a+f(r),0);
const avg=(rows,f)=>rows.length?total(rows,f)/rows.length:null;
const unique=arr=>[...new Set(arr)];
const valid=r=>finite(r.score);
const names={all:'全部',focus:'重点',buffer:'缓冲',review:'待复核',rest:'观察',missing:'缺数据'};
const labels=['股息','可持续','质量','低波'],factors=['income','stability','quality','defense'];
const palette=['#0b7c68','#56af97','#9dd1b5','#d7e9df','#99afd5','#dac086','#c7cfca'];
const ref=()=>S.mode==='reference', port=()=>tab==='portfolio', past=()=>tab==='history';
const preview=Boolean(window.DeskPreview);
let S, tab='pool', tier='all', search='', sector='', view='list', sortKey='rank',direction=1,selection='',pollTimer,toastTimer,requestID=0;
const narrow=()=>matchMedia('(max-width:900px)').matches;
const getRow=code=>S.rows.find(r=>r.code===code);
const holding=r=>S.hold[r.code];
const tierName=k=>ref()&&k==='focus'?'前八':names[k];
const badge=r=>`<span class="pill ${r.tier}">${tierName(r.tier)}</span>`;
const btn=(action,text,key,style='btn',extra='')=>`<button type="button" class="${style}" data-do="${action}" ${extra}>${key?icon(key):''}${text}</button>`;
const byCode=r=>`data-code="${esc(r.code)}"`;
const textPair=(label,value,extra='')=>`<div class="between"><span>${label}</span><b class="${extra}">${value}</b></div>`;
const blank=(t,s,more='')=>`<div class="blank"><h3>${t}</h3>${s}${more}</div>`;
function toast(s){clearTimeout(toastTimer);$('toast').textContent=s;toastTimer=setTimeout(()=>$('toast').textContent='',3800)}
async function api(path,obj){
 if(preview){
   if(path==='state')return window.DeskPreview;
   throw Error('离线预览不写入数据，请在 NAS 服务中操作。');
 }
 const res=await fetch('/api/'+path,obj?{method:'POST',headers:{'X-Desk':'1','Content-Type':'application/json'},body:JSON.stringify(obj)}:{cache:'no-store'});
 if(res.status===401)throw Error('登录失效，请刷新页面');
 const data=await res.json();
 if(!res.ok)throw Error(data.error||'请求未完成');
 return data;
}
function reset(){tier='all';sector=search=selection='';sortKey='rank';direction=1;view='list'}
async function load(day=''){
 const id=++requestID;
 try{
   const data=await api('state'+(day?'?day='+encodeURIComponent(day):''));
   if(id!==requestID)return;
   S=data;
   if(past()&&S.days.length&&!day)return load(S.days[0].day);
   if(!S.rows.some(r=>r.sector===sector))sector='';
   if(!S.rows.some(r=>r.tier===tier))tier='all';
   render();
   if(S.job.running)poll();
 }catch(e){
   $('message').innerHTML=`<div class="note">${esc(e.message)} ${btn('retry','重新连接',null,'link')}</div>`;
 }
}
function status(){
 let run=S.job.running,bad=S.logs.length&&!S.logs[0].ok;
 $('status').innerHTML=`<i class="dot ${ref()||bad?'amber':''}"></i>`+(run?`同步 ${S.job.done}/${S.job.total}`:preview?'离线预览':bad?'同步异常':ref()?'参考快照':S.auto?'自动同步':'手动同步');
 $('status').title='查看同步记录';
 $('rules').innerHTML=icon('settings')+'评分设置';
}
function poll(){
 clearTimeout(pollTimer);
 pollTimer=setTimeout(async()=>{
  try{
   S.job=await api('status');
   if(S.job.running){status();poll()}
   else{toast(S.job.result?.message||'同步结束');await load(past()&&S.historic?S.date:'')}
  }catch(e){toast('暂时无法读取同步状态');poll()}
 },1800);
}
function render(){
 if(!S)return;
 document.querySelectorAll('[data-tab]').forEach(el=>{el.classList.toggle('on',el.dataset.tab===tab);el.setAttribute('aria-current',el.dataset.tab===tab?'page':'false')});
 status();
 const none=past()&&!S.days.length;
 const dateChoice=none?'':`<select id="dateChoice" aria-label="选择截面日期">${S.days.map(d=>`<option ${S.date===d.day?'selected':''} value="${d.day}">${d.day} · ${d.count} 只</option>`).join('')}</select>`;
 let title=past()?'历史截面':port()?'我的持仓':'红利候选池';
 let subtitle=none?'同步成功后按收盘日期归档':`${S.date} ${ref()?'· 原站参考值':'收盘'}　${past()?'按当时规则归档':port()?'按当前持股数估算':ref()?'加权分红口径':'近 365 天常规派息 · 税前'}`;
 let controls=past()?dateChoice:(port()?btn('choose','录入持仓','plus','btn primary'):btn('quality','红利质量评价','list')+btn('screen','全市场初筛','search')+btn('add','添加股票','plus'))+btn('refresh','同步数据','refresh',port()?'btn':'btn primary',S.job.running?'disabled':'');
 if(preview) controls=btn('help','数据与算法','info')+(tab==='pool'?btn('csv','导出筛选结果','down','btn primary'):'');
 $('top').innerHTML=`<div class="title"><div><h1>${title}</h1><div class="sub">${subtitle}</div></div><div class="row">${controls}</div></div>`;
 const messages=[];
 if(!none){
  if(!preview&&ref()&&!S.job.running&&!S.logs.length&&S.auto&&S.now.slice(11,16)>='09:15'&&S.now.slice(11,16)<'15:10')messages.push('盘中暂缓首次同步，收盘后自动获取数据。');
  if(ref()) messages.push(preview?'仅展示 2026-12-29 参考快照，未连接 NAS。':'当前为原站快照。首次同步成功后切换到本地评分，股息率口径也会改变。');
  if(!preview&&S.logs[0]&&!S.logs[0].ok)messages.push('最近同步失败，'+esc(S.logs[0].message)+'。');
  if(!ref()&&!past()&&Date.parse(S.now)-Date.parse(S.date+'T15:00:00+08:00')>4*864e5)messages.push('当前收盘数据已超过 4 天，请核对休市安排或同步记录。');
  const absent=S.rows.filter(r=>!valid(r)).length;
  if(absent)messages.push(`${absent} 只缺数据，已排除在评分和收益统计之外。`);
 }
 $('message').innerHTML=messages.length?`<div class="note">${icon('info')}<p>${messages.join(' ')}</p>${btn(preview?'help':'logs',preview?'查看说明':'同步记录',null,'link')}</div>`:'';
 $('metrics').hidden=none;
 $('metrics').style.display=none?'none':'';
 if(none){$('desk').className='desk solo';$('toolbar').innerHTML='';$('list').innerHTML=blank('还没有本地截面','首次同步后，可以在这里比较不同日期的评分与排名。',btn('toPool','查看候选池',null,'btn'));$('detail').innerHTML='';return}
 showMetrics();
 const base=baseRows();
 $('toolbar').innerHTML=(!port()?`<div class="seg">${Object.keys(names).filter(k=>k==='all'||base.some(r=>r.tier===k)).map(k=>`<button data-tier="${k}" class="${k===tier?'on':''}">${tierName(k)}<em>${k==='all'?base.length:base.filter(r=>r.tier===k).length}</em></button>`).join('')}</div>`:'<h3>持仓明细</h3>')+
 `<div class="row"><label class="search">${icon('search')}<input type="search" id="search" aria-label="搜索股票" placeholder="名称或代码" value="${esc(search)}"></label><select id="sector" aria-label="筛选行业"><option value="">全部行业</option>${unique(S.rows.map(r=>r.sector)).sort((a,b)=>a.localeCompare(b,'zh-CN')).map(s=>`<option ${sector===s?'selected':''}>${esc(s)}</option>`).join('')}</select>${port()?'':`<div class="switch">${['list','plot'].map((v,i)=>`<button class="ico ${view===v?'on':''}" data-view="${v}" title="${i?'股息率与评分':'表格'}" aria-label="${i?'散点图':'表格'}">${icon(v)}</button>`).join('')}</div>`}</div>`;
 drawTable();
}
const baseRows=()=>port()?S.rows.filter(r=>holding(r)):S.rows;
function bars(items,color='#0c8771'){
 const arr=items.slice(0,12),w=90/arr.length,max=Math.max(...arr,1);
 return arr.length?`<svg class="micro" viewBox="0 0 90 46" role="img" aria-label="按排名展示各项数值">${arr.map((v,i)=>`<rect x="${i*w}" width="${w*.66}" height="${v/max*40}" y="${44-v/max*40}" fill="${color}" fill-opacity="${.50+.45*v/max}" rx="2"/>`).join('')}</svg>`:'';
}
function ring(counts,colors=palette){
 const sum=total(counts,x=>x);
 if(!sum)return '';
 let offset=0;
 return `<svg class="micro ring" viewBox="0 0 60 60" aria-hidden="true"><g transform="rotate(-90 30 30)">${counts.map((v,i)=>{const p=100*v/sum,o=offset;offset+=p;return `<circle cx="30" cy="30" r="24" pathLength="100" stroke="${colors[i%colors.length]}" fill="none" stroke-width="7" stroke-dasharray="${Math.max(0,p-.8)} 100" stroke-dashoffset="-${o}"/>`}).join('')}</g></svg>`;
}
function metric(t,n,s,chart='',style=''){return `<div class="metric"><div><h4>${t}</h4><div class="value ${style}">${n}</div><small>${s}</small></div>${chart}</div>`}
function showMetrics(){
 const rows=baseRows(),good=rows.filter(valid),top=good.filter(x=>x.tier==='focus'),issues=good.filter(r=>r.risks.length);
 const sectors=unique(good.map(r=>r.sector)),num=good.length;
 if(port()){
  const mv=total(good,r=>holding(r).qty*r.close),cost=total(good,r=>holding(r).qty*holding(r).cost);
  const income=total(good,r=>holding(r).qty*r.dps);
  $('metrics').innerHTML=metric('持仓市值',num?money(mv):'—',`已计 ${num} / ${rows.length} 只`)+metric('账面盈亏',num?money(mv-cost):'—','按成本价 · 不含分红')+metric(ref()?'参考分红估算':'年股息估算',num?money(income):'—','按当前股数 · 税前')+metric('市值加权股息率',mv?pct(100*income/mv):'—',`覆盖 ${sectors.length} 个行业`,'','green');
  return;
 }
 const bucket=Array.from({length:10},(_,n)=>good.filter(r=>Math.min(9,Math.floor(r.score/10))===n).length);
 const topYield=avg(top,r=>r.rate);
 $('metrics').innerHTML=metric('有效标的',`${num}<span>只</span>`,`覆盖 ${sectors.length} 个行业`,ring(['focus','buffer','rest','review','missing'].map(k=>rows.filter(x=>x.tier===k).length),['#087764','#76bba6','#d7e9df','#eab269','#c6ccce']))+
 metric(ref()?'前八等权股息率':'重点区等权股息率',pct(topYield),top.length?`${top.length} 只 · ${ref()?'加权每股分红':'常规派息'}`:'暂无入选标的',bars(top.map(x=>x.rate)),'green')+
 metric('平均综合分',fmt(avg(good,r=>r.score),1),'全池评分分布',bars(bucket,'#6993ae'))+
 metric(ref()?'可持续分低于 20':'待复核',`${issues.length}<span>只</span>`,ref()?`其中 ${issues.filter(r=>r.tier==='focus').length} 只在前八`:`另有 ${rows.length-num} 只缺数据`,ring([issues.length,num-issues.length],['#d89332','#f1ebe1']),'warn');
}


function val(r,key){
 const h=holding(r);
 if(key==='market')return valid(r)&&h?h.qty*r.close:null;
 if(key==='cash')return valid(r)&&h?h.qty*r.dps:null;
 if(key==='qty'||key==='cost')return h?.[key];
 if(key==='trendChange')return r.operating?.metrics?.deduct?.quarter_yoy;
 if(key==='trendYTD')return r.operating?.metrics?.deduct?.ytd_yoy;
 if(key==='trendCash')return r.operating?.metrics?.cash?.ytd_yoy;
 if(key==='trendPayout')return r.operating?.payout;
 if(key==='trendDate')return r.operating?.period;
 if(key==='trendState')return r.operating?.status==='review'?'待复核':r.operating?.status==='normal'?'未触发规则':'未核验';
 if(key==='qualityPE'||key==='qualityDebt'||key==='qualityFCF'){
   const map={qualityPE:'pe',qualityDebt:'debt',qualityFCF:'fcf'};
   const v=r.quality_check?.metrics?.find(x=>x.key===map[key]);
   return key==='qualityFCF'?v?.state:v?.value;
 }
 if(key==='steadyScore')return r.assessment?.score;
 if(key==='steadyCoverage')return r.assessment?.coverage;
 if(key==='qualityPass')return r.quality_check?qualityCounts(r).pass:null;
 return r[key];
}
function filtered(){
 const find=search.trim().toUpperCase();
 return baseRows().filter(r=>(!sector||r.sector===sector)&&(tier==='all'||r.tier===tier)&&(!find||(r.name+r.code).toUpperCase().includes(find))).sort((a,b)=>{
  const x=val(a,sortKey),y=val(b,sortKey);
  if(x==null||y==null)return (x==null)-(y==null);
  return direction*(typeof x==='string'?x.localeCompare(y,'zh-CN'):x-y);
 });
}
function columns(){
 return port()?[['name','股票','left'],['qty','股数'],['cost','成本','mobileHide'],['close','收盘','narrow'],['market','市值'],['cash','分红估算','mobileHide'],['rate','股息率']]:
 [['rank','排名'],['name','股票','left'],['sector','行业','left mid'],['close','收盘','mobileHide'],['rate','股息率'],['dps',ref()?'加权分红':'每股派息','narrow'],['score','综合分'],['stability','可持续','mid'],[ref()?'defense':'dd',ref()?'低波':'回撤','narrow'],...(!ref()?[['trendChange','单季扣非同比','mid']]:[]),['tier','分区']];
}
function cell(r,k){
 const x=val(r,k);
 if(k==='name')return `<button data-do="detail" ${byCode(r)} class="name"><b>${esc(r.name)}${holding(r)&&!port()?'<span class="held">持有</span>':''}</b><small>${r.code}</small></button>`;
 if(k==='tier')return badge(r);
 if(k==='sector')return `<span class="dim">${esc(x)}</span>`;
 if(x==null)return '—';
 if(k==='rank')return `<span class="rank ${x<=3?'hi':''}">${x}</span>${r.move?`<span class="delta ${r.move>0?'green':'warn'}" title="与 ${S.prev} 比较">${r.move>0?'↑':'↓'}${Math.abs(r.move)}</span>`:''}`;
 if(k==='score')return `<span class="score"><span class="track"><i style="width:${x}%"></i></span><b>${fmt(x,1)}</b></span>`;
 if(k==='rate')return `<span class="rate">${pct(x)}</span>`;
 if(k==='trendChange')return `<span class="${x<=-25?'warn':''}">${pct(x,1)}</span>`;
 if(k==='dd')return `<span class="${x<=-S.active.limit?'warn':''}">${pct(x,1)}</span>`;
 if(k==='stability')return `<span class="${x<S.active.floor?'warn':''}">${fmt(x,0)}</span>`;
 return fmt(x,k==='dps'?3:k==='cost'?4:['defense','qty'].includes(k)?0:2);
}
function plot(rows){
 const rs=rows.filter(valid);
 if(!rs.length)return blank('暂无可绘制标的','缺数据的股票不会进入散点图。');
 const hi=Math.max(2,Math.ceil(Math.max(...rs.map(x=>x.rate))*1.1/2)*2);
 const xx=x=>45+640*x/hi,yy=y=>335-300*y/100;
 let p=`<svg viewBox="0 0 730 402" aria-label="横轴股息率，纵轴综合分"><g fill="#738682" font-size="12"><text x="10" y="16">综合分</text><text x="648" y="390">股息率</text>`;
 for(let n=0;n<=5;n++)p+=`<line x1="45" x2="685" y1="${yy(n*20)}" y2="${yy(n*20)}" stroke="#e1eae7"/><text x="36" y="${yy(n*20)+4}" text-anchor="end">${n*20}</text><text x="${xx(n*hi/5)}" y="359" text-anchor="middle">${+(n*hi/5).toFixed(1)}%</text>`;
 p+='</g>';
 const colors={focus:'#087b66',buffer:'#6798c5',rest:'#98aca7',review:'#d79947'};
 for(const r of rs.filter(r=>r.code!==selection).concat(rs.filter(r=>r.code===selection))){
  const x=xx(r.rate),y=yy(r.score),sel=r.code===selection,flip=x>590;
  p+=`<g class="point" data-point="${r.code}" role="button" tabindex="0" aria-label="${esc(r.name)} ${pct(r.rate)} ${fmt(r.score,1)}"><title>${esc(r.name)} · ${pct(r.rate)} / ${fmt(r.score,1)} 分</title><circle cx="${x}" cy="${y}" r="${sel?8:6}" stroke="${sel?'#103e34':'#fff'}" stroke-width="1.6" fill="${colors[r.tier]}"/>${sel?`<text x="${x+(flip?-12:12)}" y="${y-10}" text-anchor="${flip?'end':'start'}" style="paint-order:stroke;stroke:white;stroke-width:4px" fill="#133a32" font-weight="600" font-size="14">${esc(r.name)}</text>`:''}</g>`;
 }
 return `<div class="chart"><div class="dotline">${Object.entries(colors).filter(([k])=>rs.some(r=>r.tier===k)).map(([k,c])=>`<span><i class="dot" style="background:${c}"></i>${tierName(k)}</span>`).join('')}</div><div class="scroll">${p}</svg></div></div>`;
}
function drawTable(){
 const rows=filtered(),keys=columns(),el=$('list');
 if(!rows.some(r=>r.code===selection))selection=rows[0]?.code||'';
 $('desk').className='desk'+(rows.length?'':' solo');
 if(!rows.length){
  el.innerHTML=port()&&!baseRows().length?blank('还没有持仓',preview?'在 NAS 服务中可录入股数和成本价。':'录入股数和成本价后，这里会显示组合的市值与分红估算。',preview?'':btn('choose','录入持仓','plus','btn primary')):blank('没有符合条件的股票','试试其他名称、行业或分区。',btn('clear','清除筛选',null,'btn'));
  $('detail').innerHTML='';return;
 }
 const rowstr=rows.map(r=>`<tr class="pick ${selection===r.code?'active':''}" data-row="${r.code}">${keys.map(([k,l,c])=>`<td class="${c||''}">${cell(r,k)}</td>`).join('')}</tr>`).join('');
 const head=keys.map(([k,l,c])=>`<th class="${c||''}" aria-sort="${k===sortKey?(direction===1?'ascending':'descending'):'none'}">${k==='tier'?l:`<button data-sort="${k}" class="${sortKey===k?'on':''}">${l}<span class="sort">${sortKey===k?direction===1?'↑':'↓':'↕'}</span></button>`}</th>`).join('');
 el.innerHTML=(view==='plot'?plot(rows):`<div class="scroll"><table><thead><tr>${head}</tr></thead><tbody>${rowstr}</tbody></table></div>`)+`<div class="footline"><span>显示 ${rows.length} / ${baseRows().length} 只${S.prev?` · 对比 ${S.prev}`:''}</span>${btn('csv','导出 CSV','down','row link')}</div>`;
 $('detail').innerHTML=details(getRow(selection));
}
function trend(r,dd=false){
 if(!r.curve)return '';
 const vals=r.curve.map(v=>dd?v[2]:v[1]);
 const lo=Math.min(...vals),hi=Math.max(...vals);
 const coords=vals.map((v,i)=>[1+i*478/(vals.length-1),100-90*(v-lo)/(hi-lo||1)]);
 const line=coords.map(([x,y])=>`${x.toFixed(2)},${y.toFixed(2)}`).join(' ');
 const col=dd?'#bf782e':'#07836b';
 return `<svg class="linechart" viewBox="0 0 480 114" role="img" aria-label="${dd?'区间回撤':'前复权收盘价'}，最高 ${fmt(hi)}，最低 ${fmt(lo)}"><path d="M1 30h478M1 64h478M1 99h478" stroke="#e5ebe7" stroke-dasharray="4 4"/><polygon points="1,110 ${line} 479,110" fill="${col}" opacity=".08"/><polyline points="${line}" stroke="${col}" stroke-width="2.5" stroke-linejoin="round" fill="none"/></svg><div class="minirow"><span>${r.curve[0][0]}</span><span>${r.asof}</span></div>`;
}
function details(r,wide=false){
 const h=holding(r), ok=valid(r), canEdit=!past()&&!preview;
 const header=`<div class="between"><div><h2>${esc(r.name)}</h2><small>${r.code} · ${esc(r.sector)}</small></div>${badge(r)}</div>`;
 const stats=ok?`<div class="stats"><div><small>收盘价</small><b>${money(r.close)}</b></div><div><small>${ref()?'参考':'常规'}股息率</small><b class="green">${pct(r.rate)}</b></div><div><small>综合分</small><b>${fmt(r.score,1)}</b></div></div>`:'';
 const breakdown=ok?`<div class="section"><div class="between"><h3>评分拆解</h3><small>第 ${r.rank} 名</small></div>${factors.map((k,i)=>`<div class="factor"><span>${labels[i]} <small>${S.active.weights[i]}%</small></span><span class="track"><i style="width:${r[k]}%" class="${r[k]<20?'low':''}"></i></span><b>${fmt(r[k],ref()?0:1)}</b></div>`).join('')}</div>`:'';
 const issues=r.risks?.length?`<div class="hint risk"><b>${ref()?'关注项':'待复核原因'}</b>${r.risks.map(esc).join(' · ')}</div>`:'';
 const obs=r.notes?.length?`<div class="hint">${r.notes.map(esc).join(' · ')}</div>`:'';
 const holdingBox=h?`<div class="section"><h3>我的持仓</h3><div class="stack">${textPair('持股数 / 每股成本',`${fmt(h.qty,0)} 股 / ¥${fmt(h.cost,4)}`)}${textPair('持仓市值',ok?money(h.qty*r.close):'—')}${textPair('税前分红估算',ok?money(h.qty*r.dps):'—')}</div></div>`:'';
 const summary=ok?`<div class="section"><h3>${ref()?'分红口径':'分红与风险'}</h3><div class="stack">${textPair(ref()?'加权每股分红':'近 365 天每股常规派息',fmt(r.dps,3)+' 元')}${ref()?textPair('股票池内排名',r.rank+' / 37'):textPair('250 日最大回撤',pct(r.dd),'warn')+textPair('60 日年化波动',pct(r.sigma))+textPair('三年平均 ROE',pct(r.roe))}</div>${trend(r)}</div>`:'';
 const buttons=(!wide?btn('detail','查看明细','more','btn fill',byCode(r)):'')+
 (canEdit?btn('holding',h?'编辑持仓':'录入持仓',h?'edit':'plus','btn primary fill',byCode(r))+btn('qualityDetail','优质红利检查',null,'btn',byCode(r)):'');
 return header+stats+issues+holdingBox+breakdown+summary+obs+(!wide&&ok&&!ref()?operatingPanel(r,false):'')+(wide?extra(r):'')+
 `<div class="space row">${buttons}</div>`+
 (canEdit?`<div class="between space">${btn('edit','编辑股票',null,'link',byCode(r))}${btn('remove','移出候选池',null,'dim small',byCode(r))}</div>`:'');
}
const qualityLabels={industry:'行业长期需求',model:'商业模式',management:'管理层和资本配置',moat:'护城河'};
const qualityStates={pass:'达标',fail:'未达标',unknown:'缺数据',manual:'行业复核'};
const manualStates={pass:'支持',fail:'不支持',unknown:'待研究'};
let qualityFilter='all',qualitySearch='',qualityMode='steady';
const strictDefaults={roe:15,pe:15,debt:40,yield:4.5};
let strictPrefs={...strictDefaults};
try{
 const p=JSON.parse(localStorage.getItem('desk.strictPrefs')||'null');
 if(p&&Object.keys(strictDefaults).every(k=>finite(p[k])&&p[k]>0&&p[k]<=100))strictPrefs=p;
}catch{}
const checklist=r=>(r.quality_check?.metrics||[]).map(m=>{
 if(!(m.key in strictPrefs)||m.state==='manual')return m;
 const limit=strictPrefs[m.key],lower=m.key==='roe'||m.key==='yield';
 return {...m,target:(m.key==='pe'?'0 < PE ≤ ':lower?'≥':'≤')+limit+(m.key==='pe'?' 倍':'%'),state:finite(m.value)?(lower?m.value>=limit:(m.key!=='pe'||m.value>0)&&m.value<=limit)?'pass':'fail':m.state};
});
const qualityCounts=r=>{const a=checklist(r);return {pass:a.filter(m=>m.state==='pass').length,fail:a.filter(m=>m.state==='fail').length,unknown:a.filter(m=>m.state==='unknown').length+(a.length?0:5),manual:a.filter(m=>m.state==='manual').length,total:a.length?a.filter(m=>m.state!=='manual').length:5}};
const strictCount=c=>c.pass+'/'+c.total+(c.manual?' · '+c.manual+'项行业复核':'');
const qualityPill=(s,words=qualityStates)=>`<span class="pill ${s==='pass'?'focus':s==='fail'?'review':'rest'}">${words[s]||'待研究'}</span>`;
function manualCount(r){
 const x=S.research?.[r.code]||{};
 return Object.keys(qualityLabels).filter(k=>x.judgments?.[k]?.status==='pass'&&x.judgments[k].note?.trim()).length+(finite(x.growth)&&x.growth>=5&&x.growth_note?.trim()?1:0);
}
const industryName={bank:'银行',ordinary:'普通企业',utility:'公用事业',cyclical:'周期行业',manual:'其他金融/待确认'};
function assessmentPanel(r){
 const a=r.assessment;
 if(!a)return '<div class="hint">稳健红利评价尚无新版数据，请同步候选池；不回填旧历史。</div>';
 const factors=Object.values(a.factors);
 return `<div class="section"><h3>稳健红利评价 · ${finite(a.score)?fmt(a.score,1)+' 分':'待补数据'}</h3>
 <div class="hint">${esc(industryName[a.kind]||'待确认')} · 财报 ${esc(a.report||'未知')} · 权重覆盖 ${a.coverage}%<br>各项为研究锚点，不代表预期收益或买入信号；缺数据不补零，少于5个同行业有效标的只采用绝对评分。原有分区不变。</div>
 ${a.review.length?`<div class="hint risk">待复核：${a.review.map(esc).join(' · ')}</div>`:''}
 ${factors.map(f=>`<div class="section"><div class="between"><b>${esc(f.label)} · ${f.weight}%</b><b>${finite(f.score)?fmt(f.score,1):'待补数据'}</b></div><small>绝对分 ${finite(f.absolute)?fmt(f.absolute,1):'—'} · 有效同行样本 ${f.peers} · ${finite(f.percentile)?'同行百分位 '+fmt(f.percentile,1)+'（30%）':'未使用同行排名'}</small><div class="scroll"><table><thead><tr><th>指标 / 研究口径</th><th>实际值</th><th>研究分</th></tr></thead><tbody>${f.items.map(x=>`<tr><td class="left"><b>${esc(x.label)}</b><br><small>${esc(x.note)}</small></td><td>${finite(x.value)?fmt(x.value,2)+' '+esc(x.unit):'—'}</td><td>${finite(x.score)?fmt(x.score,1):'待补数据'}</td></tr>`).join('')}</tbody></table></div></div>`).join('')}</div>`;
}
function steadyView(){
 const find=qualitySearch.trim().toUpperCase();
 const rows=S.rows.filter(r=>(!find||(r.code+r.name).toUpperCase().includes(find))&&(qualityFilter==='all'||qualityFilter==='review'&&r.assessment?.review?.length||qualityFilter==='unknown'&&!finite(r.assessment?.score)||qualityFilter==='scored'&&finite(r.assessment?.score))).sort((a,b)=>(b.assessment?.score??-1)-(a.assessment?.score??-1));
 const fields=['distribution','fundamentals','valuation','risk'];
 modal('稳健红利评价',`<div class="hint">新默认：按行业财务安全和分红持续性评价，原严选、四因子评分及风控分区保留。分数不是买入信号，暂未经过历史回测。</div>
 <div class="actions">${btn('qualityStrict','切换严选检查',null,'btn')}</div>
 <form data-op="qualityFilter"><div class="formgrid"><label>搜索<input name="q" value="${esc(qualitySearch)}" placeholder="名称 / 代码" maxlength="30"></label><label>研究状态<select name="filter">${[['all','全部'],['scored','已有分数'],['review','待复核'],['unknown','待补数据']].map(([v,t])=>`<option value="${v}" ${qualityFilter===v?'selected':''}>${t}</option>`).join('')}</select></label></div><div class="actions"><button class="btn primary" type="submit">筛选</button></div></form>
 <div class="scroll"><table><thead><tr><th>股票</th><th>行业</th><th>稳健分</th><th>分红 30%</th><th>财务 25%</th><th>估值 25%</th><th>低波 20%</th><th>研究状态</th><th>原分区</th></tr></thead><tbody>${rows.map(r=>{const a=r.assessment;return `<tr><td class="left">${btn('qualityDetail',esc(r.name)+' · '+esc(r.code),null,'link',byCode(r))}</td><td>${esc(industryName[a?.kind]||r.sector)}</td><td>${finite(a?.score)?fmt(a.score,1):'—'}</td>${fields.map(k=>`<td>${finite(a?.factors[k]?.score)?fmt(a.factors[k].score,1):'—'}</td>`).join('')}<td>${a?.review.length?'待复核':finite(a?.score)?'有分数':'待补数据'}</td><td>${badge(r)}</td></tr>`}).join('')}</tbody></table></div><p>显示 ${rows.length} 只。点击查看具体数值、权重及待复核原因。</p>`,true);
}
function qualityView(){
 if(qualityMode==='steady')return steadyView();
 const find=qualitySearch.trim().toUpperCase();
 const rows=S.rows.filter(r=>{
   const c=qualityCounts(r);
   return (!find||(r.code+r.name).toUpperCase().includes(find))&&(qualityFilter==='all'||qualityFilter==='pass'&&c.total>0&&c.pass===c.total&&!c.manual||qualityFilter==='fail'&&c.fail>0||qualityFilter==='unknown'&&(c.unknown>0||c.manual>0));
 }).sort((a,b)=>qualityCounts(b).pass-qualityCounts(a).pass||qualityCounts(a).fail-qualityCounts(b).fail||a.code.localeCompare(b.code));
 const head=`<div class="hint">独立检查表，不改变四因子评分。量化指标是候选研究假设，不是买入信号；行业例外和缺数据不计通过。不适用项目不计分母。任何待复核项仍需查看原因。${ref()?'当前仅有原站参考快照，请先同步数据。':''}</div><div class="actions">${btn('qualitySteady','返回稳健评价',null,'btn')}</div><form data-op="strictPrefs"><div class="formgrid">${Object.entries({roe:'ROE 最低(%)',pe:'PE 最高(倍)',debt:'负债率最高(%)',yield:'股息率最低(%)'}).map(([k,l])=>`<label>${l}<input type="number" min="0.1" max="100" step="0.1" name="${k}" value="${strictPrefs[k]}" required></label>`).join('')}</div><small>严选阈值仅保存在当前浏览器，与稳健评价及原分区独立；FCF逐年覆盖仍为原规则。</small><div class="actions">${btn('strictReset','恢复默认',null,'btn')}<button class="btn" type="submit">应用严选阈值</button></div></form>
  <form data-op="qualityFilter"><div class="formgrid"><label>搜索<input name="q" value="${esc(qualitySearch)}" placeholder="名称 / 代码" maxlength="30"></label><label>量化状态<select name="filter">${[['all','全部'],['pass','五项均达标'],['fail','含未达标'],['unknown','缺数据 / 行业复核']].map(([v,t])=>`<option value="${v}" ${qualityFilter===v?'selected':''}>${t}</option>`).join('')}</select></label></div><div class="actions"><button class="btn primary" type="submit">筛选</button></div></form>`;
 const cells=rows.map(r=>{
   const c=qualityCounts(r),a=checklist(r),map=Object.fromEntries(a.map(m=>[m.key,m]));
   return `<tr><td class="left">${btn('qualityDetail',esc(r.name)+' · '+esc(r.code),null,'link',byCode(r))}</td>
     ${['roe','pe','debt','yield','fcf'].map(k=>`<td>${map[k]?qualityPill(map[k].state):'—'}</td>`).join('')}
     <td>${strictCount(c)}</td><td>${manualCount(r)}/5</td><td>${badge(r)}</td></tr>`;
 }).join('');
 modal('优质红利股检查表',head+`<div class="scroll"><table><thead><tr><th>股票</th><th>ROE</th><th>PE</th><th>负债</th><th>股息</th><th>自由现金流</th><th>量化达标</th><th>人工支持</th><th>原分区</th></tr></thead><tbody>${cells}</tbody></table></div><p>显示 ${rows.length} 只。点击股票记录行业、商业质量和未来十年增长假设。</p>`,true);
}
function qualityDetail(r){
 const c=r.quality_check, x=S.research?.[r.code]||{}, list=checklist(r), canEdit=!preview&&!past(), count=qualityCounts(r);
 const n=(v,k)=>finite(v)?fmt(v,k):'—';
 const measure=(m)=>m.value==null?'—':m.key==='pe'?fmt(m.value,2)+' 倍':pct(m.value);
 const rows=list.map(m=>`<tr><td class="left"><b>${esc(m.label)}</b><br><small>${esc(m.note)}</small></td><td>${measure(m)}</td><td>${esc(m.target)}</td><td>${qualityPill(m.state)}</td></tr>`).join('');
 const cash=c?.cashflow?.map(v=>`<tr><td>${v.year}</td><td>${finite(v.cfo)?fmt(v.cfo/1e8,2):'—'}</td><td>${finite(v.capex)?fmt(v.capex/1e8,2):'—'}</td><td>${finite(v.fcf)?fmt(v.fcf/1e8,2):'—'}</td><td>${finite(v.dividend_est)?fmt(v.dividend_est/1e8,2):'—'}</td><td>${qualityPill(v.state)}</td></tr>`).join('')||'';
 const judgments=Object.entries(qualityLabels).map(([k,l])=>{
  const v=x.judgments?.[k]||{status:'unknown',note:''};
  return `<div class="section"><div class="between"><b>${l}</b>${qualityPill(v.status,manualStates)}</div><label class="block">判断<select name="${k}_status">${Object.entries(manualStates).map(([a,b])=>`<option value="${a}" ${a===v.status?'selected':''}>${b}</option>`).join('')}</select></label><label class="block">研究依据（例如报告、业务事实、反面证据）<textarea name="${k}_note" rows="3" maxlength="300">${esc(v.note)}</textarea></label></div>`;
 }).join('');
 const growth=`<div class="section"><h3>未来10年利润年均增长假设</h3><div class="hint">人工输入基准情景（目标 ≥5%），不使用历史增长替代未来预测；未输入或无证据不计达标。</div><label class="block">年均增长率 (%)<input name="growth" type="number" min="-99" max="100" step="any" value="${esc(x.growth??'')}" placeholder="未研究"></label><label class="block">假设依据<textarea name="growth_note" rows="3" maxlength="300">${esc(x.growth_note??'')}</textarea></label></div>`;
 modal('优质检查 · '+r.name,`<div class="between"><b>${esc(r.code)} · 严选 ${strictCount(count)} · 人工支持 ${manualCount(r)}/5</b>${btn('quality','返回检查表',null,'link')}</div>
 <div class="hint">${c?'行情日期 '+esc(c.date)+' · 财报 '+esc(c.report??'未知'):'此股票尚无新版量化资料，请同步候选池。'}<br>行业长期需求、商业模式、管理层和护城河必须独立查证，财务指标达标不表示未来回报确定。</div>
 ${r.risks?.length?`<div class="hint risk">原四因子待复核：${r.risks.map(esc).join(' · ')}</div>`:''}
 ${assessmentPanel(r)}
 ${rows?`<div class="scroll"><table><thead><tr><th>量化项</th><th>实际值</th><th>基准</th><th>判断</th></tr></thead><tbody>${rows}</tbody></table></div>`:''}
 ${cash?`<div class="section"><h3>五年自由现金流与估算派息（亿元）</h3><div class="scroll"><table><thead><tr><th>年度</th><th>经营净现金流</th><th>资本开支</th><th>自由现金流</th><th>估算全部派息</th><th>覆盖</th></tr></thead><tbody>${cash}</tbody></table></div><div class="hint">年度自由现金流按经营净现金流减购建长期资产支付现金，派息按该年已除息每股税前金额×来源总股本粗估，含特别分红，非实际现金支付。近三年逐年检查；金融行业不直接套用。</div></div>`:''}
 <div class="section"><h3>历史利润增长（仅参考）</h3><div class="stack">${textPair('3年利润 CAGR',pct(c?.history3))}${textPair('5年利润 CAGR',pct(c?.history5))}</div><small>${c?.cagr_end?'截止 '+esc(c.cagr_end)+' 财年':'年报资料待同步'} · 不是未来10年预测。</small></div>
 ${canEdit?form('research',`<input type="hidden" name="code" value="${esc(r.code)}"><h3>人工研究检查</h3>${judgments}${growth}<small>${x.updated?'上次记录 '+esc(x.updated.slice(0,16).replace('T',' ')):'尚无研究记录'} · 只保存在本机 NAS。</small>`,'保存研究'):'<p>历史截面不读取当前人工研究结论。</p>'}`,true);
}
function operatingPanel(r,full=true){
 const o=r.operating;
 if(!o)return '<div class="section"><h3>经营趋势</h3><div class="hint">历史版本截面未包含最新季度指标；重新同步当前候选池后查看，不回写历史截面。</div></div>';
 if(!o.period)return '<div class="section"><h3>经营趋势</h3><div class="hint risk">财报数据暂不足，不能判断经营趋势。</div></div>';
 const m=o.metrics||{}, items=[['revenue','营业总收入'],['profit','归母净利润'],['deduct','扣非归母净利润'],['cash','经营现金流净额']];
 const amount=v=>finite(v)?fmt(v/1e8,2)+' 亿':'—';
 const change=v=>`<span class="${finite(v)&&v<0?'warn':''}">${pct(v,2)}</span>`;
 const status=o.status==='review'?'待复核':'未触发经营复核规则';
 const rows=items.map(([k,l])=>`<tr><td class="left">${l}</td><td>${amount(m[k]?.ytd)}</td><td>${change(m[k]?.ytd_yoy)}</td><td>${amount(m[k]?.quarter)}</td><td>${change(m[k]?.quarter_yoy)}</td><td>${amount(m[k]?.ttm)}</td></tr>`).join('');
 const compact=`<div class="stack">${textPair('最新单季扣非同比',change(m.deduct?.quarter_yoy))}${textPair('累计扣非同比',change(m.deduct?.ytd_yoy))}${textPair('累计经营现金流同比',change(m.cash?.ytd_yoy))}${textPair('常规派息 / 滚动利润',pct(o.payout))}</div>`;
 return `<div class="section"><div class="between"><h3>经营趋势</h3><span class="pill ${o.status==='review'?'review':'rest'}">${status}</span></div><small>报告期 ${esc(o.period)} · 披露 ${esc(o.notice)}</small>${full?`<div class="scroll"><table><thead><tr><th>指标</th><th>累计</th><th>同比</th><th>单季</th><th>同比</th><th>近12月</th></tr></thead><tbody>${rows}</tbody></table></div><div class="stack">${textPair('折算滚动每股归母利润',finite(o.earnings_per_share)?fmt(o.earnings_per_share,3)+' 元':'—')}${textPair('常规派息 / 滚动利润',pct(o.payout))}${textPair('全部派息 / 滚动利润',pct(o.gross_payout))}${textPair('常规派息 / 滚动经营现金流',pct(o.cash_payout))}</div>`:compact}
 ${o.notes?.length?`<div class="hint">${o.notes.map(esc).join(' · ')}</div>`:''}
 ${full?`<div class="hint">独立风险复核，不改变四因子评分。单季由同年度累计差计算；基期非正时只显示金额。滚动每股值按最新财报总股本粗估，经营现金流并非自由现金流或可分配利润。金融企业现金流不适用普通企业阈值。</div>`:''}</div>`;
}
function extra(r){
 if(!valid(r))return '';
 if(ref())return `<div class="section"><p>参考股息率用原站展示的加权每股分红除以收盘价。原站未提供完整因子计算代码，分项四舍五入后与总分可能有差异。同步后改用已除息数据。</p>${btn('help','查看计算说明',null,'link')}</div>`;
 const tbl=(titles,arr)=>`<div class="scroll"><table><thead><tr>${titles.map(t=>`<th>${t}</th>`).join('')}</tr></thead><tbody>${arr.map(cols=>`<tr>${cols.map(c=>`<td>${c}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
 const events=data=>tbl(['除息日','报告期','税前元/股','计入元/股'],data.map(x=>[x.date,x.period,fmt(x.cash,3),x.special?'特别项剔除':x.adjusted==null?'待除息':fmt(x.adjusted,3)]));
 return operatingPanel(r)+`<div class="section"><div class="between"><h3>回撤与滚动持有</h3><small>前复权日线</small></div>${trend(r,true)}
 <div class="stack">${textPair('最大回撤起止',r.peak?`${r.peak} → ${r.trough}`:'无回撤')}${textPair('最近 250 个交易日涨跌',pct(r.change))}${textPair('滚动 250 日亏损窗口',`${r.losses} / ${r.periods}`)}${textPair('最差窗口收益',pct(r.worst))}</div>
 <div class="hint">${r.first} 至 ${r.asof}。逐交易日移动，窗口高度重叠。仅比较个股前复权价格，不含税费，不代表策略回测或未来亏损概率。</div></div>
 <div class="section"><h3>分红稳定性</h3>${tbl(['财年','年报披露','常规派息/股','EPS','ROE'],r.annual.map(x=>[x.year,x.notice,fmt(x.dps,3),fmt(x.eps),pct(x.roe)]))}
 <div class="stack">${textPair('末年粗估支付率',pct(r.payout))}${textPair('可持续原始分',fmt(r.stability_raw,2))}${textPair('近 365 天含特别分红合计',fmt(r.gross,3)+' 元/股')}</div></div>
 ${r.future.length?`<div class="section"><h3>待除息 · 未计入</h3>${events(r.future)}</div>`:''}
 <div class="section"><h3>已除息记录</h3><small>每股金额按送转调整，最多列 16 条，超过 365 天的记录不计入当前股息率。</small>${events(r.paid)}
 <p>${esc(r.price_source||'历史截面未记录行情来源')} · 东方财富分红与财报。<a target="_blank" rel="noreferrer" href="https://data.eastmoney.com/yjfp/detail/${r.code}.html">核对分红记录 ↗</a></p></div>`;
}


function modal(title,body,wide=false){
 const d=$('modal');
 d.className=wide?'wide':'';
 d.innerHTML=`<div class="between dhead"><h2 id="modalTitle">${esc(title)}</h2>${btn('close','','x','ico flat','aria-label="关闭"')}</div><div class="dinner">${body}<div class="error" role="alert" id="formError"></div></div>`;
 d.setAttribute('aria-labelledby','modalTitle');
 if(!d.open)d.showModal();
 d.scrollTop=0;
}
const field=(label,key,value,min=0,max=100,step=1)=>`<label>${label}<input type="number" required name="${key}" min="${min}" max="${max}" step="${step}" value="${esc(value)}"></label>`;
const form=(op,body,ok='保存')=>`<form data-op="${op}">${body}<div class="actions">${btn('close','取消')}<button type="submit" class="btn primary">${ok}</button></div></form>`;
function config(){
 const x=S.cfg;
 modal('评分设置',form('config',`<div class="between"><h3>因子权重</h3><span class="small" id="sum">合计 100%</span></div>
 <div class="formgrid">${labels.map((s,i)=>field(s+' (%)','w'+i,x.weights[i])).join('')}</div>
 <div class="row">${btn('balanced','稳健权重',null,'btn')}${btn('classic','原站权重',null,'btn')}${btn('help','计算说明',null,'link right')}</div>
 <div class="section"><h3>分区与风险复核</h3><div class="formgrid">${field('重点区名额','top',x.top,1,50)}${field('缓冲区名额','buffer',x.buffer,0,50)}${field('重点区每行业上限','cap',x.cap,1,50)}${field('可持续分下限','floor',x.floor)}${field('最大回撤阈值 (%)','limit',x.limit,1,100)}</div></div>
 <div class="hint">修改会重算当前本地排名。原站参考值和已归档的历史截面保持不变。选择原站权重只更改四个百分比。${preview?'预览版不保存更改。':''}</div>`));
 if(preview){const save=$('modal').querySelector('[type=submit]');save.textContent='仅预览';save.disabled=true;save.style.cursor='default'}
}
function holdings(r,chooser=false){
 const h=holding(r);
 const pick=chooser?`<label class="block">选择股票<select name="code" id="pickCode">${S.rows.map(x=>`<option value="${x.code}" ${r.code===x.code?'selected':''}>${esc(x.name)} · ${x.code}</option>`).join('')}</select></label>`:`<input type="hidden" name="code" value="${r.code}"><h3>${esc(r.name)} <small>${r.code}</small></h3>`;
 modal('持仓记录',form('holding',`${pick}<div class="formgrid">${field('持股数（股）','qty',h?.qty??'',0,100000000)}${field('每股成本（元，保留 4 位）','cost',h?.cost??'',0,1000000,'any')}</div><div class="hint">仅记录当前股数和平均成本，不连接券商。持股数填 0 会移除此笔持仓。持仓保存在 NAS，同一服务的访问者共享。</div>`));
}
function stock(r){
 modal(r?'编辑股票':'添加沪深 A 股',form('stock',`
 <div class="stack"><label class="block">证券代码<input name="code" inputmode="numeric" maxlength="6" pattern="[0-9]{6}" placeholder="例如 601919" value="${r?.code||''}" ${r?'readonly':''} required></label><label class="block">名称<input name="name" maxlength="20" placeholder="例如 中远海控" value="${esc(r?.name)}" required></label><label class="block">行业<input name="sector" list="industries" required maxlength="20" value="${esc(r?.sector)}" placeholder="选择或输入行业"></label><datalist id="industries">${unique(S.rows.map(x=>x.sector)).map(v=>`<option value="${esc(v)}"></option>`).join('')}</datalist></div>
 <div class="hint">新股票在下次同步后参与排名。仅支持沪深 A 股，行业由你指定，名称以行情返回为准。</div>`));
}
// 初筛独立于当前排名；阈值只作用于已下载的全市场截面，不重复请求行情。
let screenQuery={rate:'3',cap:'100',years:'3',q:'',show:'eligible',source:'all',page:'1'},screenData=null,screenTimer,screenRequest=0;
async function openScreen(initial=false){
 clearTimeout(screenTimer);
 if(initial)modal('全市场红利初筛','<p>正在读取缓存…</p>',true);
 const id=++screenRequest;
 try{
  const data=await api('screen?'+new URLSearchParams(screenQuery));
  if(id!==screenRequest||!$('modal').open||$('modalTitle').textContent!=='全市场红利初筛')return;
  screenData=data;drawScreen();
  if(data.job.running)screenTimer=setTimeout(()=>openScreen(),2500);
 }catch(e){if(id===screenRequest&&$('modal').open&&$('modalTitle').textContent==='全市场红利初筛'){
  $('formError').textContent=e.message;
  if(screenQuery.source!=='all'){screenQuery.source='all';screenQuery.page='1';setTimeout(()=>openScreen(),1500)}
 }}
}
function drawScreen(){
 const d=screenData,q=screenQuery,job=d.job,refNames={'000015':'上证红利50','000922':'中证红利100'};
 const refs=Object.entries(refNames).map(([k,label])=>{
  const r=d.refs[k];
  return `<span class="pill ${r&&!r.error?'focus':'rest'}">${label} · ${r?.error?'未获取':r?esc(r.day)+' · '+r.covered+'/'+r.count+'只覆盖':'待获取'}</span>`;
 }).join(' ');
 const filters=`<form data-op="screenFilter"><div class="formgrid">${field('最低常规股息率(%)','rate',q.rate,0,30,'any')}${field('最低总市值(亿元)','cap',q.cap,0,100000,'any')}${field('连续分红财年','years',q.years,0,3)}<label>代码 / 名称<input name="q" value="${esc(q.q)}" maxlength="30" placeholder="例如 601919"></label>
 <label>参考范围<select name="source"><option value="all">全部沪深 A 股</option>${Object.entries(refNames).map(([k,l])=>`<option value="${k}" ${q.source===k?'selected':''} ${!d.refs[k]||d.refs[k].error?'disabled':''}>${l}</option>`).join('')}</select></label>
 <label>显示<select name="show"><option value="eligible" ${q.show==='eligible'?'selected':''}>仅通过初筛</option><option value="all" ${q.show==='all'?'selected':''}>含未通过股票</option></select></label></div>
 <div class="actions"><button type="submit" class="btn primary">筛选 / 搜索</button></div></form>`;
 const rows=d.rows.map(r=>`<tr><td><input aria-label="选择 ${esc(r.name)}" type="checkbox" name="screenCode" value="${r.code}" ${r.selected||job.running?'disabled':''}></td><td><b>${esc(r.name)}</b><small> ${r.code}</small><br><small>${esc(r.sector)}</small></td><td>${pct(r.rate)}</td><td>${fmt(r.cap,0)}</td><td>${r.years??'—'}</td><td>${fmt(r.pe,1)}</td><td>${r.indexes.map(k=>refNames[k]).join(' · ')||'—'}</td><td>${r.selected?'已在池中':r.why.length?esc(r.why.join(' · ')):'通过'}</td></tr>`).join('');
 const pageButtons=d.total?`<div class="between space"><span>共 ${d.total} 只 · 第 ${d.page}/${Math.ceil(d.total/50)} 页</span><div class="row">${btn('screenPrev','上一页',null,'btn',d.page<=1?'disabled':'')}${btn('screenNext','下一页',null,'btn',d.page*50>=d.total?'disabled':'')}</div></div>`:'';
 const summary=d.day?`<div class="hint">收盘日 ${esc(d.day)} · 沪深覆盖 ${d.scanned} 只 · 按当前阈值通过 ${d.eligible} 只 · 候选池 ${d.pool_count}/100<br>批量行情 ${d.input_count} 条 · 分红 ${d.dividend_count} 条。指数数据独立于筛选，未获取不代表不属于指数。</div>`:'<div class="hint">尚无初筛截面，点击扫描。使用一次批量行情和多年分红数据，不逐只请求全量财报。</div>';
 modal('全市场红利初筛',`<div class="between"><b>${job.running?esc(job.stage):job.error?esc(job.stage):'收盘后手动更新'}</b>${btn('screenScan',job.running?'扫描中…':'扫描全市场','refresh','btn primary',job.running?'disabled':'')}</div>
 ${job.error?`<div class="hint risk">${esc(job.error)}</div>`:''}${summary}<div class="row space">${refs}</div>${filters}
 <div class="hint">初筛使用过去365天常规分红、连续财年分红、正 PE(TTM) 与市值；不等于完整四因子评分。输入股票代码可显示未通过原因。选中的股票才加入候选池，原自选和持仓不变。</div>
 ${rows?`<div class="scroll"><table><thead><tr><th>选择</th><th>股票</th><th>股息率</th><th>市值(亿)</th><th>连续年</th><th>PE TTM</th><th>指数参考</th><th>初筛结果</th></tr></thead><tbody>${rows}</tbody></table></div>${pageButtons}<div class="actions">${btn('screenAdd','加入选中股票','plus','btn primary',job.running?'disabled':'')}</div>`:d.day?'<p>当前条件没有匹配的股票。</p>':''}`,true);
}
function logs(){
 modal('同步记录',`<div class="between"><b>${preview?'离线参考':S.auto?'工作日 '+esc(S.schedule)+' 自动同步':'仅手动同步'}</b><small>北京时间</small></div>
 <div class="hint">腾讯前复权日线优先，异常时使用东方财富前复权；东方财富分红明细与财务指标。行情日期一致且覆盖至少 80% 的候选池时保存截面。<br>${S.at?'当前截面保存于 '+S.at.slice(0,16).replace('T',' '):'尚无本地截面，当前展示原站参考快照。'}</div>
 <div class="stack">${S.logs.map(l=>`<div class="entry"><div class="between"><b class="${l.ok?'green':'warn'}">${l.ok?'完成':'未发布'} · ${l.count}/${l.total}</b><small>${l.at.slice(0,19).replace('T',' ')}</small></div><div>${esc(l.message)}</div>${Object.keys(l.errors).length?`<details><summary>查看缺失原因</summary>${Object.entries(l.errors).map(([c,m])=>`<div>${esc(c)}　${esc(m)}</div>`).join('')}</details>`:''}</div>`).join('')||'<p>暂无同步记录。</p>'}</div>${preview?'':btn('refresh','手动同步','refresh','btn fill space',S.job.running?'disabled':'')}`);
}
function help(){
 modal('数据与算法',`<div class="notes">
 <div><b>原站快照</b><br>取自 <a href="https://37ou2pgnvwvljmrvzzp.traesite.cn/" target="_blank" rel="noreferrer">红利候选池 ↗</a> 的 2026-12-29 公开数值，仅供对照。基于显示精度重算股息率，可能相差 0.01 个百分点。原站最新年与上一年按 9∶1 加权，部分子项算法未披露。其分数不参与本地排名。</div>
 <div><b>本地股息率</b><br>把收盘日前 365 天内已实施且已除息的税前常规派息按送转调整后相加，再除以收盘价。每 10 股金额先除以 10。按方案文字识别特别、特殊、一次性分红，含这些标记的整笔剔除，未标明的可能漏判。待除息另列。股息率上升也可能源于股价下跌。</div>
 <div><b>可持续与盈利质量</b><br>每年 9 月起使用上一财年，之前使用上上财年，往前取三个完整财年。可持续原始分由分红连续度（40）、相邻财年最差保留率（40，最高 100%）和支付率覆盖（20，正支付率不超过 65% 得满分，否则按 65% 除以支付率折算）构成。年度常规派息除以基本 EPS 粗估支付率。质量取三年平均加权 ROE，跨行业对比须谨慎。</div>
 <div><b>低波与回撤</b><br>近 60 个交易日的前复权日涨跌幅样本标准差乘以 √252，数值越低得分越高。回撤按最近 251 个收盘价相对窗口内此前峰值的最大跌幅计算。</div>
 <div><b>排名与分区</b><br>各因子在有效池中按平均名次除以样本数转为百分位，再按权重求和。三年常规分红不连续、末年降幅超过 20%、支付率超 100%、盈利非正、无常规派息、送转需核对、风险简称、目标年仍待除息、可比标的少于 5 只或触及自定门槛，均列入待复核。重点区按分数从高到低并限制行业数量，其余按顺序进入缓冲与观察。分区不代表交易指令。</div>
 <div><b>经营趋势复核</b><br>用截至收盘已公告的最近财报，计算累计、单季及滚动12个月经营指标。总收入累计降幅达到10%或单季度15%、归母/扣非累计降幅达到15%或单季25%、最新单季或滚动净利润非正、普通企业累计经营现金流降幅达到30%或滚动现金流非正、常规派息超过滚动利润或普通企业现金流折算值等均列为待复核。数据缺项或滞后需人工核对。金融企业现金流独立解释；不改变原四因子权重。</div><div><b>历史截面</b><br>只在同步成功时保存当日结果。同日重复同步保留最后通过校验的一份。历史按当时配置展示，不用今天的成分股倒推过去。</div>
 <div><b>持仓口径</b><br>市值按收盘价计算，盈亏不含税费或已收红利。估算使用当前股数乘历史每股分红，未核对股权登记日持股，不代表真实到账或未来收益。</div></div>`,true);
}
function exportCSV(){
 const meta=[['code','代码'],['name','名称'],['sector','行业'],['rank','排名'],['tier','分区'],['close','收盘价'],['price_source','日线来源'],['dps',ref()?'加权每股分红':'常规每股分红'],['rate','股息率(%)'],['score','综合分'],...factors.map((k,i)=>[k,labels[i]+'分']),['dd','最大回撤(%)'],['sigma','年化波动(%)'],['roe','三年平均ROE(%)'],['trendDate','经营报告期'],['trendState','经营趋势'],['trendChange','单季扣非同比(%)'],['trendYTD','累计扣非同比(%)'],['trendCash','经营现金流累计同比(%)'],['trendPayout','滚动常规派息覆盖比(%)'],['qualityPE','滚动粗估PE'],['qualityDebt','资产负债率(%)'],['qualityFCF','FCF覆盖状态'],['qualityPass','量化达标数'],['steadyScore','稳健红利分'],['steadyCoverage','稳健指标覆盖权重(%)'],['risks','复核原因']];
 if(port())meta.push(['qty','持股数'],['cost','成本价'],['market','市值'],['cash','分红估算']);
 const quote=x=>{const s=String(x??'');return '"'+(typeof x==='string'&&/^[\s]*[=+\-@]/.test(s)?"'":'')+s.replace(/"/g,'""')+'"'};
 const arr=[['日期','来源','权重',...meta.map(x=>x[1])],...filtered().map(r=>[S.date,ref()?'参考快照':'本地同步',S.active.weights.join('/'),...meta.map(([k])=>{const x=val(r,k);return k==='tier'?tierName(x):k==='risks'?x.join(' / '):finite(x)?+x.toFixed(6):x})])];
 const a=document.createElement('a');a.download=`拾息-${port()?'持仓':'候选池'}-${S.date}.csv`;a.href=URL.createObjectURL(new Blob(['\ufeff'+arr.map(r=>r.map(quote).join(',')).join('\r\n')],{type:'text/csv;charset=utf-8'}));a.click();setTimeout(()=>URL.revokeObjectURL(a.href),1000);
}


function sumWeights(){
 const sum=total([0,1,2,3],i=>Number(document.querySelector(`[name=w${i}]`).value));
 $('sum').textContent='合计 '+sum+'%';$('sum').className=sum===100?'small green':'small bad';
}
async function toTab(k){
 tab=k;reset();
 if(S?.historic||past()||!S)return load();
 render();
}
document.addEventListener('input',ev=>{
 if(ev.target.id==='search'){search=ev.target.value;drawTable()}
 if(ev.target.name?.match(/^w[0-3]$/))sumWeights();
});
document.addEventListener('change',ev=>{
 const el=ev.target;
 if(el.id==='sector'){sector=el.value;drawTable()}
 if(el.id==='dateChoice'){reset();load(el.value)}
 if(el.id==='pickCode')holdings(getRow(el.value),true);
});
document.addEventListener('keydown',ev=>{
 const dot=ev.target.closest?.('[data-point]');
 if(dot&&['Enter',' '].includes(ev.key)){ev.preventDefault();selectRow(dot.dataset.point)}
});
function selectRow(code){
 selection=code;drawTable();
 if(narrow())modal('个股详情',details(getRow(code),true),true);
}
document.addEventListener('click',async ev=>{
 const a=ev.target.closest('button,[data-row],[data-point]');
 if(!a||a.disabled)return;
 const d=a.dataset, act=d.do, r=S?getRow(d.code||selection):null;
 if(d.tab)return toTab(d.tab);
 if(!S&&act!=='retry')return;
 if(d.tier){tier=d.tier;render();return}
 if(d.view){view=d.view;render();return}
 if(d.sort){direction=d.sort===sortKey?-direction:['name','rank','sector'].includes(d.sort)?1:-1;sortKey=d.sort;drawTable();return}
 if(d.row||d.point)return selectRow(d.row||d.point);
 try{
  switch(act){
   case 'retry':return load();
   case 'clear':reset();render();break;
   case 'close':$('modal').close();break;
   case 'config':config();break;
   case 'balanced':case 'classic':
    (act==='balanced'?[35,30,20,15]:[50,20,20,10]).forEach((v,i)=>document.querySelector(`[name=w${i}]`).value=v);sumWeights();break;
   case 'help':help();break;
   case 'logs':logs();break;
   case 'toPool':return toTab('pool');
   case 'detail':selection=r.code;drawTable();modal('个股详情',details(r,true),true);break;
   case 'holding':holdings(r);break;
   case 'choose':holdings(S.rows[0],true);break;
   case 'edit':stock(r);break;
   case 'add':stock();break;
   case 'quality':return qualityView();
   case 'qualitySteady':qualityMode='steady';qualityFilter='all';return qualityView();
   case 'qualityStrict':qualityMode='strict';qualityFilter='all';return qualityView();
   case 'strictReset':strictPrefs={...strictDefaults};try{localStorage.removeItem('desk.strictPrefs')}catch{}return qualityView();
   case 'qualityDetail':return qualityDetail(r);
   case 'screen':return openScreen(true);
   case 'screenScan':
    a.disabled=true;
    try{await api('screen/scan',{});await openScreen()}finally{a.disabled=false}
    break;
   case 'screenPrev':case 'screenNext':
    screenQuery.page=String(screenData.page+(act==='screenNext'?1:-1));return openScreen();
   case 'screenAdd':{
    const codes=[...$('modal').querySelectorAll('[name=screenCode]:checked')].map(x=>x.value);
    if(!codes.length)throw Error('请至少选择一只股票');
    a.disabled=true;
    try{
     const r=await api('screen/add',{codes,day:screenData.day});
     toast('已加入 '+r.added+' 只，下次同步后参与评分');
     await load();await openScreen();
    }finally{a.disabled=false}
    break;
   }
   case 'remove':modal('移出候选池',form('remove',`<p>确认移出 ${esc(r.name)}（${r.code}）？历史截面仍会保留。</p><input type="hidden" name="code" value="${r.code}">`,'确认移出'));break;
   case 'csv':exportCSV();break;
   case 'refresh':
    a.disabled=true;
    try{
     S.job=await api('refresh',{});
     $('modal').close();render();poll();
    }finally{a.disabled=false}
    break;
  }
 }catch(e){if($('modal').open)$('formError').textContent=e.message;else toast(e.message)}
});
document.addEventListener('submit',async ev=>{
 ev.preventDefault();
 const form=ev.target,op=form.dataset.op;
 const data=Object.fromEntries(new FormData(form));
 if(op==='screenFilter'){screenQuery={...data,page:'1'};return openScreen()}
 if(op==='strictPrefs'){const p=Object.fromEntries(Object.keys(strictDefaults).map(k=>[k,Number(data[k])]));if(!Object.values(p).every(n=>finite(n)&&n>0&&n<=100))return toast('阈值应为 0.1～100');strictPrefs=p;try{localStorage.setItem('desk.strictPrefs',JSON.stringify(p))}catch{}return qualityView()}
 if(op==='qualityFilter'){qualitySearch=data.q;qualityFilter=data.filter;return qualityView()}
 if(op==='research'){
  const payload={code:data.code,judgments:Object.fromEntries(Object.keys(qualityLabels).map(k=>[k,{status:data[k+'_status'],note:data[k+'_note']}])),growth:data.growth===''?null:Number(data.growth),growth_note:data.growth_note};
  const save=form.querySelector('button[type=submit]');save.disabled=true;
  try{await api('research',payload);await load();qualityDetail(getRow(payload.code));toast('研究记录已保存')}
  catch(e){$('formError').textContent=e.message}
  finally{save.disabled=false}
  return;
 }
 if(op==='config'){
  data.weights=[0,1,2,3].map(i=>Number(data['w'+i]));
  for(const k of ['top','buffer','cap','floor','limit'])data[k]=Number(data[k]);
  if(total(data.weights,x=>x)!==100){$('formError').textContent='四项权重合计应为 100%';return}
 }
 if(op==='holding'){data.qty=Number(data.qty);data.cost=Number(data.cost)}
 if(op==='stock'&&!form.elements.code.readOnly&&getRow(data.code)){$('formError').textContent='该股票已在候选池，请从详情中编辑。';return}
 const save=form.querySelector('button[type=submit]');save.disabled=true;
 try{
  await api(op,data);
  $('modal').close();
  const day=past()&&S.historic?S.date:'';
  if(op==='stock'||op==='remove'){reset();if(op==='stock')selection=data.code}
  await load(day);
  toast(op==='stock'?'已保存，下次同步后更新数据':'已保存');
 }catch(e){$('formError').textContent=e.message}
 finally{save.disabled=false}
});
async function checkUpdates(){
 if(document.hidden||!S||S.job.running||$('modal').open||document.activeElement?.id==='search')return;
 try{
  const job=await api('status');
  if(job.stamp!==S.job.stamp)await load(past()&&S.historic?S.date:'');else status();
 }catch(e){$('status').textContent='连接中断'}
}
if(!preview){
 setInterval(checkUpdates,60000);
 document.addEventListener('visibilitychange',checkUpdates);
}
load();
