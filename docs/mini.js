
const URL_SNAPSHOT='https://huggingface.co/buckets/milleleaf/hk-airport-flights/resolve/live/flights.json';
const PAGE=4, REFRESH=300000, STALE=2700000, MAX_AGE=259200000, WINDOW=6*3600000;
const $=id=>document.getElementById(id), pages={dep:0,arr:0}, views={dep:[],arr:[]};
const hk=t=>new Date(t+28800000).toISOString().slice(0,10);
let dir=new URLSearchParams(location.search).get('view')==='arr'?'arr':'dep', snapshot=null, loading=false, retry=false, started=false;
function parsed(data){
  const at=Date.parse(data?.fetched_at);
  if(!Number.isFinite(at)||at>Date.now()+600000||Date.now()-at>MAX_AGE||!Array.isArray(data?.flights))throw Error('bad snapshot');
  return {at,flights:data.flights};
}
function status(f){
  const raw=String(f.status_kind||f.status||'').trim().toLowerCase();
  for(const [reg,label,tone] of [
    [/^cancel/,'取消','alert'],[/^delay/,'延误','alert'],[/^boarding soon/,'即将登机','active'],
    [/^boarding/,'登机中','active'],[/^final call/,'催促登机','active'],[/^gate closed/,'登机结束','alert'],
    [/^dep/,'已起飞','active'],[/^at gate/,'已抵登机口','active'],[/^landed/,'已降落','active'],
    [/^est/,'预计',''],[/^divert/,'备降','alert']]){
    if(reg.test(raw)) {const time=typeof f.status_at==='string'?f.status_at.match(/T(\d{2}:\d{2})/):null;return [label+(label==='预计'&&time?' '+time[1]:''),tone];}
  }
  return [/^(?:|unknown|n\/a|null|未提供)$/.test(raw)?'计划':String(f.status||f.status_kind).trim().slice(0,28),''];
}
function select(data, now, mode){
  if(!data)return [];
  const old=(now-data.at)>STALE, anchor=old?data.at:now, results=[], seen=new Set();
  for(const f of data.flights){
    if(f?.cargo!==false||f.arrival!==(mode==='arr')||typeof f.date!=='string'||typeof f.time!=='string'||
      !/^\d{4}-\d{2}-\d{2}$/.test(f.date)||!/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(f.time))continue;
    const t=Date.parse(f.date+'T'+f.time+':00+08:00');
    if(t<anchor-15*60000||t>anchor+WINDOW)continue;
    const no=String(f.flight?.[0]?.no||'').toUpperCase().replace(/\s/g,'');
    const places=f.arrival?f.origin:f.destination;
    const remote=Array.isArray(places)?[...new Set(places.filter(p=>typeof p==='string'&&/^[A-Z0-9]{3}$/.test(p)))].join(' / '):'';
    const id=[t,no,remote].join('|');if(seen.has(id)||!remote||!/^[A-Z0-9]{2,8}$/.test(no))continue;
    seen.add(id);results.push({t,no,remote,time:f.time,status:status(f)});
  }
  return results.sort((a,b)=>a.t-b.t||a.no.localeCompare(b.no));
}
function render(animate=false){
  const now=Date.now();if(snapshot && now-snapshot.at>MAX_AGE)snapshot=null;
  for(const k of ['dep','arr'])views[k]=select(snapshot,now,k);
  const rows=views[dir], count=Math.max(1,Math.ceil(rows.length/PAGE));
  pages[dir]=Math.min(pages[dir],count-1);
  for(const k of ['dep','arr'])$(k).setAttribute('aria-pressed',String(k===dir));
  $('prev').disabled=pages[dir]===0;$('next').disabled=pages[dir]>=count-1;
  $('page').value=(pages[dir]+1)+' / '+count;
  const note=snapshot?(now-snapshot.at>STALE?'历史快照':retry?'暂用上次快照':''):(started?'暂未取得航班快照':'正在读取…');
  $('note').hidden=!note;$('note').textContent=note;
  const chunk=rows.slice(pages[dir]*PAGE,pages[dir]*PAGE+PAGE);
  const signature=JSON.stringify([dir,pages[dir],chunk]);
  if($('rows').dataset.signature===signature)return;
  $('rows').dataset.signature=signature;
  $('rows').replaceChildren(...Array.from({length:PAGE},(_,i)=>{
    const item=chunk[i], row=document.createElement('div');row.className='row'+(animate?' flip':'');
    row.style.setProperty('--i',i);
    const cells=item?[item.time,item.no,item.remote,item.status[0]]:['—','—','—','—'];
    for(let j=0;j<cells.length;j++){
      const span=document.createElement('span');span.textContent=cells[j];
      if(j===0)span.className='time';if(j===1)span.className='number';if(j===3&&item)span.dataset.tone=item.status[1];span.title=cells[j];
      row.append(span);
    }return row;
  }));
}
function choose(next){dir=next;const url=new URL(location.href);url.searchParams.set('view',dir);history.replaceState(null,'',url);render(true)}
$('dep').onclick=()=>choose('dep');$('arr').onclick=()=>choose('arr');
$('prev').onclick=()=>{if(pages[dir]>0){pages[dir]--;render(true)}};
$('next').onclick=()=>{if((pages[dir]+1)*PAGE<views[dir].length){pages[dir]++;render(true)}};
async function update(){
  if(loading)return;loading=true;
  try{
    const r=await fetch(URL_SNAPSHOT,{cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(12000)});
    if(!r.ok)throw Error('unavailable');const candidate=parsed(await r.json());
    if(!snapshot||candidate.at>=snapshot.at)snapshot=candidate;retry=false;
  }catch{retry=true}finally{loading=false;started=true;render()}
}
render();update();setInterval(update,REFRESH);document.addEventListener('visibilitychange',()=>{if(!document.hidden)render()});