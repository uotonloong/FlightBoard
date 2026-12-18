/* Static Pages adapter. Keys stay in memory and are sent only to AirLabs. */
(() => {
  'use strict';
  const airports = new Set(['HKG','ZUH','CAN','SZX','MFM']);
  const cache = new Map(), busy = new Map(), last = new Map();
  let key = '', nextHkg = Infinity;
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
    if(!key)return response({},401);
    const u=new URL(path,'https://local.invalid'), code=u.searchParams.get('airport');
    if(!airports.has(code))return response({},400);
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
    document.body.append(gate);
    const form=gate.querySelector('form'), input=gate.querySelector('input'), alert=gate.querySelector('[role=alert]'), button=gate.querySelector('button');
    form.addEventListener('submit',async e=>{
      e.preventDefault();const supplied=input.value.trim();if(!supplied)return;
      button.disabled=true;alert.textContent='正在验证并读取香港航班…';
      try {
        await collect('HKG',supplied);key=supplied;input.value='';nextHkg=nextSlot();
        document.body.classList.add('web-unlocked');gate.remove();
        const lock=document.createElement('button');lock.type='button';lock.textContent='锁定';
        lock.title='清除本页密钥';lock.style.cssText='position:fixed;bottom:4px;right:4px;z-index:50;font:12px system-ui;background:#14243a;color:#b9d1e7;border:1px solid #315373;border-radius:4px;padding:3px 8px;cursor:pointer';
        lock.onclick=()=>{key='';cache.clear();location.reload()};document.body.append(lock);
        if(typeof poll==='function')poll();
      }catch(err){alert.textContent=err.message||'验证失败。';}
      finally{button.disabled=false;}
    });
  });
})();
