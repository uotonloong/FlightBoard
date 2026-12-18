/* Static Pages adapter. Keys stay in memory and are sent only to AirLabs. */
(() => {
  'use strict';
  const airports = new Set(['HKG','ZUH','CAN','SZX','MFM']);
  const cache = new Map(), busy = new Map(), last = new Map();
  let key = '', nextHkg = Infinity, mode = 'locked';
  let nextSnapshot = 0, snapshotInFlight = null, snapshot = null, snapshotFailed = false;
  const snapshotURL = 'https://huggingface.co/buckets/milleleaf/hk-airport-flights/resolve/live/flights.json';
  const openDataURL = 'https://data.gov.hk/en-data/dataset/aahk-team1-flight-info';
  const cacheKey = 'flightboard-hkg-public-snapshot-v1';
  const STALE_MS = 45 * 60 * 1000, EXPIRE_MS = 72 * 3600 * 1000;
  const expiry = stamp => Date.now() - stamp * 1000 > EXPIRE_MS;
  window.webBoardMode = () => mode;

  function normalizeSnapshot(raw) {
    const stamp = Math.floor(Date.parse(raw?.fetched_at) / 1000);
    if (!Number.isFinite(stamp) || stamp * 1000 > Date.now() + 600000 ||
        expiry(stamp) || !Array.isArray(raw.flights)) throw new Error('Invalid HKG snapshot');
    const dirs = {dep:{rows:[],updated:stamp},arr:{rows:[],updated:stamp}};
    const seen = new Set(), baseDay = raw.fetched_at.slice(0,10);
    for (const f of raw.flights) {
      if (f?.cargo !== false || typeof f.arrival !== 'boolean') continue;
      if (typeof f.date !== 'string' || !/^\d{4}-\d{2}-\d{2}$/.test(f.date) ||
          typeof f.time !== 'string' || !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(f.time)) continue;
      if (f.date < baseDay) continue;
      const k = f.arrival ? 'arr' : 'dep';
      const route = f.arrival ? f.origin : f.destination;
      const dest = Array.isArray(route) ? route.find(x => typeof x === 'string' && /^[A-Z0-9]{3}$/.test(x)) : null;
      const fid = typeof f.flight?.[0]?.no === 'string' ? f.flight[0].no.trim().replace(/\s+/g,'') : '';
      if (!dest || !/^[A-Z0-9]{2,8}$/.test(fid)) continue;
      const id = [k,f.date,f.time,fid,dest].join('|'); if (seen.has(id)) continue;
      seen.add(id);
      const local = typeof f.status_at === 'string' ? f.status_at.match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})(?::\d{2})?\+08:00$/) : null;
      const statusTime = local ? local[1] + ' ' + local[2] : '';
      const kind = String(f.status_kind||'').toLowerCase();
      const actual = k === 'arr' ? /^(landed|arrived|at gate)$/.test(kind) : /^(dep|departed)$/.test(kind);
      const name = typeof airportDisplayNames !== 'undefined' ? airportDisplayNames[dest] : null;
      dirs[k].rows.push({flight:fid,code:dest,place:name?.[0]||dest,place_en:name?.[2]||dest,
        date:f.date,plan:f.date+' '+f.time,actual:actual?statusTime:'',
        estimated:/^est/.test(kind)?statusTime:'',terminal:String(f.terminal||'').slice(0,12),
        gate:String(f.gate||'').slice(0,12),status:String(f.status||'').slice(0,100)});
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
  async function direction(code, kind, credential) {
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
        terminal:String(f[kind+'_terminal']||''),status:String(f.status||'')}];
    });
  }
  async function collect(code, credential=key) {
    if(busy.has(code))return busy.get(code);
    const task=(async()=>{
      // Sequential calls avoid sending a burst of requests to the provider.
      const dep=await direction(code,'dep',credential), arr=await direction(code,'arr',credential);
      const updated=Math.floor(Date.now()/1000);
      const board={dep:{rows:dep,updated},arr:{rows:arr,updated},source:'AirLabs',
        error:'',fallback:false,loading:false,interval:1800};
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
    return response(cache.get(code)||{dep:{rows:[]},arr:{rows:[]},source:'AirLabs',loading:false,interval:1800});
  };
  document.addEventListener('DOMContentLoaded',()=>{
    const gate=document.createElement('div');gate.id='web-key-gate';
    gate.innerHTML='<form><h2>FlightBoard</h2><p>请输入你自己的 AirLabs API 密钥以显示航班。查询会使用该密钥的额度。</p><label for="web-api-key">AirLabs API 密钥</label><input id="web-api-key" type="password" autocomplete="off" required><button type="submit">验证并显示</button><p role="alert" aria-live="polite"></p><p>密钥仅保留在本页内存中，直接发送至 AirLabs。</p></form>';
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
      lock.title=mode==='snapshot'?'切换到 AirLabs 密钥模式':'清除本页密钥';
      lock.style.cssText='position:fixed;bottom:4px;right:4px;z-index:50;font:12px system-ui;background:#14243a;color:#b9d1e7;border:1px solid #315373;border-radius:4px;padding:3px 8px;cursor:pointer';
      lock.onclick=()=>{key='';cache.clear();location.reload()};document.body.append(lock);
      if(mode==='snapshot'){
        for(const b of document.querySelectorAll('#nav button')){
          if(b.textContent==='HKG')continue;
          b.disabled=true;b.title='此机场需 AirLabs API 密钥';b.setAttribute('aria-disabled','true');
        }
        if(typeof choose==='function')choose('HKG');
      }else if(typeof poll==='function')poll();
    }
    skip.addEventListener('click',()=>{if(!button.disabled)unlock('snapshot')});
    form.addEventListener('submit',async e=>{
      e.preventDefault();const supplied=input.value.trim();if(!supplied)return;
      button.disabled=true;skip.disabled=true;alert.textContent='正在验证并读取香港航班…';
      try {
        await collect('HKG',supplied);key=supplied;input.value='';nextHkg=nextSlot();
        unlock('airlabs');
      }catch(err){alert.textContent=err.message||'验证失败。';}
      finally{button.disabled=false;skip.disabled=false;}
    });
  });
})();
