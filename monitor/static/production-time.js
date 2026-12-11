'use strict';
const $=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';
const fmt=(n,d=0)=>n==null?'—':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:d});
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const dimensions={width_mm:'Ширина',depth_mm:'Глубина',height_mm:'Высота'},names={cut:'Резка',glue:'Склейка'},colors={cut:'#dc781f',glue:'#326bc4'};
let monthlyData=[],data,axis='depth_mm',operation='glue',page=0,sort='depth_mm',direction=1,groupValues=[],fixedValue=1600;
let view='2d',savedGroup='width_mm',surfaceRevision=0;
const PAGE=40;
function node(tag,attrs={},text){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;return n;}
function renderMonthly(source){
 const rows=source.map(r=>({...r,quantity:$('exclude-no-times').checked?r.quantity_with_time:r.quantity,documents:$('exclude-no-times').checked?r.documents_with_time:r.documents}));
 const values=rows.map(r=>Number(r.quantity)),minimum=Math.min(...values),maximum=Math.max(...values),average=values.reduce((a,b)=>a+b,0)/values.length,minIndex=values.indexOf(minimum),maxIndex=values.indexOf(maximum);
 $('monthly-min').textContent=fmt(minimum,1);$('monthly-min-label').textContent=rows[minIndex].month_start.slice(0,7);
 $('monthly-avg').textContent=fmt(average,1);$('monthly-max').textContent=fmt(maximum,1);$('monthly-max-label').textContent=rows[maxIndex].month_start.slice(0,7);
 $('monthly-total').textContent=fmt(values.reduce((a,b)=>a+b,0),1)+' изделий за год';
 const svg=$('monthly-chart');svg.replaceChildren();const W=Math.max(850,svg.parentElement.clientWidth),H=340,L=62,R=24,T=24,B=54,PH=H-T-B,PW=W-L-R,ymax=Math.max(100,Math.ceil(maximum/100)*100);
 svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.setAttribute('width',W);svg.setAttribute('height',H);
 const x=i=>L+i*PW/(rows.length-1),y=v=>T+PH-v/ymax*PH;
 for(let i=0;i<=ymax;i+=100){svg.append(node('line',{x1:L,x2:W-R,y1:y(i),y2:y(i),class:'monthly-grid'}),node('text',{x:L-10,y:y(i)+4,'text-anchor':'end',class:'monthly-axis'},fmt(i)));}
 svg.append(node('line',{x1:L,x2:W-R,y1:y(average),y2:y(average),class:'monthly-mean'}),node('text',{x:W-R,y:y(average)-6,'text-anchor':'end',class:'monthly-axis'},'Среднее '+fmt(average,1)));
 svg.append(node('line',{x1:L,x2:W-R,y1:y(minimum),y2:y(minimum),class:'monthly-reference'}),node('line',{x1:L,x2:W-R,y1:y(maximum),y2:y(maximum),class:'monthly-reference'}));
 svg.append(node('polyline',{points:rows.map((r,i)=>`${x(i)},${y(Number(r.quantity))}`).join(' '),class:'monthly-series'}));
 const monthNames=['Янв','Фев','Мар','Апр','Май','Июн','Июл','Авг','Сен','Окт','Ноя','Дек'];
 rows.forEach((r,i)=>{const c=node('circle',{cx:x(i),cy:y(Number(r.quantity)),r:5.5,class:'monthly-point'});c.append(node('title',{},`${monthNames[i]} 2025: ${fmt(Number(r.quantity),1)} изделий · ${fmt(Number(r.documents))} документов`));svg.append(c,node('text',{x:x(i),y:y(Number(r.quantity))-10,'text-anchor':'middle',class:'monthly-value'},fmt(Number(r.quantity),1)),node('text',{x:x(i),y:H-18,'text-anchor':'middle',class:'monthly-axis'},monthNames[i]));});
}
function baseRows(){const q=$('search').value.trim().toLocaleLowerCase('ru'),type=$('product-type').value,comfort=$('comfort').value,coverage=$('coverage').value,excludeNoTimes=$('exclude-no-times').checked;return data.rows.filter(r=>{
 const both=r.cut.per_unit_minutes!==null&&r.glue.per_unit_minutes!==null;
 return (!type||r.product_type===type)&&(!comfort||r.comfort_group===comfort)&&(!q||[r.product,r.order,r.product_code].some(s=>String(s).toLocaleLowerCase('ru').includes(q)))&&(!coverage||(coverage==='both'?both:!both))&&(!excludeNoTimes||r.cut.per_unit_minutes!=null||r.glue.per_unit_minutes!=null);
});}
function selected(){const field=$('group-dimension').value;return baseRows().filter(r=>!field||(fixedValue!==null&&r[field]===fixedValue));}
function updateSlider(){
 const field=$('group-dimension').value;$('slider-group').hidden=!field;
 if(!field){groupValues=[];return;}
 groupValues=[...new Set(baseRows().map(r=>r[field]).filter(Number.isFinite))].sort((a,b)=>a-b);
 if(!groupValues.includes(fixedValue))fixedValue=groupValues.length?groupValues.reduce((best,v)=>Math.abs(v-(fixedValue??v))<Math.abs(best-(fixedValue??best))?v:best):null;
 const index=Math.max(0,groupValues.indexOf(fixedValue)),slider=$('size-slider');
 slider.max=String(Math.max(0,groupValues.length-1));slider.value=String(index);slider.disabled=groupValues.length<2;
 slider.setAttribute('aria-valuetext',fixedValue===null?'Нет размеров':`${dimensions[field]} ${fmt(fixedValue)} мм`);
 $('group-value').textContent=fixedValue===null?'Нет размеров':`${dimensions[field]} ${fmt(fixedValue)} мм`;
 $('group-position').textContent=groupValues.length?`${index+1} / ${groupValues.length}`:'0';
 $('size-min').textContent=groupValues.length?fmt(groupValues[0])+' мм':'';$('size-max').textContent=groupValues.length?fmt(groupValues.at(-1))+' мм':'';
 $('size-prev').disabled=index===0||!groupValues.length;$('size-next').disabled=index>=groupValues.length-1;
}
function setAxis(value){axis=value;for(const b of document.querySelectorAll('[data-axis]'))b.setAttribute('aria-pressed',String(b.dataset.axis===axis));}
function time(r,kind){return r[kind][$('basis').value];}
function fit(points){
 if(points.length<2)return null;
 const mx=points.reduce((s,p)=>s+p.x,0)/points.length,my=points.reduce((s,p)=>s+p.y,0)/points.length;
 let xx=0,xy=0,yy=0;for(const p of points){xx+=(p.x-mx)**2;xy+=(p.x-mx)*(p.y-my);yy+=(p.y-my)**2;}
 if(xx===0)return null;
 const slope=xy/xx,intercept=my-slope*mx;
 const residual=points.reduce((s,p)=>s+(p.y-(slope*p.x+intercept))**2,0);
 return {slope,intercept,r2:yy===0?null:1-residual/yy,n:points.length,min:Math.min(...points.map(p=>p.x)),max:Math.max(...points.map(p=>p.x))};
}
function totals(rows){
 $('total-quantity').textContent=fmt(rows.reduce((s,r)=>s+r.quantity,0));$('total-rows').textContent=`${fmt(rows.length)} строк изделий`;
 for(const k of ['cut','glue']){const known=rows.filter(r=>r[k].total_minutes!==null),minutes=known.reduce((s,r)=>s+r[k].total_minutes,0);
  $('total-'+k).textContent=known.length?fmt(minutes/60,1)+' ч':'—';
  $(k+'-coverage').textContent=`Учтено: ${fmt(known.length)} из ${fmt(rows.length)} строк`;
 }
}
function draw(rows){
 if(view==='3d'){
  const revision=++surfaceRevision;
  $('plot-title').textContent='Ширина × глубина × время';
  $('regression').textContent='';
  ProductionSurface.draw($('time-chart-3d'),rows,operation==='both'?['cut','glue']:[operation],$('basis').value,$('surface-raw').checked,$('surface-mode').value).then(series=>{
   if(revision!==surfaceRevision||view!=='3d')return;
   $('surface-description').textContent=$('surface-mode').value==='regression'?'Регрессия по средним значениям: каждая пара размеров имеет равный вес. Точки — фактические значения.':'Поверхность соединяет средние значения для каждой пары размеров.';
   $('plot-count').textContent=series.map(s=>`${names[s.kind]}: ${fmt(s.valid.length)} строк · ${fmt(s.points.length)} пар размеров`+($('surface-mode').value==='regression'?(s.model?' · '+(s.model.degree===2?'квадратичная регрессия':'линейная регрессия'):' · недостаточно разных размеров для регрессии'):(s.points.length&&!s.triangles.length?' · для поверхности нужны разные ширины и глубины':''))).join(' | ');
  }).catch(()=>{if(view==='3d')$('plot-count').textContent='Не удалось построить 3D. Проверьте поддержку WebGL в браузере.';});
  return;
 }
 surfaceRevision++;
 const svg=$('time-chart');svg.replaceChildren();$('point-details').textContent='Выберите точку';
 $('plot-title').textContent=dimensions[axis]+' и время'+($('group-dimension').value&&fixedValue!==null?' · '+dimensions[$('group-dimension').value].toLowerCase()+' '+fmt(fixedValue)+' мм':'');
 if(!$('step-x').checkValidity()||!$('step-y').checkValidity()){ $('plot-count').textContent='Проверьте шаг сетки';$('regression').textContent='';return; }
 const kinds=operation==='both'?['cut','glue']:[operation],series=[];
 for(const kind of kinds){const valid=rows.filter(r=>Number.isFinite(r[axis])&&Number.isFinite(time(r,kind))),groups=new Map();
  for(const r of valid){const key=JSON.stringify([r[axis],time(r,kind)]);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(r);}
  const points=[...groups.values()].map(rs=>({x:rs[0][axis],y:time(rs[0],kind),rows:rs}));
  series.push({kind,valid,points,regression:fit($('weight').value==='unique'?points:valid.map(r=>({x:r[axis],y:time(r,kind)})))});
 }
 const all=series.flatMap(s=>s.points),unit=$('basis').value==='per_unit_minutes'?'мин/шт.':'мин/партию';
 $('plot-count').textContent=series.map(s=>`${names[s.kind]}: ${fmt(s.valid.length)} строк · ${fmt(s.points.length)} точек`).join('   |   ');
 if(!all.length){svg.setAttribute('width','100%');svg.setAttribute('height','300');svg.setAttribute('viewBox','0 0 900 300');svg.append(node('text',{x:450,y:140,'text-anchor':'middle',fill:'#718091'},'Нет данных для выбранных параметров'));$('regression').textContent='';return;}
 const sx=Number($('step-x').value),sy=Number($('step-y').value);
 let min=Math.floor(Math.min(...all.map(p=>p.x))/sx)*sx,max=Math.ceil(Math.max(...all.map(p=>p.x))/sx)*sx;
 if(min===max){min=Math.max(0,min-sx);max+=sx;}
 const ymax=Math.max(sy,Math.ceil(Math.max(...all.map(p=>p.y))*1.08/sy)*sy),nx=Math.round((max-min)/sx),ny=Math.ceil(ymax/sy);
 const W=Math.max(900,svg.parentElement.clientWidth,Math.min(18000,100+nx*38)),H=460,L=70,R=30,T=24,B=66,PW=W-L-R,PH=H-T-B;
 svg.setAttribute('width',W);svg.setAttribute('height',H);svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
 const x=v=>L+(v-min)/(max-min)*PW,y=v=>T+PH-v/ymax*PH;
 for(let i=0;i<=nx;i+=Math.max(1,Math.ceil(nx/450))){const v=min+i*sx;svg.append(node('line',{x1:x(v),x2:x(v),y1:T,y2:T+PH,class:'grid-line'}),node('text',{x:x(v),y:T+PH+24,'text-anchor':'middle',class:'axis-text'},fmt(v,1)));}
 for(let i=0;i<=ny;i+=Math.max(1,Math.ceil(ny/35))){const v=i*sy;svg.append(node('line',{x1:L,x2:W-R,y1:y(v),y2:y(v),class:'grid-line'}),node('text',{x:L-12,y:y(v)+4,'text-anchor':'end',class:'axis-text'},fmt(v,1)));}
 svg.append(node('text',{x:L+PW/2,y:H-12,'text-anchor':'middle',class:'axis-title'},dimensions[axis]+', мм'),node('text',{transform:`translate(18 ${T+PH/2}) rotate(-90)`,'text-anchor':'middle',class:'axis-title'},'Время, '+unit));
 const defs=node('defs'),clip=node('clipPath',{id:'time-clip'});clip.append(node('rect',{x:L,y:T,width:PW,height:PH}));defs.append(clip);svg.append(defs);
 const summaries=[];
 for(const s of series){const f=s.regression;
  if(f){svg.append(node('line',{x1:x(f.min),x2:x(f.max),y1:y(f.slope*f.min+f.intercept),y2:y(f.slope*f.max+f.intercept),stroke:colors[s.kind],class:'regression-line','clip-path':'url(#time-clip)','data-kind':s.kind,'data-slope':f.slope,'data-intercept':f.intercept,'data-n':f.n}));summaries.push(`${names[s.kind]}: R² ${fmt(f.r2,3)}`);}
  else summaries.push(`${names[s.kind]}: недостаточно разных размеров для линии`);
  for(const p of s.points){const first=p.rows[0],label=`${names[s.kind]} · ${fmt(first.width_mm)} × ${fmt(first.depth_mm)} × ${fmt(first.height_mm)} мм · ${fmt(p.y,2)} ${unit} · ${fmt(p.rows.length)} строк`;
   const c=node('circle',{cx:x(p.x),cy:y(p.y),r:5.5,fill:colors[s.kind],tabindex:0,role:'button','aria-label':label,'data-kind':s.kind,'data-row-ids':p.rows.map(r=>r.id).join(',')});c.append(node('title',{},label));
   const show=()=>{$('point-details').textContent=label+' · '+[...new Set(p.rows.map(r=>r.product))].slice(0,3).join('; ');};
   c.addEventListener('mouseenter',show);c.addEventListener('focus',show);c.addEventListener('click',show);c.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show();}});svg.append(c);
  }
 }
 $('regression').textContent=summaries.join('   |   ');
}
function renderTable(rows){
 const get=r=>sort==='cut'||sort==='glue'?time(r,sort):r[sort];
 const sorted=[...rows].sort((a,b)=>{const av=get(a),bv=get(b);if(av==null)return bv==null?0:1;if(bv==null)return -1;return direction*(typeof av==='string'?av.localeCompare(bv,'ru'):av-bv)||a.id.localeCompare(b.id);});
 page=Math.min(page,Math.max(0,Math.ceil(sorted.length/PAGE)-1));
 for(const b of document.querySelectorAll('[data-sort]'))b.parentElement.setAttribute('aria-sort',b.dataset.sort===sort?(direction===1?'ascending':'descending'):'none');
 const unit=$('basis').value==='per_unit_minutes'?'мин/шт.':'мин/партию';$('cut-header').textContent='Время резки, '+unit;$('glue-header').textContent='Время склейки, '+unit;
 $('table-count').textContent=fmt(rows.length)+' строк';
 const timeCell=(r,k)=>`<td title="${esc(r[k].status)}">${fmt(time(r,k),2)}${r[k].status!=='Учтено'?'<small>'+esc(r[k].status)+'</small>':''}</td>`;
 $('products').innerHTML=sorted.slice(page*PAGE,(page+1)*PAGE).map(r=>`<tr data-id="${esc(r.id)}"><td><button class="product-link" data-product="${esc(r.id)}">${esc(r.product)}</button><small>№ ${esc(r.order)} · ${fmt(r.quantity)} шт. · ${esc(r.comfort_group)}</small></td>${Object.keys(dimensions).map(k=>`<td title="${esc(r.raw_dimensions[k]||r.dimension_status[k])}">${fmt(r[k])}</td>`).join('')}${timeCell(r,'cut')}${timeCell(r,'glue')}</tr>`).join('')||'<tr><td colspan="6">Нет изделий</td></tr>';
 $('page-info').textContent=rows.length?`${page*PAGE+1}–${Math.min((page+1)*PAGE,rows.length)} из ${fmt(rows.length)}`:'0';$('prev').disabled=page===0;$('next').disabled=(page+1)*PAGE>=rows.length;
 for(const b of document.querySelectorAll('[data-product]'))b.addEventListener('click',()=>detail(b.dataset.product));
}
function detail(id){const r=data.rows.find(r=>r.id===id);$('detail-title').textContent=r.product;
 const pairs=[['Заказ',r.order],['Количество',fmt(r.quantity)+' шт.'],['Характеристика',r.characteristic],...Object.entries(dimensions).map(([k,title])=>[title,r.raw_dimensions[k]||'Не заполнено']),...['cut','glue'].flatMap(k=>[[names[k]+' · вся партия',fmt(r[k].total_minutes,2)+' мин'],[names[k]+' · на 1 шт.',fmt(r[k].per_unit_minutes,2)+' мин'],[names[k]+' · выработка',r[k].records.join(', ')||r[k].status]])];
 $('product-detail').innerHTML='<dl>'+pairs.map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(v)}</dd>`).join('')+'</dl><h3>Документы производства</h3><dl>'+r.documents.map(d=>`<dt>${esc(d.number)}</dt><dd>${esc(d.date.slice(0,10))} · строка ${d.line} · ${fmt(d.quantity)} шт.</dd>`).join('')+'</dl>';$('product-dialog').showModal();
}
function render(){if(monthlyData.length)renderMonthly(monthlyData);if(!data)return;updateSlider();const rows=selected();totals(rows);draw(rows);renderTable(rows);}
for(const b of document.querySelectorAll('[data-view]'))b.addEventListener('click',()=>{
 if(view===b.dataset.view)return;
 view=b.dataset.view;
 if(view==='3d'){savedGroup=$('group-dimension').value;$('group-dimension').value='';}
 else $('group-dimension').value=savedGroup;
 $('time-panel').classList.toggle('view-3d',view==='3d');
 for(const el of document.querySelectorAll('.only-3d'))el.hidden=view!=='3d';
 for(const n of document.querySelectorAll('[data-view]'))n.setAttribute('aria-pressed',String(n===b));
 page=0;render();
});
$('surface-raw').addEventListener('change',()=>draw(selected()));
$('surface-mode').addEventListener('change',()=>draw(selected()));
for(const b of document.querySelectorAll('[data-axis]'))b.addEventListener('click',()=>{const previous=axis;setAxis(b.dataset.axis);if($('group-dimension').value===axis)$('group-dimension').value=previous===axis?(axis==='width_mm'?'depth_mm':'width_mm'):previous;page=0;render();});
for(const b of document.querySelectorAll('[data-operation]'))b.addEventListener('click',()=>{operation=b.dataset.operation;for(const n of document.querySelectorAll('[data-operation]'))n.setAttribute('aria-pressed',String(n===b));render();});
for(const id of ['product-type','comfort','search','coverage','step-x','step-y','basis','weight'])$(id).addEventListener('input',()=>{page=0;render();});
$('exclude-no-times').addEventListener('change',()=>{page=0;render();});
$('group-dimension').addEventListener('change',()=>{if($('group-dimension').value===axis)setAxis(axis==='width_mm'?'depth_mm':'width_mm');page=0;render();});
$('size-slider').addEventListener('input',()=>{fixedValue=groupValues[Number($('size-slider').value)]??null;page=0;render();});
for(const[id,delta]of [['size-prev',-1],['size-next',1]])$(id).addEventListener('click',()=>{const index=groupValues.indexOf(fixedValue)+delta;if(index>=0&&index<groupValues.length){fixedValue=groupValues[index];page=0;render();}});
$('reset-filters').addEventListener('click',()=>{for(const id of ['product-type','comfort','search','coverage','group-dimension'])$(id).value='';$('exclude-no-times').checked=false;page=0;render();});
for(const b of document.querySelectorAll('[data-sort]'))b.addEventListener('click',()=>{direction=sort===b.dataset.sort?-direction:1;sort=b.dataset.sort;page=0;renderTable(selected());});
$('prev').addEventListener('click',()=>{page--;renderTable(selected());});$('next').addEventListener('click',()=>{page++;renderTable(selected());});
$('close-dialog').addEventListener('click',()=>$('product-dialog').close());
$('product-dialog').addEventListener('click',e=>{if(e.target===$('product-dialog')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
// Plotly resizes its own canvas; rebuilding the surface here interrupts camera gestures.
window.addEventListener('resize',()=>{if(monthlyData.length)renderMonthly(monthlyData);if(data&&view!=='3d')draw(selected());});
async function load(){try{const monthly=await fetch('/api/production-monthly');if(!monthly.ok)throw Error('HTTP '+monthly.status);monthlyData=await monthly.json();if(monthlyData.length!==12)throw Error('В месячном отчёте должно быть 12 месяцев');renderMonthly(monthlyData);const response=await fetch('/api/production-time');if(!response.ok)throw Error('HTTP '+response.status);data=await response.json();
 for(const[id,field]of [['product-type','product_type'],['comfort','comfort_group']])for(const value of [...new Set(data.rows.map(r=>r[field]))].sort((a,b)=>a.localeCompare(b,'ru'))){const option=document.createElement('option');option.value=value;option.textContent=value;$(id).append(option);}
 if(data.rows.some(r=>r.product_type==='Прямой диван'))$('product-type').value='Прямой диван';if(data.rows.some(r=>r.comfort_group==='Комфорт'))$('comfort').value='Комфорт';
 const start=new Date(data.start+'T00:00:00Z'),end=new Date(data.end_exclusive+'T00:00:00Z');end.setUTCDate(end.getUTCDate()-1);
 $('report-period').textContent=`${start.toLocaleDateString('ru-RU',{timeZone:'UTC'})}–${end.toLocaleDateString('ru-RU',{timeZone:'UTC'})} · Француз / ДеФранс · без Стандарта`;
 $('snapshot').textContent=`В базе: ${fmt(data.summary.quantity)} шт. · ${fmt(data.summary.rows)} строк`;render();
}catch(e){$('load-error').hidden=false;$('load-error').textContent='Не удалось загрузить отчёт. '+e.message;}}
load();
