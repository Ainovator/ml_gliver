'use strict';
const el = id => document.getElementById(id);
const format = (n, digits = 0) => Number(n).toLocaleString('ru-RU', {maximumFractionDigits: digits});
const NS = 'http://www.w3.org/2000/svg';
const colors = {norm: '#255ae8', prediction: '#df730d'};
const names = {norm: 'Норматив', prediction: 'Прогноз Ridge'};
let rows = [];
const gridInputs = ['grid-step','grid-consumption','grid-count'];
function svgNode(tag, attrs, text) {
  const node = document.createElementNS(NS, tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
}
function fitRegression(points) {
  if (points.length < 2) return null;
  const meanX=points.reduce((sum,p)=>sum+p.x,0)/points.length;
  const meanY=points.reduce((sum,p)=>sum+p.y,0)/points.length;
  const xx=points.reduce((sum,p)=>sum+(p.x-meanX)**2,0);
  if (xx===0) return null;
  const slope=points.reduce((sum,p)=>sum+(p.x-meanX)*(p.y-meanY),0)/xx;
  return {slope,intercept:meanY-slope*meanX,minX:Math.min(...points.map(p=>p.x)),maxX:Math.max(...points.map(p=>p.x))};
}
function renderChart() {
  if (!gridInputs.every(id=>el(id).checkValidity())) return;
  const selected = rows.filter(r => (!el('chart-comfort').value || r.comfort === el('chart-comfort').value) &&
    (!el('chart-family').value || r.family === el('chart-family').value));
  const series = el('series').value === 'both' ? ['norm', 'prediction'] : [el('series').value];
  const valid = selected.filter(r => Number.isFinite(r.width) && r.width > 0 && series.every(s => Number.isFinite(r[s]) && r[s] > 0));
  const svg = el('scatter');
  let canvasWidth = Math.max(300, svg.parentElement.clientWidth);
  svg.style.width = `${canvasWidth}px`;
  svg.setAttribute('viewBox', `0 0 ${canvasWidth} 470`);
  svg.replaceChildren();
  el('trend-summary').textContent='';
  el('point-details').textContent = 'Наведите на точку или нажмите на неё, чтобы увидеть параметры.';
  el('chart-count').textContent = series.map(s => `Уникальных точек (${names[s]}): ${new Set(valid.map(r => JSON.stringify([r.width,r[s]]))).size}`).join(' · ') + (valid.length < selected.length ? ` · пропущено без данных: ${selected.length - valid.length}` : '');
  renderHistogram(selected);
  renderFabricHistogram(selected);
  el('chart-legend').replaceChildren(...series.map(s => {
    const item = document.createElement('span'); item.className = 'legend-item';
    const dot = document.createElement('span'); dot.className = 'legend-dot'; dot.style.backgroundColor = colors[s];
    item.append(dot, names[s]); return item;
  }));
  if (!valid.length) {
    el('trend-summary').textContent='Для линии регрессии нет данных.';
    svg.append(svgNode('text', {x:canvasWidth/2, y:235, 'text-anchor':'middle', class:'axis-text'}, 'Нет изделий по выбранным фильтрам'));
    return;
  }
  const minX = Math.floor((Math.min(...valid.map(r => r.width)) - 100) / 100) * 100;
  const maxX = Math.ceil((Math.max(...valid.map(r => r.width)) + 100) / 100) * 100;
  canvasWidth = sizeLengthChart(svg,minX,maxX);
  const left=65, top=28, width=canvasWidth-90, height=360;
  const maxY = Math.max(1, Math.ceil(Math.max(...valid.flatMap(r => series.map(s => r[s]))) * 1.08));
  const x = value => left + (value-minX)/(maxX-minX)*width;
  const y = value => top + height - value/maxY*height;
  drawLengthGrid(svg,minX,maxX,x,top,height);
  drawVerticalGrid(svg,maxY,Number(el('grid-consumption').value),y,left,width);
  svg.append(svgNode('text',{x:left+width/2,y:450,'text-anchor':'middle',class:'axis-title'},'Длина дивана, мм'),
    svgNode('text',{transform:'translate(18 208) rotate(-90)','text-anchor':'middle',class:'axis-title'},'Расход ткани, пог. м'));
  const defs=svgNode('defs',{}), clip=svgNode('clipPath',{id:'regression-clip'});
  clip.append(svgNode('rect',{x:left,y:top,width,height}));defs.append(clip);svg.append(defs);
  const trendNotes=[];
  let hasTrend=false;
  for (const s of series) {
    const groups = new Map();
    for (const r of valid) {
      const key = JSON.stringify([r.width,r[s]]);
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(r);
    }
    // Fit each distinct plotted (length, consumption) pair once, without frequency weights.
    const points=[...groups.values()].map(group=>({x:group[0].width,y:group[0][s]}));
    const fit=fitRegression(points);
    if (fit) {
      hasTrend=true;
      const line=svgNode('line',{x1:x(fit.minX),y1:y(fit.slope*fit.minX+fit.intercept),x2:x(fit.maxX),y2:y(fit.slope*fit.maxX+fit.intercept),stroke:colors[s],class:'regression-line','clip-path':'url(#regression-clip)','data-series':s,'data-slope':fit.slope,'data-intercept':fit.intercept,'data-points':points.length});
      line.append(svgNode('title',{},`${names[s]} — линейная регрессия по ${points.length} уникальным точкам`));
      svg.append(line);
      trendNotes.push(`${names[s]}: ${points.length} уникальных точек`);
    } else {
      trendNotes.push(`${names[s]}: для линии нужны хотя бы две разные длины`);
    }
    for (const group of groups.values()) {
      const first=group[0];
      const label = `${names[s]}: ${format(first[s],3)} пог. м · длина ${format(first.width)} мм`;
      const circle=svgNode('circle',{cx:x(first.width),cy:y(first[s]),r:6,fill:colors[s],class:'data-point',tabindex:'0',role:'button','aria-label':label});
      circle.append(svgNode('title',{},label));
      const detail = () => {
        const configurations = [...new Set(group.map(r => `${r.width} × ${r.depth} × ${r.height} мм · ${r.comfort} · ${r.family}`))];
        el('point-details').textContent = label + ' — ' + configurations.slice(0,4).join('; ') + (configurations.length>4 ? `; ещё вариантов: ${configurations.length-4}` : '');
      };
      circle.addEventListener('mouseenter',detail);
      circle.addEventListener('focus',detail);
      circle.addEventListener('click',detail);
      circle.addEventListener('keydown',event => {if (event.key==='Enter'||event.key===' ') {event.preventDefault();detail();}});
      svg.append(circle);
    }
  }
  if(hasTrend) {
    const legend=document.createElement('span');legend.className='legend-item';
    const dash=document.createElement('span');dash.className='legend-line';legend.append(dash,'Линия регрессии');el('chart-legend').append(legend);
  }
  el('trend-summary').textContent=(hasTrend?'Пунктир — линейная регрессия по уникальным точкам, без учёта числа повторов. ':'')+trendNotes.join(' · ');
}
function sizeLengthChart(svg,minX,maxX) {
  const intervals = (maxX-minX)/Number(el('grid-step').value);
  const width = Math.max(300,svg.parentElement.clientWidth,intervals*50+90);
  svg.style.width=`${width}px`;
  svg.setAttribute('viewBox',`0 0 ${width} 470`);
  return width;
}
function drawLengthGrid(svg,minX,maxX,x,top,height) {
  const step = Number(el('grid-step').value);
  for (let value=Math.ceil(minX/step)*step; value<=maxX; value+=step) {
    svg.append(svgNode('line',{x1:x(value),y1:top,x2:x(value),y2:top+height,class:'grid-line length-grid','data-length':value}),
      svgNode('text',{x:x(value),y:top+height+26,'text-anchor':'middle',class:'axis-text length-label','data-length':value},format(value)));
  }
}
function drawVerticalGrid(svg,maxY,step,y,left,width) {
  const labelEvery = Math.max(1,Math.ceil(maxY/step/6));
  for (let i=0;i<=Math.floor(maxY/step+1e-9);i++) {
    const value=Number((i*step).toFixed(8)), py=y(value);
    svg.append(svgNode('line',{x1:left,y1:py,x2:left+width,y2:py,class:'grid-line vertical-grid','data-value':value}));
    if (i%labelEvery===0) svg.append(svgNode('text',{x:left-12,y:py+5,'text-anchor':'end',class:'axis-text'},format(value,2)));
  }
}
function renderHistogram(selected) {
  const valid = selected.filter(r => Number.isFinite(r.width) && r.width > 0);
  const counts = new Map();
  const comforts = [...new Set(valid.map(r=>r.comfort || 'Не указан'))].sort((a,b)=>a.localeCompare(b,'ru'));
  const comfortColor = comfort => ({'Комфорт':'#255ae8','Премиум':'#df730d'}[comfort] || '#697b91');
  el('comfort-legend').replaceChildren(...comforts.map(comfort=>{
    const item=document.createElement('span'); item.className='legend-item';
    const dot=document.createElement('span'); dot.className='legend-dot';dot.style.backgroundColor=comfortColor(comfort);
    item.append(dot,comfort); return item;
  }));
  const breakdown = new Map();
  for (const row of valid) counts.set(row.width, (counts.get(row.width) || 0) + 1);
  for (const row of valid) {
    if (!breakdown.has(row.width)) breakdown.set(row.width,new Map());
    const parts=breakdown.get(row.width), comfort=row.comfort || 'Не указан';
    parts.set(comfort,(parts.get(comfort)||0)+1);
  }
  const sizes = [...counts.keys()].sort((a,b) => a-b);
  const svg = el('histogram');
  let canvasWidth = Math.max(300, svg.parentElement.clientWidth);
  svg.style.width = `${canvasWidth}px`;
  svg.setAttribute('viewBox', `0 0 ${canvasWidth} 470`);
  svg.replaceChildren();
  el('histogram-count').textContent = `Всего изделий: ${format(valid.length)} · разных длин: ${sizes.length}`;
  el('histogram-details').textContent = 'Наведите на столбец или нажмите на него, чтобы увидеть количество.';
  if (!sizes.length) {
    svg.append(svgNode('text',{x:canvasWidth/2,y:235,'text-anchor':'middle',class:'axis-text'},'Нет изделий по выбранным фильтрам'));
    return;
  }
  const minX=sizes[0]-100, maxX=sizes[sizes.length-1]+100;
  canvasWidth = sizeLengthChart(svg,minX,maxX);
  const left=65, top=28, width=canvasWidth-90, height=330;
  const step=Math.max(1, Math.ceil(Math.max(...[...breakdown.values()].flatMap(parts=>[...parts.values()]))/5));
  const maxY=step*5;
  const x = value => left+(value-minX)/(maxX-minX)*width;
  const y = value => top+height-value/maxY*height;
  const gap = sizes.length > 1 ? Math.min(...sizes.slice(1).map((value,i)=>value-sizes[i])) : 100;
  const barWidth=Math.min(60,gap/(maxX-minX)*width*.7);
  drawLengthGrid(svg,minX,maxX,x,top,height);
  drawVerticalGrid(svg,maxY,Number(el('grid-count').value),y,left,width);
  for (const size of sizes) {
    const count=counts.get(size), px=x(size);
    const parts=breakdown.get(size);
    const summary=`Длина ${format(size)} мм · всего: ${format(count)} · `+comforts.map(c=>`${c}: ${parts.get(c)||0}`).join(' · ');
    for (const [comfortIndex,comfort] of comforts.entries()) {
      const amount=parts.get(comfort)||0;
      if (!amount) continue;
      const label=`${comfort}: ${amount} · длина ${format(size)} мм`;
      const partWidth=barWidth/comforts.length;
      const barX=px-barWidth/2+comfortIndex*partWidth;
      const bar=svgNode('rect',{x:barX,y:y(amount),width:Math.max(1,partWidth-1),height:y(0)-y(amount),fill:comfortColor(comfort),class:'histogram-bar','data-count':amount,'data-comfort':comfort,'data-length':size,tabindex:0,role:'button','aria-label':label});
      bar.append(svgNode('title',{},summary));
      const detail=()=> {el('histogram-details').textContent=summary;};
      bar.addEventListener('mouseenter',detail);bar.addEventListener('focus',detail);bar.addEventListener('click',detail);
      bar.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();detail();}});
      svg.append(bar);
      if(partWidth>=20) svg.append(svgNode('text',{x:barX+partWidth/2,y:y(amount)-7,'text-anchor':'middle',class:'axis-text'},format(amount)));
    }
  }
  svg.append(svgNode('text',{x:left+width/2,y:450,'text-anchor':'middle',class:'axis-title'},'Длина дивана, мм'),
    svgNode('text',{transform:'translate(18 193) rotate(-90)','text-anchor':'middle',class:'axis-title'},'Количество изделий'));
}
function renderFabricHistogram(selected) {
  const field=el('fabric-group').value, groups=new Map();
  for (const row of selected) {
    const name=row[field] || 'Не указана';
    if (!groups.has(name)) groups.set(name,{name,total:0,parts:new Map()});
    const group=groups.get(name),comfort=row.comfort||'Не указан';
    group.total++;group.parts.set(comfort,(group.parts.get(comfort)||0)+1);
  }
  const sorted=[...groups.values()].sort((a,b)=>b.total-a.total||a.name.localeCompare(b.name,'ru'));
  const shown=el('fabric-limit').value==='all'?sorted:sorted.slice(0,Number(el('fabric-limit').value));
  const shownCount=shown.reduce((sum,g)=>sum+g.total,0);
  el('fabric-count').textContent=`Изделий: ${selected.length} · ${field==='family'?'семейств':'наименований'}: ${groups.size} · показано: ${shown.length} (${shownCount} изделий)`;
  el('fabric-details').textContent='Наведите на столбец или нажмите на него, чтобы увидеть ткань и количество.';
  const svg=el('fabric-histogram'),canvasWidth=Math.max(300,svg.parentElement.clientWidth);
  const comforts=[...new Set(selected.map(r=>r.comfort||'Не указан'))].sort((a,b)=>a.localeCompare(b,'ru'));
  const left=canvasWidth<600?130:240, right=35, top=24, rowHeight=comforts.length*22+14, height=Math.max(100,shown.length*rowHeight);
  const width=canvasWidth-left-right;
  svg.setAttribute('viewBox',`0 0 ${canvasWidth} ${height+90}`);svg.replaceChildren();
  if (!shown.length) {
    svg.append(svgNode('text',{x:canvasWidth/2,y:80,'text-anchor':'middle',class:'axis-text'},'Нет изделий по выбранным фильтрам'));return;
  }
  const max=Math.max(...shown.flatMap(g=>[...g.parts.values()])),tick=Math.max(1,Math.ceil(max/4)),maxX=tick*4;
  const x=value=>left+value/maxX*width;
  for(let i=0;i<=4;i++) {
    const px=x(i*tick);
    svg.append(svgNode('line',{x1:px,y1:top-4,x2:px,y2:top+height,class:'grid-line'}),
      svgNode('text',{x:px,y:top+height+23,'text-anchor':'middle',class:'axis-text'},format(i*tick)));
  }
  shown.forEach((group,index)=>{
    const py=top+index*rowHeight, labelLimit=canvasWidth<600?16:30;
    const text=svgNode('text',{x:left-10,y:py+(comforts.length*22)/2+4,'text-anchor':'end',class:'axis-text'},group.name.length>labelLimit?group.name.slice(0,labelLimit-1)+'…':group.name);
    text.append(svgNode('title',{},group.name));svg.append(text);
    const summary=`${group.name} · всего: ${group.total} · `+comforts.map(c=>`${c}: ${group.parts.get(c)||0}`).join(' · ');
    for (const [comfortIndex,comfort] of comforts.entries()) {
      const count=group.parts.get(comfort)||0, barY=py+comfortIndex*22;
      const bar=svgNode('rect',{x:x(0),y:barY,width:count/maxX*width,height:18,fill:({'Комфорт':'#255ae8','Премиум':'#df730d'}[comfort]||'#697b91'),class:'histogram-bar',tabindex:0,role:'button','aria-label':`${group.name} · ${comfort}: ${count}`,'data-fabric':group.name,'data-count':count,'data-comfort':comfort});
      bar.append(svgNode('title',{},summary));
      const detail=()=>{el('fabric-details').textContent=summary;};
      bar.addEventListener('mouseenter',detail);bar.addEventListener('focus',detail);bar.addEventListener('click',detail);
      bar.addEventListener('keydown',event=>{if(event.key==='Enter'||event.key===' '){event.preventDefault();detail();}});
      svg.append(bar,svgNode('text',{x:x(count)+5,y:barY+14,class:'axis-text'},format(count)));
    }
  });
  svg.append(svgNode('text',{x:left+width/2,y:height+80,'text-anchor':'middle',class:'axis-title'},'Количество изделий'));
}
for (const id of ['series','chart-comfort','chart-family','fabric-group','fabric-limit']) el(id).addEventListener('change',renderChart);
for (const id of gridInputs) {
  el(id).addEventListener('change',()=> {if(el(id).reportValidity()) renderChart();});
  el(id).addEventListener('input',()=> {if(el(id).checkValidity()) renderChart();});
}
el('reset-chart').addEventListener('click',()=> {el('series').value='norm';el('chart-comfort').value='';el('chart-family').value='';el('grid-step').value='100';el('grid-consumption').value='0.5';el('grid-count').value='10';el('fabric-group').value='family';el('fabric-limit').value='15';renderChart();});
async function loadChart() {
  try {
    const response = await fetch('/api/state');
    if (!response.ok) throw new Error('Не удалось загрузить данные. Обновите страницу.');
    const data = await response.json(); rows = data.rows;
    for (const family of [...new Set(rows.map(r => r.family).filter(Boolean))].sort((a,b)=>a.localeCompare(b,'ru'))) {
      const option=document.createElement('option'); option.value=family; option.textContent=family; el('chart-family').append(option);
    }
    renderChart();
  } catch (error) {el('chart-count').textContent='Данные недоступны';el('chart-error').hidden=false;el('chart-error').textContent=error.message;}
}
loadChart();
window.addEventListener('resize',renderChart);
