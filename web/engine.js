const methods={random:'Random',stale_random:'Random stale',oldest:'Oldest first',threshold:'Threshold',ml:'ML model',hybrid:'Hybrid'};
function predict(x){
 let z=data.base;
 for(const t of data.trees){
  let n=t[0];
  while(n[2])n=t[x[n[0]]<=n[1]?n[2]:n[3]];
  z+=n[4]
 }
 return 1/(1+Math.exp(-z))
}
function alertCode(a,b){return +(a>35)+2*(b>=80)}
function simulate(profile,seed){
 const sch=data.schedules[seed-27001],out=[];
 let history=[],ja=0,jb=0,lastTime;
 data.rows.forEach(([ts,t,rh],i)=>{
  const time=Date.parse(ts.replace(' ','T')+'Z'),first=time-lastTime!==3600000;
  lastTime=time;
  const src=sch[profile][i],age=i-src,[,a,b]=data.rows[src],code=alertCode(a,b),prev=out[i-1];
  if(first){history=[];ja=jb=0}
  else if(!age){ja=Math.abs(a-prev.a);jb=Math.abs(b-prev.b)}
  history.push([+(age>0),+(!first&&(a!==prev.a||b!==prev.b)),+(!first&&code!==prev.code)]);
  if(history.length>5)history.shift();
  const ml=predict([1,0,0,age,a,b,code,ja,jb,...[0,1,2].map(k=>history.reduce((s,h)=>s+h[k],0)),Math.abs(a-35.5),Math.abs(b-79.5),0,0]);
  out.push({ts,a,b,age,code,ml,tie:sch.tie[i],random:0,stale_random:+(age>0),oldest:age,threshold:age?-Math.min(Math.abs(a-35),Math.abs(b-80)):-Infinity,rank:{}})
 });
 for(let i=0;i<out.length;i+=100){
  const batch=out.slice(i,i+100);
  for(const m of Object.keys(methods)){
   if(m==='hybrid')batch.forEach(e=>e.hybrid=-e.rank.ml-e.rank.threshold);
   batch.sort((a,b)=>b[m]-a[m]||a.tie-b.tie).forEach((e,j)=>{e.rank[m]=j;e.size=batch.length})
  }
 }
 out.forEach((e,i)=>{e.expected=alertCode(...data.rows[i].slice(1));e.wrong=e.code!==e.expected});
 return out
}
const picked=(e,m,b)=>e.rank[m]<Math.floor(e.size*b/100);
function stats(out,b){
 const errors=out.filter(e=>e.wrong).length;
 return Object.keys(methods).map(method=>{
 const chosen=out.filter(e=>picked(e,method,b));
 return {method,checks:chosen.length,errors,caught:chosen.filter(e=>e.wrong).length}
 })
}
