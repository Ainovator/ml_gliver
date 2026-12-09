let catalog, page=0, selectedPath=null;
const PAGE=20, $=id=>document.getElementById(id);
const esc=value=>String(value??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmt=(n,d=0)=>Number(n).toLocaleString('ru-RU',{maximumFractionDigits:d});
const statusNames={one:'Одна ткань — 1 м',other:'Одна ткань — не 1 м',multiple:'Несколько тканей',missing:'Ткань не найдена',basis:'Проверить базу расчёта'};
const date=s=>String(s).slice(0,10).split('-').reverse().join('.');
function filtered(){
  if(!catalog)return [];
  const q=$('query').value.trim().toLocaleLowerCase('ru');
  return catalog.products.filter(r=>(!$('family').value||r.family===$('family').value)
    &&(!$('comfort').value||(r.attrs.comfort_raw||'Не заполнено')===$('comfort').value)
    &&(!$('status').value||r.status===$('status').value)
    &&(!q||[r.name,r.order,r.specification,r.family,r.characteristic,...Object.values(r.attrs),...r.materials.map(m=>m.material_name)].join(' ').toLocaleLowerCase('ru').includes(q)));
}
function groups(rows){
  const map=new Map();
  rows.forEach(r=>{const key=JSON.stringify(r.path);if(!map.has(key))map.set(key,{path:r.path,key,n:0,one:0,missing:0});const g=map.get(key);g.n++;g.one+=r.status==='one';g.missing+=r.status==='missing';});
  return [...map.values()].sort((a,b)=>a.path.join('/').localeCompare(b.path.join('/'),'ru'));
}
function tree(rows){
  const root={n:0,children:new Map()};
  rows.forEach(r=>{let node=root;node.n++;r.path.forEach(value=>{if(!node.children.has(value))node.children.set(value,{n:0,children:new Map()});node=node.children.get(value);node.n++;});});
  function branch(node,depth){
    return [...node.children].sort((a,b)=>a[0].localeCompare(b[0],'ru')).map(([name,child])=>{
      const label=`<span class="${name==='Не заполнено'?'path-missing':''}">${esc(name)}</span><span class="count">${fmt(child.n)}</span><span class="level">Уровень ${depth+1}</span>`;
      if(!child.children.size)return `<div class="tree-leaf">${label}</div>`;
      return `<details ${depth<3?'open':''}><summary>${label}</summary>${branch(child,depth+1)}</details>`;
    }).join('');
  }
  return branch(root,0)||'<p class="panel-note">Нет изделий по выбранным фильтрам.</p>';
}
function render(){
  const rows=filtered(),paths=groups(rows);
  $('f-count').textContent=fmt(rows.length);$('f-paths').textContent=fmt(paths.length);
  $('f-one').textContent=fmt(rows.filter(r=>r.status==='one').length);$('f-missing').textContent=fmt(rows.filter(r=>r.status==='missing').length);
  $('family-counts').textContent=['Драм','Фри'].map(f=>`${f}: ${fmt(rows.filter(r=>r.family===f).length)}`).join(' · ');
  const inferred=rows.filter(r=>r.family_source!=='Классификатор 1С').length;
  $('selection-caption').textContent=`${fmt(rows.length)} строк по фильтрам · у ${fmt(inferred)} линейка определена по названию или полю «Чехол».`;
  $('paths-caption').textContent=`${paths.length} уникальных путей · ${rows.length} строк изделий`;
  $('tree').innerHTML=tree(rows);
  $('paths').innerHTML=paths.map(g=>`<tr>${g.path.map(p=>`<td class="${p==='Не заполнено'?'path-missing':''}">${esc(p)}</td>`).join('')}<td class="num"><button class="order-link" data-path="${esc(g.key)}">${fmt(g.n)}</button></td><td class="num">${g.one||'—'}</td><td class="num">${g.missing||'—'}</td></tr>`).join('')||'<tr><td colspan="7" class="empty">Нет классификаторов</td></tr>';
  document.querySelectorAll('[data-path]').forEach(b=>b.onclick=()=>{selectedPath=b.dataset.path;page=0;renderProducts();$('products-caption').scrollIntoView({behavior:'smooth',block:'center'});});
  $('attributes').innerHTML=Object.entries(catalog.attribute_labels).map(([key,title])=>{
    const counts=new Map();rows.forEach(r=>{const value=r.attrs[key]||'Не заполнено';counts.set(value,(counts.get(value)||0)+1);});
    return `<details open><summary>${esc(title)}</summary><ul>${[...counts].sort((a,b)=>a[0].localeCompare(b[0],'ru')).map(([v,n])=>`<li><span>${esc(v)}</span><span>${fmt(n)}</span></li>`).join('')||'<li>Нет значений</li>'}</ul></details>`;
  }).join('');
  renderProducts();
}
function productRows(){return filtered().filter(r=>!selectedPath||JSON.stringify(r.path)===selectedPath);}
function geometry(r){
  const g=r.geometry;
  return [g.width_raw&&'Ширина: '+g.width_raw,g.depth_raw&&'Глубина: '+g.depth_raw,g.height_raw&&'Высота: '+g.height_raw,g.seat_height_raw&&'Посадка: '+g.seat_height_raw,g.back_height_raw&&'Спинка: '+g.back_height_raw,(!g.width_raw||!g.depth_raw)&&(g.size_text||'Размеры в характеристике')].filter(Boolean).map(esc).join('<br>');
}
function materials(r){return r.materials.map(m=>`<div class="fabric-line">${esc(m.material_name)}<br><strong>${fmt(m.material_quantity,3)} ${esc(m.material_unit)}</strong>${m.output_quantity_basis!==1?`<span class="sub">База: ${esc(m.output_quantity_basis)}</span>`:''}${m.quantity_formula?`<span class="sub">Задана формула</span>`:''}</div>`).join('')||'<span class="missing">Нет строки подходящей ткани</span>';}
function renderProducts(){
  const rows=productRows();page=Math.min(page,Math.max(0,Math.ceil(rows.length/PAGE)-1));
  $('products-caption').textContent=`${rows.length} строк · ${selectedPath?'путь: '+JSON.parse(selectedPath).join(' / '):'все пути по выбранным фильтрам'}`;
  $('products').innerHTML=rows.slice(page*PAGE,(page+1)*PAGE).map(r=>`<tr><td><button class="order-link" data-product="${esc(r.id)}">№ ${esc(r.order)}</button><div class="product-title">${esc(r.name)}</div><span class="sub">Закрыт ${date(r.closed)} · строка ${r.line} · ${fmt(r.quantity,2)} шт.</span><span class="sub">Спецификация ${esc(r.specification)||'не указана'}</span></td><td>${esc(r.family)} · ${esc(r.attrs.comfort_raw)||'не заполнено'}<span class="sub">${esc(r.family_source)}</span></td><td class="geometry-text">${geometry(r)}</td><td>${materials(r)}</td><td><span class="status-label ${r.status}">${statusNames[r.status]}</span></td></tr>`).join('')||'<tr><td class="empty" colspan="5">Нет изделий по выбранным фильтрам.</td></tr>';
  document.querySelectorAll('[data-product]').forEach(b=>b.onclick=()=>detail(b.dataset.product));
  $('page-info').textContent=rows.length?`${page*PAGE+1}–${Math.min((page+1)*PAGE,rows.length)} из ${rows.length}`:'0 изделий';
  $('prev').disabled=page===0;$('next').disabled=(page+1)*PAGE>=rows.length;
}
function detail(id){
  const r=catalog.products.find(x=>x.id===id);
  const pairs=[['Изделие',r.name],['Заказ',`${r.order}, строка ${r.line}, ${r.quantity} шт.`],['Завершён',date(r.closed)],['Линейка',r.family+' · '+r.family_source],['Спецификация',r.specification],['Характеристика',r.characteristic],['Ткань в характеристике',r.fabric_expected],['Цвет',r.color_expected],...Object.entries(catalog.attribute_labels).map(([k,label])=>[label,r.attrs[k]||'Не заполнено']),...Object.entries(catalog.geometry_labels).filter(([k])=>r.geometry[k]).map(([k,label])=>[label,r.geometry[k]])];
  $('product-detail').innerHTML=`<p class="product-detail-note">${statusNames[r.status]}. Норматив не подтверждён как фактический расход.</p><dl>${pairs.map(([label,value])=>`<dt>${esc(label)}</dt><dd>${esc(value)||'Не заполнено'}</dd>`).join('')}</dl><h3>Строки ткани в спецификации</h3>${materials(r)}`;
  $('product-dialog').showModal();
}
function download(name,rows){const safe=v=>{let s=String(v??'');if(typeof v==='string'&&/^[=+@\-\t\r]/.test(s))s="'"+s;return '"'+s.replaceAll('"','""')+'"';};const blob=new Blob(['\ufeff'+rows.map(r=>r.map(safe).join(';')).join('\r\n')],{type:'text/csv;charset=utf-8'});const url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download=name;a.click();URL.revokeObjectURL(url);}
$('paths-csv').onclick=()=>download('dram_free_classifiers.csv',[['Уровень 1','Уровень 2','Уровень 3','Уровень 4','Строк изделий','Одна ткань 1 м','Без ткани'],...groups(filtered()).map(g=>[...g.path,g.n,g.one,g.missing])]);
$('products-csv').onclick=()=>download('dram_free_products.csv',[['ID','Заказ','Завершён','Изделие','Линейка','Источник линейки','Спецификация','Конфигурация','Статус','Ширина','Глубина','Высота посадки','Ткани и нормативы'],...productRows().map(r=>[r.id,r.order,r.closed,r.name,r.family,r.family_source,r.specification,r.attrs.comfort_raw,statusNames[r.status],r.geometry.width_raw,r.geometry.depth_raw,r.geometry.seat_height_raw,r.materials.map(m=>`${m.material_name}: ${m.material_quantity} ${m.material_unit}; база ${m.output_quantity_basis}; формула ${m.quantity_formula||'нет'}`).join(' | ')])]);
['family','comfort','status','query'].forEach(id=>$(id).addEventListener(id==='query'?'input':'change',()=>{selectedPath=null;page=0;render();}));
$('clear').onclick=()=>{['family','comfort','status','query'].forEach(id=>$(id).value='');selectedPath=null;page=0;render();};
$('prev').onclick=()=>{page--;renderProducts();};$('next').onclick=()=>{page++;renderProducts();};
$('expand').onclick=()=>document.querySelectorAll('#tree details').forEach(el=>el.open=true);
$('collapse').onclick=()=>document.querySelectorAll('#tree details').forEach(el=>el.open=false);
$('close-dialog').onclick=()=>$('product-dialog').close();
async function load(){const res=await fetch('/api/foam');if(!res.ok)throw Error('Не удалось загрузить выгрузку из 1С');catalog=await res.json();const values=[...new Set(catalog.products.map(r=>r.attrs.comfort_raw||'Не заполнено'))].sort((a,b)=>a.localeCompare(b,'ru'));$('comfort').innerHTML='<option value="">Все конфигурации</option>'+values.map(v=>`<option>${esc(v)}</option>`).join('');$('snapshot').textContent=`Снимок 1С от ${new Date(catalog.fetched_at).toLocaleString('ru-RU',{timeZone:'Europe/Moscow'})} · период по дате завершения · обновляется при новой выгрузке`;$('paths-csv').disabled=false;$('products-csv').disabled=false;render();}
load().catch(error=>{$('load-error').hidden=false;$('load-error').textContent=error.message;});
