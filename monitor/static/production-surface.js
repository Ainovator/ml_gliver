'use strict';
// Triangles connect observed dimension pairs; no extrapolation beyond their hull.
window.ProductionSurface={
 solve(matrix,target){
  const n=target.length,a=matrix.map((r,i)=>[...r,target[i]]);
  for(let col=0;col<n;col++){
   let pivot=col;for(let r=col+1;r<n;r++)if(Math.abs(a[r][col])>Math.abs(a[pivot][col]))pivot=r;
   if(Math.abs(a[pivot][col])<1e-10)return null;
   [a[col],a[pivot]]=[a[pivot],a[col]];const divisor=a[col][col];for(let j=col;j<=n;j++)a[col][j]/=divisor;
   for(let r=0;r<n;r++)if(r!==col){const factor=a[r][col];for(let j=col;j<=n;j++)a[r][j]-=factor*a[col][j];}
  }
  return a.map(r=>r[n]);
 },
 regression(points){
  if(points.length<3)return null;
  const mx=points.reduce((a,p)=>a+p.x,0)/points.length,my=points.reduce((a,p)=>a+p.y,0)/points.length;
  const sx=Math.sqrt(points.reduce((a,p)=>a+(p.x-mx)**2,0)/points.length),sy=Math.sqrt(points.reduce((a,p)=>a+(p.y-my)**2,0)/points.length);
  if(!sx||!sy)return null;
  const features=(x,y)=>{const u=(x-mx)/sx,v=(y-my)/sy;return [1,u,v,u*u,u*v,v*v];};
  for(const size of [6,3]){
   if(points.length<size)continue;
   const matrix=Array.from({length:size},()=>Array(size).fill(0)),target=Array(size).fill(0);
   for(const p of points){const f=features(p.x,p.y);for(let i=0;i<size;i++){target[i]+=f[i]*p.z/points.length;for(let j=0;j<size;j++)matrix[i][j]+=f[i]*f[j]/points.length;}}
   // Check identifiability before regularizing curvature. Each dimension pair has equal weight.
   if(!this.solve(matrix,target))continue;
   for(let i=3;i<size;i++)matrix[i][i]+=.01;
   const coefficients=this.solve(matrix,target);
   if(coefficients)return {degree:size===6?2:1,predict:(x,y)=>features(x,y).slice(0,size).reduce((s,v,i)=>s+v*coefficients[i],0)};
  }
  return null;
 },
 regressionMesh(points,model){
  if(!model)return null;
  const hull=Array.from(d3.Delaunay.from(points,p=>p.x,p=>p.y).hull,i=>points[i]);
  const inside=(x,y)=>{let sign=0;for(let i=0;i<hull.length;i++){const a=hull[i],b=hull[(i+1)%hull.length],cross=(b.x-a.x)*(y-a.y)-(b.y-a.y)*(x-a.x);if(Math.abs(cross)<1e-6)continue;const next=Math.sign(cross);if(sign&&next!==sign)return false;sign=next;}return true;};
  const xmin=Math.min(...points.map(p=>p.x)),xmax=Math.max(...points.map(p=>p.x)),ymin=Math.min(...points.map(p=>p.y)),ymax=Math.max(...points.map(p=>p.y));
  const coords=new Map(points.map(p=>[JSON.stringify([p.x,p.y]),{x:p.x,y:p.y,z:model.predict(p.x,p.y)}]));
  for(let i=0;i<=32;i++)for(let j=0;j<=32;j++){const x=xmin+(xmax-xmin)*i/32,y=ymin+(ymax-ymin)*j/32;if(inside(x,y))coords.set(JSON.stringify([x,y]),{x,y,z:model.predict(x,y)});}
  const mesh=[...coords.values()],raw=d3.Delaunay.from(mesh,p=>p.x,p=>p.y).triangles,triangles=[];
  for(let i=0;i<raw.length;i+=3)triangles.push([raw[i],raw[i+1],raw[i+2]]);
  return {points:mesh,triangles};
 },
 prepare(rows,kind,basis){
  const groups=new Map(),valid=rows.filter(r=>Number.isFinite(r.width_mm)&&Number.isFinite(r.depth_mm)&&Number.isFinite(r[kind][basis]));
  for(const r of valid){const key=JSON.stringify([r.width_mm,r.depth_mm]);if(!groups.has(key))groups.set(key,[]);groups.get(key).push(r);}
  const points=[...groups.values()].map(rs=>{const values=rs.map(r=>r[kind][basis]);return {x:rs[0].width_mm,y:rs[0].depth_mm,z:values.reduce((a,b)=>a+b,0)/values.length,values,rows:rs};}).sort((a,b)=>a.x-b.x||a.y-b.y);
  const triangles=[];
  if(points.length>=3){
   const raw=d3.Delaunay.from(points,p=>p.x,p=>p.y).triangles;
   for(let n=0;n<raw.length;n+=3){const a=raw[n],b=raw[n+1],c=raw[n+2],p=points[a],q=points[b],r=points[c];
    // D3 perturbs collinear input; reject triangles with zero original area.
    if(Math.abs((q.x-p.x)*(r.y-p.y)-(q.y-p.y)*(r.x-p.x))>1e-6)triangles.push([a,b,c]);
   }
  }
  return {kind,points,triangles,valid};
 },
 async draw(container,rows,kinds,basis,rawPoints,mode='observed'){
  const unit=basis==='per_unit_minutes'?'мин/шт.':'мин/партию',series=kinds.map(k=>this.prepare(rows,k,basis)),traces=[];
  for(const s of series){
   const {points,triangles,kind}=s;if(!points.length)continue;
   const coords={x:points.map(p=>p.x),y:points.map(p=>p.y),z:points.map(p=>p.z)};
   s.model=mode==='regression'?this.regression(points):null;
   const fitted=s.model?this.regressionMesh(points,s.model):null;
   if(fitted){
    const p=fitted.points,t=fitted.triangles;
    traces.push({type:'mesh3d',x:p.map(v=>v.x),y:p.map(v=>v.y),z:p.map(v=>v.z),i:t.map(v=>v[0]),j:t.map(v=>v[1]),k:t.map(v=>v[2]),intensity:p.map(v=>v.z),
     colorscale:kind==='cut'?[[0,'#ffe4bc'],[1,'#c45b08']]:[[0,'#cfe9fa'],[1,'#2457b3']],opacity:.75,flatshading:false,
     showscale:kinds.length===1,colorbar:{title:{text:unit},thickness:14},name:names[kind]+' · регрессия',showlegend:false,
     hovertemplate:'Ширина: %{x:.0f} мм<br>Глубина: %{y:.0f} мм<br>Регрессия: %{z:.2f} '+unit+'<extra>'+names[kind]+'</extra>'});
   }
   if(mode==='observed'&&triangles.length){
    traces.push({type:'mesh3d',...coords,i:triangles.map(t=>t[0]),j:triangles.map(t=>t[1]),k:triangles.map(t=>t[2]),intensity:coords.z,
     colorscale:kind==='cut'?[[0,'#ffe4bc'],[1,'#c45b08']]:[[0,'#cfe9fa'],[1,'#2457b3']],opacity:.7,flatshading:false,
     showscale:kinds.length===1,colorbar:{title:{text:unit},thickness:14},hoverinfo:'skip',name:names[kind],showlegend:false});
    const edges=new Set(),lines={x:[],y:[],z:[]};
    for(const t of triangles)for(const [a,b]of [[t[0],t[1]],[t[1],t[2]],[t[2],t[0]]]){const key=[Math.min(a,b),Math.max(a,b)].join(':');if(edges.has(key))continue;edges.add(key);for(const field of ['x','y','z'])lines[field].push(points[a][field],points[b][field],null);}
    traces.push({type:'scatter3d',mode:'lines',...lines,line:{color:colors[kind],width:2},hoverinfo:'skip',showlegend:false});
   }
   traces.push({type:'scatter3d',mode:triangles.length?'markers':'lines+markers',...coords,name:names[kind],
    marker:{size:4,color:colors[kind],line:{color:'white',width:1}},line:{color:colors[kind],width:3},
    customdata:points.map(p=>[p.values.length,Math.min(...p.values),Math.max(...p.values),p.values.slice().sort((a,b)=>a-b).slice(0,20).map(v=>fmt(v,2)).join('; ')+(p.values.length>20?' …':'')]),
    hovertemplate:'Ширина: %{x} мм<br>Глубина: %{y} мм<br>Среднее: %{z:.2f} '+unit+'<br>Строк: %{customdata[0]}<br>Диапазон: %{customdata[1]:.2f}–%{customdata[2]:.2f}<br>Значения: %{customdata[3]}<extra>'+names[kind]+'</extra>'});
   if(rawPoints)traces.push({type:'scatter3d',mode:'markers',x:s.valid.map(r=>r.width_mm),y:s.valid.map(r=>r.depth_mm),z:s.valid.map(r=>r[kind][basis]),
    marker:{size:2.5,color:colors[kind],opacity:.5},name:names[kind]+' · исходные',showlegend:false,
    text:s.valid.map(r=>esc(r.product)),hovertemplate:'%{text}<br>%{x} × %{y} мм<br>%{z:.2f} '+unit+'<extra>'+names[kind]+'</extra>'});
  }
  const layout={margin:{l:0,r:0,t:10,b:0},paper_bgcolor:'white',font:{family:'Arial, sans-serif',color:'#42546b'},showlegend:kinds.length>1,
   uirevision:'time-surface',scene:{uirevision:'time-surface',dragmode:'turntable',aspectmode:'manual',aspectratio:{x:1.3,y:1,z:.85},
    xaxis:{title:{text:'Ширина, мм'},gridcolor:'#dae2ed',showbackground:true,backgroundcolor:'#f5f8fc'},
    yaxis:{title:{text:'Глубина, мм'},gridcolor:'#dae2ed',showbackground:true,backgroundcolor:'#f5f8fc'},
    zaxis:{title:{text:'Время, '+unit},rangemode:'tozero',gridcolor:'#dae2ed',showbackground:true,backgroundcolor:'#f5f8fc'},
    camera:{eye:{x:1.6,y:1.7,z:1.1},center:{x:0,y:0,z:0},up:{x:0,y:0,z:1}}},
   annotations:traces.length?[]:[{text:'Нет данных для выбранных параметров',showarrow:false,x:.5,y:.5,xref:'paper',yref:'paper'}]};
  await Plotly.react(container,traces,layout,{responsive:true,displaylogo:false,scrollZoom:true,modeBarButtonsToRemove:['toImage','pan3d','orbitRotation']});
  return series;
 }
};
