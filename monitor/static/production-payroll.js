'use strict';
const $=id=>document.getElementById(id),NS='http://www.w3.org/2000/svg';
const fmt=(n,d=0)=>n==null?'—':Number(n).toLocaleString('ru-RU',{maximumFractionDigits:d});
const names={cut:'Резка',glue:'Склейка'},colors={cut:'#dc781f',glue:'#326bc4'};
let monthlyData=[];
function node(tag,attrs={},text){const n=document.createElementNS(NS,tag);for(const[k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!==undefined)n.textContent=text;return n;}
function renderPayroll(rows){
 const rate=$('payroll-rate').valueAsNumber;
 const salary=minutes=>minutes==null||!Number.isFinite(rate)||rate<0?null:Math.round(minutes*rate*100)/100;
 const sum=values=>values.some(v=>v!=null)?Math.round(values.reduce((a,v)=>a+(v??0),0)*100)/100:null;
 const money=value=>value==null?'—':fmt(value,2)+' ₽';
 const monthNames=['Янв','Фев','Мар','Апр','Май','Июн','Июл','Авг','Сен','Окт','Ноя','Дек'];
 const series=rows.map(r=>({cut:salary(r.cut_minutes),glue:salary(r.glue_minutes)}));
 const cut=sum(series.map(r=>r.cut)),glue=sum(series.map(r=>r.glue));
 $('payroll-cut').textContent=money(cut);$('payroll-glue').textContent=money(glue);$('payroll-total').textContent=money(sum([cut,glue]));
 $('payroll-cut-average').textContent=money(cut==null?null:cut/12);$('payroll-glue-average').textContent=money(glue==null?null:glue/12);
 $('payroll-months').innerHTML=rows.map((r,i)=>`<tr><td>${monthNames[i]}</td><td>${fmt(r.quantity,1)}</td><td>${fmt(r.cut_minutes,2)}<small>Учтено ${fmt(r.cut_quantity,1)} шт.</small></td><td>${fmt(series[i].cut,2)}</td><td>${fmt(r.glue_minutes,2)}<small>Учтено ${fmt(r.glue_quantity,1)} шт.</small></td><td>${fmt(series[i].glue,2)}</td><td>${fmt(sum([series[i].cut,series[i].glue]),2)}</td></tr>`).join('');
 const svg=$('payroll-chart');svg.replaceChildren();
 const W=Math.max(850,svg.parentElement.clientWidth),H=340,L=88,R=24,T=28,B=48,PH=H-T-B,PW=W-L-R;
 const maximum=Math.max(1,...series.flatMap(r=>[r.cut??0,r.glue??0])),step=Math.pow(10,Math.floor(Math.log10(maximum/4))),tick=Math.ceil(maximum/4/step)*step,ymax=tick*4;
 svg.setAttribute('viewBox',`0 0 ${W} ${H}`);
 const y=v=>T+PH-v/ymax*PH,group=PW/12,bar=Math.min(24,group*.32);
 svg.append(node('text',{x:L,y:16,class:'monthly-axis'},'Зарплата, ₽'));
 for(let i=0;i<=4;i++){const v=i*tick;svg.append(node('line',{x1:L,x2:W-R,y1:y(v),y2:y(v),class:'monthly-grid'}),node('text',{x:L-10,y:y(v)+4,'text-anchor':'end',class:'monthly-axis'},fmt(v,2)));}
 series.forEach((r,i)=>{const x=L+group*(i+.5);svg.append(node('text',{x,y:H-18,'text-anchor':'middle',class:'monthly-axis'},monthNames[i]));
  ['cut','glue'].forEach((kind,j)=>{if(r[kind]==null)return;const rect=node('rect',{x:x+(j===0?-bar-2:2),y:y(r[kind]),width:bar,height:Math.max(0,y(0)-y(r[kind])),fill:colors[kind],tabindex:0});
   const title=`${monthNames[i]} · ${names[kind]}: ${money(r[kind])} · ${fmt(rows[i][kind+'_minutes'],2)} мин`;rect.setAttribute('aria-label',title);rect.append(node('title',{},title));svg.append(rect);
  });
 });
}
function render(){
 if(!monthlyData.length)return;
 const rows=monthlyData.map(r=>({...r,quantity:$('exclude-no-times').checked?r.quantity_with_time:r.quantity}));
 renderPayroll(rows);
}
$('payroll-rate').addEventListener('input',render);
$('exclude-no-times').addEventListener('change',render);
window.addEventListener('resize',render);
async function load(){try{
 const response=await fetch('/api/production-monthly');
 if(!response.ok)throw Error('HTTP '+response.status);
 monthlyData=await response.json();
 if(monthlyData.length!==12)throw Error('В месячном отчёте должно быть 12 месяцев');
 render();
}catch(e){$('load-error').hidden=false;$('load-error').textContent='Не удалось загрузить отчёт. '+e.message;}}
load();
