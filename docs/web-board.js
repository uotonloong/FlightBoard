/* Static Pages adapter. Keys stay in memory and go only to their own provider. */
(() => {
  'use strict';
  const airports = new Set(['HKG','ZUH','CAN','SZX','MFM']);
  const cache = new Map(), busy = new Map(), last = new Map();
  let key = '', provider = '', nextHkg = Infinity, mode = 'locked';
  let nextSnapshot = 0, snapshotInFlight = null, snapshot = null, snapshotFailed = false;
  const snapshotURL = 'https://huggingface.co/buckets/milleleaf/hk-airport-flights/resolve/live/flights.json';
  const openDataURL = 'https://data.gov.hk/en-data/dataset/aahk-team1-flight-info';
  const cacheKey = 'flightboard-hkg-public-snapshot-v2';
  // Set only to the HTTPS URL of a relay deployed by the project owner.
  const VARIFLIGHT_RELAY = '';
  const unknown = /^(?:unknown|n\/a|null|未提供|未知|不詳|不详|[-—]+)?$/i;
  const usableStatus = v => !unknown.test(String(v??'').trim());
  const codeOf = v => typeof v === 'string' && /^[A-Z0-9]{3}$/.test(v);
  const flightOf = v => typeof v === 'string' ? v.trim().toUpperCase().replace(/[^A-Z0-9]/g,'') : '';
  const unique = a => [...new Set(a)];
  function providerFor(value) {
    if (/^[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}$/i.test(value)) return 'AirLabs';
    if (/^[A-Za-z0-9_-]{40}$/.test(value)) return 'VariFlight';
    return '';
  }
  const STALE_MS = 45 * 60 * 1000, EXPIRE_MS = 72 * 3600 * 1000;
  const expiry = stamp => Date.now() - stamp * 1000 > EXPIRE_MS;
  window.webBoardMode = () => mode;
  // Only an explicitly requested CAN lookup can populate this cache. The
  // automatic airport carousel must never make additional paid requests.
  window.webBoardCanRotate = () => {
    if(mode!=='airlabs'&&mode!=='variflight')return false;
    const b=cache.get('CAN'),now=Date.now();
    return ['dep','arr'].some(k=>(b?.[k]?.rows||[]).some(r=>{
      const date=String(r.date||'').match(/^\d{4}-\d{2}-\d{2}/)?.[0];
      const minute=String(r.plan||'').match(/(?:^|[T\s])(\d{1,2}):(\d{2})/);
      if(!date||!minute)return false;
      const t=Date.parse(date+'T'+minute[1].padStart(2,'0')+':'+minute[2]+':00+08:00');
      return t>now&&t<=now+6*3600000;
    }));
  };


  function normalizeSnapshot(raw) {
    const stamp = Math.floor(Date.parse(raw?.fetched_at) / 1000);
    if (!Number.isFinite(stamp) || stamp * 1000 > Date.now() + 600000 ||
        expiry(stamp) || !Array.isArray(raw.flights)) throw new Error('Invalid HKG snapshot');
    const dirs = {dep:{rows:[],updated:stamp},arr:{rows:[],updated:stamp}};
    const seen = new Map(), baseDay = raw.fetched_at.slice(0,10);
    for (const f of raw.flights) {
      if (f?.cargo !== false || typeof f.arrival !== 'boolean') continue;
      if (typeof f.date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(f.date) ||
          typeof f.time !== 'string' || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(f.time)) continue;
      if (f.date < baseDay) continue;
      const k = f.arrival ? 'arr' : 'dep';
      const route = f.arrival ? f.origin : f.destination;
      const codes = unique(Array.isArray(route) ? route.filter(codeOf) : []);
      const aliases = unique(Array.isArray(f.flight) ? f.flight.map(x=>flightOf(x?.no)).filter(x=>/^[A-Z0-9]{2,8}$/.test(x)) : []);
      const dest=codes[0], fid=aliases[0];
      if (!dest || !fid) continue;
      const id = [k,f.date,f.time,fid].join('|');
      const u = String(f.status_kind||'').trim();
      const kind = u.toLowerCase();
      const local = typeof f.status_at === 'string' ? f.status_at.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2})?\+08:00$/) : null;
      const statusTime = local ? local[1] + ' ' + local[2] : '';
      const actual = k === 'arr' ? /^(landed|arrived|at gate)$/.test(kind) : /^(dep|departed)$/.test(kind);
      const rawStatus = usableStatus(f.status) ? String(f.status).trim() : '';
      const status = (rawStatus || (u && (u + (local ? ' '+local[2] : '')))).slice(0,100);
      const name = typeof airportDisplayNames !== 'undefined' ? airportDisplayNames[dest] : null;
      const row={flight:fid,code:dest,codes,aliases,place:name?.[0]||dest,place_en:name?.[2]||dest,
        date:f.date,plan:f.date+' '+f.time,actual:actual?statusTime:'',
        estimated:/^est/.test(kind)?statusTime:'',terminal:String(f.terminal||'').slice(0,12),
        gate:String(f.gate||'').slice(0,12),hall:String(f.hall||'').toUpperCase().slice(0,12),
        belt:k==='arr'?String(f.baggage||'').trim().slice(0,12):'',
        status:status||'Scheduled',status_inferred:!status};
      const prior=seen.get(id);
      if(prior){
        prior.codes=unique([...prior.codes,...codes]);prior.aliases=unique([...prior.aliases,...aliases]);
        for(const field of ['hall','terminal','gate','belt']) if(!prior[field] && row[field]) prior[field]=row[field];
        if(prior.status_inferred && !row.status_inferred)
          for(const field of ['status','actual','estimated','status_inferred']) prior[field]=row[field];
      }else{seen.set(id,row);dirs[k].rows.push(row)}
    }
    if (!dirs.dep.rows.length || !dirs.arr.rows.length) throw new Error('Incomplete HKG snapshot');
    return { ...dirs, source:'HKIA', snapshot_mode:true, snapshot_at:stamp, interval:300, loading:false };
  }
  function readSavedSnapshot() {
    try {
      const x=JSON.parse(localStorage.getItem(cacheKey));
      if(x?.source==='HKIA' && Number.isFinite(x.snapshot_at) && !expiry(x.snapshot_at) &&
         Array.isArray(x.dep?.rows) && Array.isArray(x.arr?.rows)) return x;
    } catch {}
    return null;
  }
  async function getSnapshot(manual = false) {
    if (!snapshot) snapshot=readSavedSnapshot();
    if (snapshotInFlight) return snapshotInFlight;
    if (Date.now()<nextSnapshot) return snapshot;
    nextSnapshot=Date.now()+300000;
    const task=(async()=>{
      try {
        const r=await fetch(snapshotURL,{cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(12000)});
        if (!r.ok) throw new Error('HKG snapshot unavailable');
        const next = normalizeSnapshot(await r.json());
        if (!snapshot || next.snapshot_at >= snapshot.snapshot_at) {
          snapshot=next;
          try { localStorage.setItem(cacheKey,JSON.stringify(snapshot)); } catch {}
        }
        snapshotFailed=false;
      } catch { snapshotFailed=true; nextSnapshot=Date.now()+120000; }
      return snapshot;
    })();
    snapshotInFlight=task;
    try { return await task; } finally { snapshotInFlight=null; }
  }
  function publicBoard(latest) {
    if (!latest || expiry(latest.snapshot_at)) return {dep:{rows:[]},arr:{rows:[]},source:'HKIA',
      snapshot_mode:true,snapshot_unavailable:true,error:'HKIA snapshot unavailable',loading:false,interval:120};
    return {...latest, snapshot_stale:Date.now()-latest.snapshot_at*1000>STALE_MS,
      snapshot_cached:snapshotFailed, error:snapshotFailed?'HKIA snapshot feed unavailable; showing last copy':''};
  }
  function mergeAirportRows(providerRows, airportRows) {
    const rowsByKey=new Map(), used=new Map(), primary=new Map();
    for(const row of airportRows)
      for(const alias of row.aliases)
        for(const remote of row.codes){
          const k=[row.date,remote,alias].join('|');
          if(!rowsByKey.has(k))rowsByKey.set(k,new Set());
          rowsByKey.get(k).add(row);
        }
    const merged=[];
    for(const row of providerRows){
      const hits=rowsByKey.get([row.date,row.code,flightOf(row.flight)].join('|'));
      if(hits?.size!==1){merged.push(row);continue}
      const airport=[...hits][0], isPrimary=flightOf(row.flight)===airport.flight;
      const result={...row,flight:airport.flight,codes:airport.codes,aliases:airport.aliases};
      for(const field of ['terminal','gate','hall','belt'])if(airport[field])result[field]=airport[field];
      if(!airport.status_inferred){
        result.status=airport.status;
        if(airport.actual || airport.estimated || /^(At gate|Est at|Dep|Landed)\s+\d{1,2}:\d{2}/i.test(airport.status)){
          result.actual=airport.actual;result.estimated=airport.estimated;
        }
      }else if(!usableStatus(row.status))result.status=airport.status;
      if(used.has(airport)){
        if(isPrimary&&!primary.get(airport)){merged[used.get(airport)]=result;primary.set(airport,true)}
      }else{used.set(airport,merged.length);primary.set(airport,isPrimary);merged.push(result)}
    }
    return merged.concat(airportRows.filter(row=>!used.has(row)));
  }
  async function boardWithAirport(code, base){
    if(code!=='HKG')return base;
    const open=await getSnapshot();
    if(!open || Date.now()-open.snapshot_at*1000>STALE_MS)return base;
    const merged={...base,source:'HKIA + '+base.source,hkia_synced_at:open.snapshot_at,provider_updated:base.dep.updated};
    for(const k of ['dep','arr'])merged[k]={updated:Math.max(open.snapshot_at,base[k].updated),
      rows:mergeAirportRows(base[k].rows,open[k].rows)};
    return merged;
  }
  const response = (data, status=200) => new Response(JSON.stringify(data), {
    status, headers: {'Content-Type':'application/json'}
  });
  function nextSlot() {
    const now = Date.now(), shifted = new Date(now + 8*3600000);
    let slot = (Math.floor(now/1800000)+1)*1800000;
    const local = new Date(slot+8*3600000);
    if(local.getUTCHours()<7) {
      local.setUTCHours(7,0,0,0); slot=local.getTime()-8*3600000;
    }
    return slot;
  }
  async function airlabsDirection(code, kind, credential) {
    const other=kind==='dep'?'arr':'dep';
    const url=new URL('https://airlabs.co/api/v9/schedules');
    url.searchParams.set(kind+'_iata',code);
    url.searchParams.set('api_key',credential);
    url.searchParams.set('limit','50'); url.searchParams.set('offset','0');
    let r;
    try { r=await fetch(url,{cache:'no-store',credentials:'omit',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(30000)}); }
    catch { throw Error('无法连接 AirLabs，请检查网络或浏览器跨域限制。'); }
    if(!r.ok) throw Error('AirLabs 请求失败，请检查密钥和额度。');
    let body; try { body=await r.json(); } catch { throw Error('AirLabs 返回格式异常。'); }
    if(body.error || !Array.isArray(body.response)) throw Error('密钥无效、额度不足或接口暂不可用。');
    return body.response.flatMap(f=>{
      const flight=f.flight_iata||f.flight_icao, dest=f[other+'_iata'], plan=f[kind+'_time'];
      if(!flight||!dest||!plan)return [];
      const name=typeof airportDisplayNames!=='undefined'?airportDisplayNames[dest]:null;
      return [{flight:String(flight),code:String(dest),place:name?.[0]||String(dest),
        place_en:name?.[2]||String(dest),date:String(plan).slice(0,10),plan:String(plan),
        actual:String(f[kind+'_actual']||''),estimated:String(f[kind+'_estimated']||''),
        terminal:String(f[kind+'_terminal']||''),gate:String(f[kind+'_gate']||''),belt:kind==='arr'?String(f.arr_baggage||''):'',status:String(f.status||'')}];
    });
  }
  async function variBoard(code, credential) {
    if(!VARIFLIGHT_RELAY)throw Error('已识别飞常准 MCP 密钥。飞常准接口暂不支持网页版直连，未发送密钥。请用本机版、改填 AirLabs 密钥，或跳过查看香港快照。');
    let r;
    try{r=await fetch(VARIFLIGHT_RELAY,{method:'POST',headers:{Authorization:'Bearer '+credential,
      'Content-Type':'application/json'},body:JSON.stringify({airport:code}),credentials:'omit',
      cache:'no-store',redirect:'error',referrerPolicy:'no-referrer',signal:AbortSignal.timeout(45000)});}
    catch{throw Error('无法连接飞常准中转，请检查网络后重试。');}
    if(r.status===401||r.status===403)throw Error('飞常准密钥未通过验证。');
    if(r.status===429)throw Error('飞常准查询次数受限，请稍后重试。');
    if(!r.ok)throw Error('飞常准请求失败，请检查密钥、额度或稍后重试。');
    let body;try{body=await r.json();}catch{throw Error('飞常准航班数据格式异常。');}
    return [parseVariDirection(body.dep,'dep'),parseVariDirection(body.arr,'arr'),globalThis.flightboardWeather?.normalize(body.weather)];
  }
  function parseVariDirection(reply, kind) {
    if(reply?.isError)throw Error('飞常准暂未返回航班，请检查密钥权限与剩余额度。');
    let data=reply?.structuredContent;
    if(!Array.isArray(data?.items)){
      for(const c of reply?.content||[]){
        if(c?.type!=='text')continue;
        for(const v of [c.text,c.text?.slice(c.text.indexOf('{'))]){
          try{const parsed=JSON.parse(v);if(Array.isArray(parsed?.items)){data=parsed;break}}catch{}
        }
      }
    }
    if(!Array.isArray(data?.items))throw Error('飞常准航班数据格式异常。');
    const other=kind==='dep'?'arrival':'departure';
    const rows=data.items.flatMap(f=>{
      if(!f || typeof f!=='object')return [];
      const field=k=>String(f[k]??'').trim().slice(0,100);
      const flight=flightOf(field('flightNumber')), dest=field(other+'Code').toUpperCase(), plan=field(kind+'PlanHour');
      if(!flight||!codeOf(dest)||!plan)return [];
      const name=typeof airportDisplayNames!=='undefined'?airportDisplayNames[dest]:null;
      return [{flight,code:dest,place:name?.[0]||field(other+'City')||field(other+'Name')||dest,
        place_en:name?.[2]||dest,date:field(kind+'Date')||field('depDate'),plan,
        actual:field(kind+'ActHour'),estimated:field(kind+'EstHour'),terminal:field(kind+'Terminal'),
        gate:field(kind+'Gate'),status:field('flightStatus')}];
    });
    if(data.items.length && !rows.length)throw Error('无法解析飞常准航班字段。');
    return rows;
  }
  async function collect(code, credential=key, service=provider) {
    if(busy.has(code))return busy.get(code);
    const task=(async()=>{
      let dep,arr,weather;
      if(service==='VariFlight'){
        [dep,arr,weather]=await variBoard(code,credential);
      }else{
        dep=await airlabsDirection(code,'dep',credential);arr=await airlabsDirection(code,'arr',credential);
      }
      const updated=Math.floor(Date.now()/1000);
      const board={dep:{rows:dep,updated},arr:{rows:arr,updated},source:service,
        error:'',fallback:false,loading:false,interval:1800,weather};
      cache.set(code,board);last.set(code,Date.now());return board;
    })();
    busy.set(code,task);
    try{return await task;}finally{busy.delete(code);}
  }
  window.webBoardFetch=async function(path, options={}) {
    const u=new URL(path,'https://local.invalid'), code=u.searchParams.get('airport');
    if(!airports.has(code))return response({},400);
    if(mode==='snapshot'){
      if(code!=='HKG')return response({},403);
      if(u.pathname==='/api/refresh' && options.method==='POST'){
        await getSnapshot(true);return response({queued:false,loading:false,
          retry_after:Math.max(0,Math.ceil((nextSnapshot-Date.now())/1000))});
      }
      return u.pathname==='/api/board' ? response(publicBoard(await getSnapshot())) : response({},404);
    }
    if(!key)return response({},401);
    if(u.pathname==='/api/refresh' && options.method==='POST') {
      const remaining=Math.max(0,Math.ceil((300000-(Date.now()-(last.get(code)||0)))/1000));
      if(remaining)return response({queued:false,loading:false,retry_after:remaining});
      try{await collect(code);return response({queued:false,loading:false,retry_after:300});}
      catch{return response({queued:false,loading:false,retry_after:300},502);}
    }
    if(u.pathname!=='/api/board')return response({},404);
    if(code==='HKG' && Date.now()>=nextHkg) {
      nextHkg=nextSlot();
      try{await collect(code);}catch{/* Keep the last successful snapshot until the next slot. */}
    }
    const base=cache.get(code);
    return response(base?await boardWithAirport(code,base):{dep:{rows:[]},arr:{rows:[]},source:provider,loading:false,interval:1800});
  };
  document.addEventListener('DOMContentLoaded',()=>{
    const gate=document.createElement('div');gate.id='web-key-gate';
    gate.innerHTML='<form><h2>FlightBoard</h2><p>请输入航班数据密钥。常见格式自动识别；<span id="web-provider-note"></span></p><label for="web-api-key">航班数据密钥</label><input id="web-api-key" type="password" autocomplete="off" required><button type="submit">验证并显示</button><p role="alert" aria-live="polite"></p><p>密钥仅保留在本页内存中，只发送给识别或选定的数据源。首次手动选择 CAN 取得广州快照后，将与香港轮播；自动切换不会额外调用广州付费接口。</p></form>';
    gate.querySelector('#web-provider-note').textContent=VARIFLIGHT_RELAY ? '支持 AirLabs API Key 与飞常准 MCP Key。查询会使用该密钥额度。' : '网页版可直接使用 AirLabs；飞常准 MCP 可识别，联网查询待接入中转。';
    const picker=document.createElement('select');picker.id='web-provider';picker.setAttribute('aria-label','数据源');
    for(const [value,label] of [['','自动识别'],['AirLabs','AirLabs'],['VariFlight','飞常准 MCP']])
      picker.add(new Option(label,value));
    picker.style.cssText='display:block;margin-top:8px;padding:4px;background:#0b1928;color:#e7f2ff;border:1px solid #456581';
    gate.querySelector('input').after(picker);
    const skip=document.createElement('button');skip.type='button';skip.id='web-snapshot-skip';
    skip.textContent='跳过 · 只看香港快照';
    const caption=document.createElement('p');
    caption.append('免密钥模式仅显示香港机场进出港快照，非即时航班信息。数据：');
    const source=document.createElement('a'); source.href=openDataURL;source.textContent='Airport Authority Hong Kong / DATA.GOV.HK';
    source.target='_blank';source.rel='noopener noreferrer';source.style.color='inherit';caption.append(source);
    gate.querySelector('form').append(skip,caption);
    document.body.append(gate);
    const form=gate.querySelector('form'), input=gate.querySelector('input'), alert=gate.querySelector('[role=alert]'), button=gate.querySelector('button');
    function unlock(nextMode) {
      mode=nextMode;
      document.body.dataset.webBoardMode=mode;
      document.body.classList.add('web-unlocked');
      gate.remove();
      const lock=document.createElement('button');lock.type='button';lock.id='web-board-lock';
      lock.textContent=mode==='snapshot'?'输入密钥':'锁定';
      lock.title=mode==='snapshot'?'切换到密钥模式':'清除本页密钥';
      lock.style.cssText='position:fixed;bottom:4px;right:4px;z-index:50;font:12px system-ui;background:#14243a;color:#b9d1e7;border:1px solid #315373;border-radius:4px;padding:3px 8px;cursor:pointer';
      lock.onclick=()=>{key='';cache.clear();location.reload()};document.body.append(lock);
      if(mode==='snapshot'){
        for(const b of document.querySelectorAll('#nav button')){
          if(b.textContent==='HKG')continue;
          b.disabled=true;b.title='此机场需航班数据密钥';b.setAttribute('aria-disabled','true');
        }
        if(typeof choose==='function')choose('HKG');
      }else if(typeof poll==='function')poll();
    }
    skip.addEventListener('click',()=>{if(!button.disabled)unlock('snapshot')});
    form.addEventListener('submit',async e=>{
      e.preventDefault();const supplied=input.value.trim();if(!supplied)return;
      const service=picker.value||providerFor(supplied);
      if(!service){alert.textContent='无法按格式识别密钥，请在下拉框手动选择数据源。';return;}
      if(supplied.length>256||/\s/.test(supplied)){alert.textContent='请检查输入的密钥是否完整。';return;}
      button.disabled=true;skip.disabled=true;alert.textContent='正在验证并读取香港航班…';
      try {
        await collect('HKG',supplied,service);key=supplied;provider=service;input.value='';nextHkg=nextSlot();
        unlock(service==='VariFlight'?'variflight':'airlabs');
      }catch(err){alert.textContent=err.message||'验证失败。';}
      finally{button.disabled=false;skip.disabled=false;}
    });
  });
})();
