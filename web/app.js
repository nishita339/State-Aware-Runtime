const $=id=>document.getElementById(id),fmt=n=>Number(n).toLocaleString('en-US'),pct=(x,y)=>(x*100/y).toFixed(2)+'%';
let pooled=false,budget=5,method='ml',page=0,out=[],key='',rows=[];
const hints={ml:'The trained model ranks alerts by estimated error risk using cache history and visible readings.',threshold:'Stale readings closest to the temperature or humidity boundary come first.',hybrid:'Adds the ML and threshold ranks. The smallest combined rank gets checked first.',oldest:'The longest stretch without a successful refresh gets priority.',random:'Each batch is shuffled with the selected schedule’s tie order.',stale_random:'Stale readings come first, in random order.'};
for(let i=27001;i<=27010;i++)$('seed').add(new Option(i,i));
$('seed').add(new Option('All 10','all',false,false));$('seed').lastChild.hidden=true;
for(const b of [1,2,5,10,20]){
 const el=document.createElement('button');el.textContent=b+'%';el.onclick=()=>{budget=b;render()};$('budgets').append(el)
}
let previousSeed='27001';
function mode(p){
 if(p===pooled)return;
 if(p)previousSeed=$('seed').value;
 pooled=p;$('seed').lastChild.hidden=!p;$('seed').value=p?'all':previousSeed;
 if(!p)$('dataset').selectedIndex=0;render()
}
$('live').onclick=()=>mode(false);$('pooled').onclick=()=>mode(true);
for(let id of ['pattern','dataset','seed'])$(id).onchange=()=>render();
function render(){
 $('dataset').disabled=!pooled;$('seed').disabled=pooled;$('events').hidden=pooled;
 $('live').setAttribute('aria-pressed',!pooled);$('pooled').setAttribute('aria-pressed',pooled);
 for(let el of $('budgets').children)el.setAttribute('aria-pressed',parseInt(el.textContent)===budget);
 const p=$('pattern').value,s=$('seed').value,d=$('dataset').value;
 if(!pooled&&p+s!==key){out=simulate(p,+s);key=p+s}
 let scores=pooled?data.study[d].filter(r=>r.profile===p&&+r.budget===budget):stats(out,budget);
 scores.sort((a,b)=>b.caught-a.caught);
 const {errors,caught,checks}=scores.find(r=>r.method===method),rec=pct(caught,errors);
 $('context').textContent=(pooled?'Saved study · 10 schedules on one '+(d==='Intel Lab'?'282,866':'8,991')+'-reading trace':'Browser inference · 8,991 readings')+' · Simulated failures · '+fmt(checks)+' checks · '+fmt(errors)+' errors';
 $('bars').innerHTML=scores.map(({method:m,caught:c})=>'<button class="bar" aria-pressed="'+(method===m)+'" data-m="'+m+'"><span>'+methods[m]+'</span><div class="track"><i style="width:'+pct(c,errors)+'"></i></div><b>'+pct(c,errors)+'</b></button>').join('');
 for(let el of $('bars').children)el.onclick=()=>{method=el.dataset.m;render();$('bars').querySelector('[aria-pressed=true]').focus({preventScroll:true})};
 $('summary').innerHTML='<h2>'+methods[method]+'</h2><div class="big">'+rec+'</div><p>Recall across '+fmt(errors)+' incorrect alerts</p><div class="meter"><i style="width:'+rec+'"></i></div><div class="line"><b style="color:#aff3bc">'+fmt(caught)+' caught</b><b style="color:#ffc58f">'+fmt(errors-caught)+' missed</b></div>';
 $('explain').innerHTML='<b>'+pct(caught,checks)+' precision</b><p>'+fmt(caught)+' of '+fmt(checks)+' checks found an error.</p><p style="margin-top:14px">'+hints[method]+'</p>';
 if(!pooled)audit()
}
function audit(){
 page=0;const f=$('filter').value;
 rows=out.filter(e=>{let c=picked(e,method,budget);return f==='all'||(f==='check'?c:e.wrong&&c===(f==='hit'))}).map(e=>[e.ts,e.age,e.a,e.b,e.code,e.expected,picked(e,method,budget)?e.wrong?'Caught':'Verified':e.wrong?'Missed':'Unchecked']);
 show()
}
function show(){
 $('body').innerHTML=rows.slice(page*8,page*8+8).map(r=>'<tr>'+r.map((x,i)=>'<td class="'+(x==='Missed'?'bad':x==='Caught'?'good':'')+'">'+x+(i===1?' h':i===3?'%':'')+'</td>').join('')+'</tr>').join('');
 $('pages').textContent=rows.length?(page*8+1)+'–'+Math.min(rows.length,page*8+8)+' of '+fmt(rows.length):'No matching alerts';
 $('prev').disabled=!page;$('next').disabled=(page+1)*8>=rows.length;$('csv').disabled=!rows.length
}
$('filter').onchange=audit;$('prev').onclick=()=>{page--;show()};$('next').onclick=()=>{page++;show()};
$('csv').onclick=()=>{
 const a=document.createElement('a');a.href=URL.createObjectURL(new Blob(['time,age_hours,cached_temperature_C,cached_RH_pct,alert,expected,outcome\n'+rows.map(r=>r.join(',')).join('\n')],{type:'text/csv'}));
 a.download=['VeriSense-AI',$('seed').value,$('pattern').value,method,budget,$('filter').value].join('-')+'.csv';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
};
render()
