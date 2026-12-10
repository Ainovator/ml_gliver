'use strict';
const $=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';
const fmt=(v,d=0)=>v==null?'—':Number(v).toLocaleString('ru-RU',{maximumFractionDigits:d});
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const colors={straight:'#dc781f',corner:'#4277c4',ottoman:'#9970c2',pouf:'#279784',elongated_unknown:'#78818c'};
let dataset=null,axis='width_mm',form='straight',sort='width_mm',direction=1;
function svgNode(tag,attrs={},text){const node=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))node.setAttribute(k,v);if(text!==undefined)node.textContent=text;return node;}
function sourceUrl(source){return 'https://disk.yandex.ru/client/disk/'+source.path.replace(/^disk:\//,'').split('/').map(encodeURIComponent).join('/');}
function matchesForm(row,code=form){return code==='without_poufs'?row.form_code!=='pouf':!code||row.form_code===code;}
function filtered(){const q=$('verified-search').value.toLowerCase(),style=$('verified-style').value;return dataset.rows.filter(r=>matchesForm(r)&&(!style||r.style===style)&&(!q||[r.label,r.width_mm,r.depth_mm,r.form_label,...r.sources.map(s=>s.name)].join(' ').toLowerCase().includes(q)));}
function table(rows){
  $('verified-table-count').textContent=`Записей: ${fmt(rows.length)}`;
  const sorted=[...rows].sort((a,b)=>direction*(a[sort]-b[sort])||a.depth_mm-b.depth_mm||a.usage_m-b.usage_m);
  $('verified-rows').innerHTML=sorted.map(r=>`<tr data-id="${esc(r.id)}"><td>${fmt(r.width_mm)}</td><td>${fmt(r.depth_mm)}</td><td>${fmt(r.usage_m,3)}</td><td>${r.sources.map(s=>`<a href="${esc(sourceUrl(s))}" target="_blank" rel="noopener">${esc(s.name)}</a>`).join('<br>')}<small><span class="verified-dot" data-color="${esc(r.form_code)}"></span>${esc(r.form_label)}${r.side?' · '+esc(r.side):''}${r.style!=='Основное'?' · '+esc(r.style):''}</small></td></tr>`).join('')||'<tr><td colspan="4">Нет данных по выбранным условиям.</td></tr>';
}
function chart(rows){
  const svg=$('verified-chart');svg.replaceChildren();
  $('chart-title').textContent=axis==='width_mm'?'Длина и расход ткани':'Глубина и расход ткани';
  $('axis-width').setAttribute('aria-pressed',String(axis==='width_mm'));$('axis-depth').setAttribute('aria-pressed',String(axis==='depth_mm'));
  $('verified-point').textContent='Выберите точку';
  if(!['verified-grid-x','verified-grid-y'].every(id=>$(id).checkValidity())){return;}
  const groups=new Map();for(const r of rows){const key=JSON.stringify([r[axis],r.usage_m,r.form_code]);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(r);}
  const points=[...groups.values()].map(group=>({x:group[0][axis],y:group[0].usage_m,form:group[0].form_code,group}));
  $('verified-count').textContent=`${fmt(rows.length)} записей · ${fmt(points.length)} точек`;
  if(!points.length){svg.setAttribute('viewBox','0 0 960 520');svg.style.width='100%';svg.append(svgNode('text',{x:480,y:240,'text-anchor':'middle',fill:'#718091'},'Нет данных для графика'));return;}
  const stepX=Number($('verified-grid-x').value),stepY=Number($('verified-grid-y').value);
  let min=Math.floor(Math.min(...points.map(p=>p.x))/stepX)*stepX,max=Math.ceil(Math.max(...points.map(p=>p.x))/stepX)*stepX;
  if(max===min){min=Math.max(0,min-stepX);max+=stepX;}
  const ymax=Math.ceil((Math.max(...points.map(p=>p.y))+stepY*.1)/stepY)*stepY;
  const nx=Math.round((max-min)/stepX),ny=Math.round(ymax/stepY),W=Math.max(svg.parentElement.clientWidth,140+nx*45),H=Math.max(520,Math.min(1200,ny*12+100));
  const left=76,right=30,top=28,bottom=70,pw=W-left-right,ph=H-top-bottom;
  const x=v=>left+(v-min)/(max-min)*pw,y=v=>top+ph-v/ymax*ph;
  svg.style.width=W+'px';svg.style.height=H+'px';svg.setAttribute('viewBox',`0 0 ${W} ${H}`);svg.setAttribute('aria-label',(axis==='width_mm'?'Длина':'Глубина')+' изделия, мм, и расход ткани, пог. м');
  const stride=Math.max(1,Math.ceil(ny/40));
  for(let i=0;i<=ny;i++){const value=i*stepY;svg.append(svgNode('line',{x1:left,x2:W-right,y1:y(value),y2:y(value),stroke:'#e9edf2'}));if(i%stride===0||i===ny)svg.append(svgNode('text',{x:left-12,y:y(value)+4,'text-anchor':'end',fill:'#718091','font-size':12},fmt(value,2)));}
  for(let i=0;i<=nx;i++){const value=min+i*stepX;svg.append(svgNode('line',{x1:x(value),x2:x(value),y1:top,y2:top+ph,stroke:'#e9edf2'}),svgNode('text',{x:x(value),y:top+ph+25,'text-anchor':'middle',fill:'#718091','font-size':12},fmt(value)));}
  svg.append(svgNode('line',{x1:left,x2:W-right,y1:top+ph,y2:top+ph,stroke:'#aab5c2'}),svgNode('text',{x:left+pw/2,y:H-15,'text-anchor':'middle',fill:'#4e6075','font-size':14},axis==='width_mm'?'Длина (ширина) изделия, мм':'Глубина изделия, мм'),svgNode('text',{transform:`translate(18 ${top+ph/2}) rotate(-90)`,'text-anchor':'middle',fill:'#4e6075','font-size':14},'Расход ткани, пог. м'));
  for(const p of points){
    const labels=[...new Set(p.group.map(r=>`${fmt(r.width_mm)} × ${fmt(r.depth_mm)} мм — ${fmt(r.usage_m,3)} пог. м ткани`))];
    const circle=svgNode('circle',{cx:x(p.x),cy:y(p.y),r:6,fill:colors[p.form],class:'verified-point',tabindex:0,role:'button','aria-label':labels.join('; ')});
    circle.append(svgNode('title',{},labels.join('\n')));
    const show=()=>{$('verified-point').textContent=labels.join('; ');};
    for(const event of ['mouseenter','focus','click'])circle.addEventListener(event,show);circle.addEventListener('keydown',e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();show();}});svg.append(circle);
  }
}
function render(){if(!dataset)return;const rows=filtered();table(rows);chart(rows);
  const selectedStyle=$('verified-style').value;
  for(const button of $('form-filters').querySelectorAll('button')){const count=dataset.rows.filter(r=>matchesForm(r,button.dataset.form)&&(!selectedStyle||r.style===selectedStyle)).length;button.querySelector('.form-count').textContent=fmt(count);}
}
function renderModel(model){
  if(!model){$('model-summary').textContent='Для текущего набора модель ещё не обучена.';return;}
  $('model-summary').textContent=`${model.model_label} · обучение: ${model.final_fit_rows} · тест: ${model.test_rows}`;
  const cards=[['Средняя ошибка на тесте',fmt(model.holdout.mae_m,3)+' м'],['Максимальная ошибка',fmt(model.holdout.max_error_m,3)+' м'],['Ошибка простой медианы',fmt(model.baseline.mae_m,3)+' м'],['Обучение / тест',`${model.train_rows} / ${model.test_rows}`]];
  $('model-metrics').innerHTML=cards.map(([label,value])=>`<article><span>${esc(label)}</span><strong>${esc(value)}</strong></article>`).join('');
  $('model-details').innerHTML=`<table><thead><tr><th>Модель</th><th>Ошибка при перекрёстной проверке, м</th></tr></thead><tbody>${Object.values(model.cv).map(m=>`<tr><td>${esc(m.label)}</td><td>${fmt(m.mae_m,3)} (${m.n} записей)</td></tr>`).join('')}</tbody></table>`;
}
async function load(){try{
  const response=await fetch('/api/drawings/verified');if(!response.ok)throw Error('HTTP '+response.status);dataset=await response.json();if(!dataset.ready)throw Error('Набор ещё не подготовлен');
  const forms=[...new Map(dataset.rows.map(r=>[r.form_code,r.form_label])).entries()];
  const filters=[...forms.filter(([code])=>code==='straight'),['without_poufs','Без пуфов'],['','Все типы'],...forms.filter(([code])=>code!=='straight')];
  $('form-filters').innerHTML=filters.map(([code,label])=>`<button type="button" data-form="${esc(code)}" aria-pressed="${code===form}">${colors[code]?`<span class="verified-dot" data-color="${esc(code)}"></span>`:''}${esc(label)} · <span class="form-count">${dataset.rows.filter(r=>matchesForm(r,code)).length}</span></button>`).join('');
  for(const button of $('form-filters').querySelectorAll('button'))button.addEventListener('click',()=>{form=button.dataset.form;for(const b of $('form-filters').querySelectorAll('button'))b.setAttribute('aria-pressed',String(b===button));render();});
  for(const style of [...new Set(dataset.rows.map(r=>r.style))].sort()){const o=document.createElement('option');o.value=style;o.textContent=style;$('verified-style').append(o);}
  if(dataset.rows.some(r=>r.style==='Основное'))$('verified-style').value='Основное';
  renderModel(dataset.model||dataset.study?.audit.historical_report);renderStudy(dataset.study);render();
  if(dataset.one_c){
    const c=dataset.one_c;
    $('one-c-summary').hidden=false;
    $('one-c-summary').innerHTML=`<a href="/verified-drawings/one-c">Нормативы 1С · ${fmt(c.total_rows)} записей →</a>`;
  }
}catch(error){$('verified-error').hidden=false;$('verified-error').textContent='Не удалось загрузить проверенные чертежи. '+error.message;$('verified-count').textContent='Данные недоступны';}}
$('axis-width').addEventListener('click',()=>{axis='width_mm';render();});$('axis-depth').addEventListener('click',()=>{axis='depth_mm';render();});
for(const id of ['verified-search','verified-style','verified-grid-x','verified-grid-y'])$(id).addEventListener('input',render);
for(const button of document.querySelectorAll('[data-sort]'))button.addEventListener('click',()=>{direction=sort===button.dataset.sort?-direction:1;sort=button.dataset.sort;for(const b of document.querySelectorAll('[data-sort]')){b.textContent=b.textContent.replace(/ [↑↓]$/,'')+(b===button?(direction===1?' ↑':' ↓'):'');b.parentElement.setAttribute('aria-sort',b===button?(direction===1?'ascending':'descending'):'none');}render();});
function renderStudy(study){
  if(!study)return;
  $('study-section').hidden=false;
  const report=study.report,main=report.cohorts.find(c=>c.key===report.primary_cohort);
  $('study-summary').textContent=`Обучение: ${main.rows} чертежей · основное исполнение · рулон 1400 мм`;
  const n=main.nested_selection;
  $('study-metrics').innerHTML=[['Средняя ошибка · вложенная проверка',fmt(n.mae_m,3)+' м'],['Максимальная ошибка',fmt(n.max_error_m,3)+' м'],['Изделий / групп',`${main.rows} / ${main.groups}`],['Глубина',`${fmt(main.limits.depth_mm[0])}–${fmt(main.limits.depth_mm[1])} мм`]].map(([label,value])=>`<article><span>${esc(label)}</span><strong>${esc(value)}</strong></article>`).join('');
  $('study-cohort').innerHTML=report.cohorts.map(c=>`<option value="${esc(c.key)}">${esc(c.label)} · ${c.rows} изделий</option>`).join('');$('study-cohort').value=report.primary_cohort;
  $('composition-proof').hidden=!study.audit.composition;
  $('study-cases').innerHTML=[...study.audit.cases].sort((a,b)=>Math.abs(b.error_m)-Math.abs(a.error_m)).map(c=>`<tr><td><a href="${esc(sourceUrl(c.sources[0]))}" target="_blank" rel="noopener">${esc(c.label)}</a><small>${esc(c.evaluation)}</small></td><td>${c.panels.map(p=>'П'+esc(p.number??'—')+': '+fmt(p.length_m,3)).join('<br>')}</td><td>${fmt(c.actual_m,3)}</td><td>${fmt(c.prediction_m,3)}</td><td>${c.error_m>0?'+':''}${fmt(c.error_m,3)}</td></tr>`).join('');
  changeCohort();
}
function selectedCohort(){return dataset.study.report.cohorts.find(c=>c.key===$('study-cohort').value);}
function changeCohort(){
  const c=selectedCohort();$('study-method').innerHTML=Object.entries(c.scores).map(([key,s])=>`<option value="${esc(key)}">${esc(s.description.label)}</option>`).join('');$('study-method').value=c.selected;
  $('study-domain').textContent=`Обучение: ${c.rows} · длина ${fmt(c.limits.width_mm[0])}–${fmt(c.limits.width_mm[1])} мм · глубина ${fmt(c.limits.depth_mm[0])}–${fmt(c.limits.depth_mm[1])} мм`;
  $('study-comparison').innerHTML=Object.entries(c.scores).sort((a,b)=>a[1].mae_m-b[1].mae_m).map(([key,s])=>`<tr><td><button type="button" data-method="${esc(key)}">${esc(s.description.label)}</button></td><td>${fmt(s.mae_m,3)}</td><td>${fmt(s.max_error_m,3)}</td><td>${fmt(s.within_040_fraction*100,1)}%</td></tr>`).join('');
  for(const b of $('study-comparison').querySelectorAll('button'))b.addEventListener('click',()=>{$('study-method').value=b.dataset.method;changeMethod();});
  changeMethod();
}
function changeMethod(){const c=selectedCohort(),s=c.scores[$('study-method').value],d=s.description;
  $('study-method-title').textContent=d.label;
  $('study-method-metrics').innerHTML=[['Средняя ошибка · перекрёстная проверка',fmt(s.mae_m,3)+' м'],['Максимум на проверке',fmt(s.max_error_m,3)+' м'],['Отклонение до 0,2 м',fmt(s.within_020_fraction*100,1)+'%'],['Отклонение до 0,4 м',fmt(s.within_040_fraction*100,1)+'%']].map(([label,value])=>`<article><span>${esc(label)}</span><strong>${esc(value)}</strong></article>`).join('');
}
$('study-open').addEventListener('click',()=>{$('study-dialog').showModal();});
$('study-close').addEventListener('click',()=>$('study-dialog').close());
$('study-dialog').addEventListener('click',e=>{if(e.target===$('study-dialog')){const r=e.target.getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)e.target.close();}});
$('study-cohort').addEventListener('change',changeCohort);$('study-method').addEventListener('change',changeMethod);
for(const b of document.querySelectorAll('[data-study-tab]'))b.addEventListener('click',()=>{for(const t of document.querySelectorAll('[data-study-tab]')){const active=t===b;t.setAttribute('aria-pressed',String(active));$('study-'+t.dataset.studyTab).hidden=!active;}});
window.addEventListener('resize',render);load();
