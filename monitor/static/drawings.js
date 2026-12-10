'use strict';
const el=id=>document.getElementById(id);
const fmt=(n,d=0)=>n==null?'—':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:d});
const esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const NS='http://www.w3.org/2000/svg';
let rows=[];
function node(tag,attrs={},text){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;return n;}
function regression(points){
  if(points.length<2)return null;
  const mx=points.reduce((s,p)=>s+p.x,0)/points.length,my=points.reduce((s,p)=>s+p.y,0)/points.length;
  const xx=points.reduce((s,p)=>s+(p.x-mx)**2,0);if(!xx)return null;
  const slope=points.reduce((s,p)=>s+(p.x-mx)*(p.y-my),0)/xx;
  return {slope,intercept:my-slope*mx};
}
function selectedRows(){
  const query=el('drawing-search').value.toLowerCase(),depth=el('drawing-depth').value,seats=el('drawing-seats').value,basis=el('drawing-basis').value;
  return rows.filter(r=>(!query||[r.label,...r.sources.map(s=>s.name),r.length_mm,r.depth_mm].join(' ').toLowerCase().includes(query))&&
    (!depth||(depth==='unknown'?r.depth_mm==null:String(r.depth_mm)===depth))&&
    (!seats||(seats==='unknown'?r.seats==null:String(r.seats)===seats))&&(!basis||r.usage_basis===basis));
}
function comparisonCells(r){
  const c=r.one_c;
  if(!c)return '<td>Сопоставление недоступно</td><td>—</td>';
  if(!c.examples.length)return `<td class="drawing-one-c">—<small>${c.status==='insufficient_dimensions'?'Недостаточно размеров для поиска':'В сохранённой выборке не найдено'}</small></td><td>—</td>`;
  const groups=new Map();
  for(const item of c.examples){
    const key=JSON.stringify([item.specification,item.norm,item.width,item.depth,item.height,item.seats,item.comfort,item.fabric_code]);
    if(!groups.has(key))groups.set(key,{...item,orders:[]});
    groups.get(key).orders.push(item);
  }
  const signed=n=>(n>0?'+':n<0?'−':'')+fmt(Math.abs(n),3);
  const range=(values,format=n=>fmt(n,3))=>values.length===1?format(values[0]):`${format(values[0])} … ${format(values.at(-1))}`;
  const details=[...groups.values()].map(item=>`<div class="drawing-spec"><b>${esc(item.specification)} · ${fmt(item.norm,3)} пог. м</b><small>${esc(item.product)}</small><small>Длина ${fmt(item.width)} · глубина ${fmt(item.depth)} · высота ${fmt(item.height)} мм · мест: ${fmt(item.seats)}</small><small>${esc(item.comfort)} · ${esc(item.fabric)}</small><small>${item.orders.map(o=>`Заказ ${esc(o.order_number)} от ${esc((o.order_date??'').slice(0,10))}, строка ${fmt(o.line)}`).join('<br>')}</small></div>`).join('');
  const label=c.status==='dimensions_match'?'Совпали размеры и местность':'Кандидаты: не все параметры известны';
  const norms=c.norms_m;
  return `<td class="drawing-one-c"><b>${range(norms)}</b><small>${label}</small><small>Сопоставлено: ${c.match_basis.map(esc).join(', ')}</small><details><summary>Спецификации и заказы (${c.examples.length})</summary><p>Все найденные значения: ${norms.map(n=>fmt(n,3)).join('; ')} пог. м. Это примеры из сохранённой выборки.</p>${details}</details></td><td class="drawing-delta">${c.delta_m.length?`<b>${range(c.delta_m,signed)}</b><small>При совпадении версии изделия</small>`:`—<small>${esc(c.delta_reason)}</small>`}</td>`;
}
function usageCells(r){
  const a=r.usage_review;
  if(!a)return `<td class="num">${fmt(r.usage_m,3)}</td><td>Проверка не выполнена</td>`;
  const panels=a.layouts.map(p=>`<div class="drawing-spec"><b>${esc(p.title)}</b>${p.cloth.map(c=>`<small>${esc(c.text)} · объект ${esc(c.handle)}</small>`).join('')}<small>Размерные линии: длина ${fmt(p.dimension_length_mm,3)} мм; поперёк ${fmt(p.dimension_width_mm,3)} мм.</small><small>Габариты контуров: ${fmt(p.outline_length_mm,3)} × ${fmt(p.outline_width_mm,3)} мм.</small><small>Объекты CAD: ${p.dimensions.map(d=>esc(d.handle)).join(', ')}</small></div>`).join('');
  const alternatives=(a.alternatives??[]).map(v=>`<small>${esc(v.formula)} = ${fmt(v.total_m,3)} м${v.note?' · '+esc(v.note):''}</small>`).join('');
  return `<td class="num"><b>${fmt(r.usage_m,3)}</b><small>${r.usage_m==null?'Требует уточнения':'По подписям полотен'}</small></td><td class="drawing-usage"><details><summary>Основание расчёта</summary><p>${esc(a.reason)}</p>${alternatives}<small>Сумма подписей показанных полотен: ${fmt(a.displayed_panels_sum_m,3)} м.</small><small>Сумма продольных размерных линий: ${fmt(a.dimension_span_m,3)} м. Это габарит раскладок, не длина отрезаемых полотен.</small><small>${esc(a.scale_note)}</small>${panels}<p>${esc(a.limitation)}</p><small>Исходный разбор: подпись расхода ${fmt(r.declared_usage_m,3)} м; сумма полотен ${fmt(r.panel_total_m,3)} м. Исходные подписи сохранены в источнике.</small></details></td>`;
}
function renderTable(selected){
  el('drawing-table-count').textContent=`Записей: ${selected.length}`;
  el('drawing-rows').innerHTML=selected.map(r=>{
    const auditLabels={panel_sum:'Сумма подписей полотен',layout_sum:'Сумма показанных раскладок',alternatives:'Нужно выбрать комплект',fragment:'Часть общего комплекта',mixed_product:'Смешаны размеры изделий',geometry_only:'Есть только габариты раскладок',numbering:'Проверить нумерацию полотен',geometry_conflict:'Полотно не вмещает раскладку'};
    const status=r.conflicts.length?'Противоречие':auditLabels[r.usage_review?.status]??(r.usage_m==null?'Погонаж не установлен':r.partial?'Неполный комплект':'Предварительный расчёт');
    const details=r.evidence.map(e=>`<pre>${esc(e.raw_text)}</pre><small>Объект ${esc(e.handle??'—')}${e.association?' · '+esc(e.association):''}</small>`).join('');
    const source=r.sources.map(s=>`<a class="drawing-source" target="_blank" rel="noopener" href="https://disk.yandex.ru/client/disk/${encodeURIComponent(s.path.replace(/^disk:\//,''))}">${esc(s.name)}</a>`).join('<br>');
    const dimensionText=d=>`длина ${d.length_mm==null?'не указана':fmt(d.length_mm)+' мм'}; глубина ${d.depth_mm==null?'не указана':fmt(d.depth_mm)+' мм'}`;
    const comparison=(r.dimension_comparisons??[]).map(c=>`<div class="drawing-dimension-comparison"><small><b>В чертеже:</b> ${dimensionText(c.drawing)}</small><small><b>В имени файла:</b> ${dimensionText(c.filename)}</small>${r.dimension_comparisons.length>1?'<small>'+esc(c.source_name)+'</small>':''}</div>`).join('');
    return `<tr><td><b>${esc(r.label)}</b><small>${r.stage?esc(r.stage):''}${r.variant?' · вариант '+esc(r.variant):''}</small></td><td class="drawing-size">${fmt(r.length_mm)}</td><td class="drawing-size">${fmt(r.depth_mm)}${['pattern_accepted','pattern_unresolved'].includes(r.depth_source)?`<small>${r.depth_source==='pattern_unresolved'?'По подписи · расчёт требует проверки':'По лекалу'}</small><details><summary>Основание размера</summary><small>${esc(r.depth_evidence.method)}</small><small>${esc(r.depth_evidence.scale_note)}</small><small>Объекты CAD: ${r.depth_evidence.markers.map(m=>esc(m.handle_hex)).join(', ')}</small><small>${r.depth_evidence.original_depth_mm==null?'Принято пользователем; в исходной подписи глубина отсутствует.':r.depth_source==='pattern_unresolved'?'Размер из подписи; расчёт не подтверждён.':'Размер из подписи проверен расчётом по лекалу.'}</small></details>`:''}</td><td>${r.seats?fmt(r.seats)+' мест(а)':'Местность —'}${r.fabric_widths_mm?.length?'<small>Ширина полотна: '+r.fabric_widths_mm.map(v=>fmt(v)).join(' / ')+' мм</small>':''}</td>${usageCells(r)}${comparisonCells(r)}<td class="drawing-status ${r.conflicts.length?'drawing-warning':''}">${status}<small>${r.conflicts.map(esc).join('; ')}</small>${r.usage_review&&r.usage_m==null?'<small>'+esc(r.usage_review.reason)+'</small>':''}${comparison}</td><td><details><summary>Подписи и источник</summary>${details}<p>${esc(r.notes)}</p><p>${esc(r.dimensions_basis)} ${esc(r.construction_basis)}</p>${source}</details></td></tr>`;
  }).join('')||'<tr><td colspan="10">Нет изделий по выбранным условиям.</td></tr>';
}
function render(){
  const selected=selectedRows();renderTable(selected);
  el('records-count').textContent=fmt(selected.length);
  el('missing-count').textContent=fmt(selected.filter(r=>r.usage_m==null).length);
  el('conflicts-count').textContent=fmt(selected.filter(r=>r.conflicts.length).length);
  if(!['drawing-grid-x','drawing-grid-y'].every(id=>el(id).checkValidity()))return;
  const valid=selected.filter(r=>Number.isFinite(r.length_mm)&&r.length_mm>0&&Number.isFinite(r.usage_m)&&r.usage_m>0&&!r.partial&&(!r.conflicts.length||el('drawing-disputed').checked));
  const groups=new Map();
  for(const r of valid){const key=JSON.stringify([r.length_mm,r.usage_m]);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(r);}
  const points=[...groups.values()].map(group=>({x:group[0].length_mm,y:group[0].usage_m,group}));
  el('points-count').textContent=fmt(points.length);
  el('drawing-count').textContent=`Уникальных точек: ${points.length} · Записей на графике: ${valid.length} · Остались только в таблице: ${selected.length-valid.length}`;
  const svg=el('drawing-scatter');svg.replaceChildren();
  el('drawing-trend-summary').textContent='';el('drawing-point').textContent='Наведите на точку или нажмите на неё, чтобы увидеть изделие.';
  if(!points.length){svg.setAttribute('viewBox','0 0 960 500');svg.style.width='100%';svg.append(node('text',{x:480,y:240,'text-anchor':'middle',class:'drawing-chart-note'},'Нет достаточных данных для точек. Параметры доступны в таблице.'));return;}
  const sx=Number(el('drawing-grid-x').value),sy=Number(el('drawing-grid-y').value);
  let xmin=Math.floor(Math.min(...points.map(p=>p.x))/sx)*sx,xmax=Math.ceil(Math.max(...points.map(p=>p.x))/sx)*sx;
  if(xmin===xmax){xmin=Math.max(0,xmin-sx);xmax+=sx;}
  const ymax=Math.max(sy,Math.ceil(Math.max(...points.map(p=>p.y))/sy)*sy),nx=Math.round((xmax-xmin)/sx),ny=Math.round(ymax/sy);
  const W=Math.max(svg.parentElement.clientWidth,140+nx*48),H=Math.max(500,Math.min(1500,ny*12+100));
  const left=76,right=30,top=28,bottom=76,pw=W-left-right,ph=H-top-bottom;
  svg.style.width=W+'px';svg.style.height=H+'px';svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
  const x=v=>left+(v-xmin)/(xmax-xmin)*pw,y=v=>top+ph-(v/ymax)*ph;
  const labelStride=Math.max(1,Math.ceil(ny/35));
  for(let i=0;i<=ny;i++){const v=Number((i*sy).toFixed(8));svg.append(node('line',{x1:left,y1:y(v),x2:W-right,y2:y(v),class:'grid-line'}));if(i%labelStride===0||i===ny)svg.append(node('text',{x:left-12,y:y(v)+4,'text-anchor':'end',class:'tick-label'},fmt(v,2)));}
  for(let i=0;i<=nx;i++){const v=xmin+i*sx;svg.append(node('line',{x1:x(v),y1:top,x2:x(v),y2:top+ph,class:'grid-line'}),node('text',{x:x(v),y:top+ph+25,'text-anchor':'middle',class:'tick-label'},fmt(v)));}
  svg.append(node('line',{x1:left,y1:top+ph,x2:W-right,y2:top+ph,class:'axis-line'}),node('line',{x1:left,y1:top,x2:left,y2:top+ph,class:'axis-line'}),node('text',{x:left+pw/2,y:H-15,'text-anchor':'middle',class:'axis-title'},'Длина изделия, мм'),node('text',{transform:`translate(18 ${top+ph/2}) rotate(-90)`,'text-anchor':'middle',class:'axis-title'},'Расход ткани, пог. м'));
  const defs=node('defs'),clip=node('clipPath',{id:'drawing-clip'});clip.append(node('rect',{x:left,y:top,width:pw,height:ph}));defs.append(clip);svg.append(defs);
  if(el('drawing-trend').checked){
    const fit=regression(points);
    if(fit){const min=Math.min(...points.map(p=>p.x)),max=Math.max(...points.map(p=>p.x));svg.append(node('line',{x1:x(min),y1:y(fit.slope*min+fit.intercept),x2:x(max),y2:y(fit.slope*max+fit.intercept),stroke:'#566779',class:'regression-line','clip-path':'url(#drawing-clip)','data-points':points.length}));el('drawing-trend-summary').textContent=`Линейная регрессия по ${points.length} уникальным точкам: расход = ${fmt(fit.slope*1000,3)} × длина в метрах ${fit.intercept<0?'−':'+'} ${fmt(Math.abs(fit.intercept),3)}. Это тенденция в извлечённых данных, не утверждённая норма.`;}
    else el('drawing-trend-summary').textContent='Для линии нужны хотя бы две разные длины.';
  }
  for(const p of points){
    const disputed=p.group.some(r=>r.conflicts.length),declared=p.group.some(r=>r.usage_basis==='declared');
    const label=`${fmt(p.x)} мм · ${fmt(p.y,3)} пог. м`,circle=node('circle',{cx:x(p.x),cy:y(p.y),r:6,fill:disputed?'#b2446c':declared?'#255ae8':'#df730d',class:'data-point',tabindex:0,role:'button','aria-label':label});
    circle.append(node('title',{},label));
    const show=()=>{el('drawing-point').textContent=label+' — '+p.group.map(r=>r.label+(r.conflicts.length?' [противоречие]':'')).join('; ');};
    circle.addEventListener('mouseenter',show);circle.addEventListener('focus',show);circle.addEventListener('click',show);circle.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show();}});svg.append(circle);
  }
}
async function load(){
  try{
    const response=await fetch('/api/drawings/straight');if(!response.ok)throw Error('load');const data=await response.json();rows=data.rows;
    const c=data.one_c;
    if(c){const counts=c.counts;el('drawing-comparison-summary').textContent=`Сохранённая выборка 1С: ${fmt(c.example_count)} примеров заказов${c.date_from?' с '+c.date_from.slice(0,10)+' по '+c.date_to.slice(0,10):''}. Проверено строк чертежей: ${fmt(rows.length)}. Совпали размеры и местность: ${fmt(counts.dimensions_match||0)}; кандидаты с неполными параметрами: ${fmt(counts.candidates||0)}; без найденных примеров: ${fmt((counts.not_in_sample||0)+(counts.insufficient_dimensions||0))}. Это не полный поиск по базе 1С.`;}
    for(const[id,key]of [['drawing-depth','depth_mm'],['drawing-seats','seats']])for(const v of [...new Set(rows.map(r=>r[key]).filter(v=>v!=null))].sort((a,b)=>a-b)){const o=document.createElement('option');o.value=v;o.textContent=fmt(v);el(id).append(o);}
    render();if(!data.ready){el('drawing-error').textContent='Реестр чертежей ещё не подготовлен.';el('drawing-error').hidden=false;}
  }catch{el('drawing-error').textContent='Не удалось загрузить реестр чертежей. Обновите страницу.';el('drawing-error').hidden=false;}
}
for(const id of ['drawing-search','drawing-depth','drawing-seats','drawing-basis','drawing-grid-x','drawing-grid-y','drawing-trend','drawing-disputed'])el(id).addEventListener('input',render);
el('drawing-reset').addEventListener('click',()=>{for(const id of ['drawing-search','drawing-depth','drawing-seats','drawing-basis'])el(id).value='';el('drawing-grid-x').value=100;el('drawing-grid-y').value=.5;el('drawing-trend').checked=true;el('drawing-disputed').checked=false;render();});
window.addEventListener('resize',render);load();
