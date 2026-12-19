/* Parse the METAR and TAF text returned by VariFlight. Times are UTC seconds. */
(function(root){
  'use strict';
  function dayTime(day,hour,minute,ref){
    const d=new Date(ref), candidates=[];
    for(const offset of [-1,0,1,2]){
      const m=new Date(Date.UTC(d.getUTCFullYear(),d.getUTCMonth()+offset,1));
      const v=Date.UTC(m.getUTCFullYear(),m.getUTCMonth(),day,hour,minute);
      const check=new Date(v-hour*3600000-minute*60000);
      if(check.getUTCDate()===day)candidates.push(v);
    }
    return candidates.sort((a,b)=>Math.abs(a-ref)-Math.abs(b-ref))[0];
  }
  function span(token,now){
    const m=/^(\d{2})(\d{2})\/(\d{2})(\d{2})$/.exec(token||'');
    if(!m)return null;
    const [,d,h,ed,eh]=m.map(Number);
    if(h>24||eh>24)return null;
    const start=dayTime(d,h,0,now), end=dayTime(ed,eh,0,start+43200000);
    return end>start&&end-start<=172800000?[start,end]:null;
  }
  function periods(raw,now){
    const valid=raw.split(/\s+/).map(t=>span(t,now)).find(Boolean);
    if(!valid)return [];
    const parts=raw.split(/\b(FM\d{6}|BECMG|TEMPO|PROB(?:30|40)(?:\s+TEMPO)?)\b/);
    const groups=[['BASE',parts[0]]];
    for(let i=1;i<parts.length;i+=2)groups.push([parts[i],parts[i+1]]);
    const parsed=groups.map(([kind,body])=>{
      const words=body.trim().split(/\s+/);
      let range=kind==='BASE'?valid:words.map(t=>span(t,now)).find(Boolean);
      if(kind.startsWith('FM')){
        const t=kind.slice(2),start=dayTime(+t.slice(0,2),+t.slice(2,4),+t.slice(4,6),now);
        range=[start,valid[1]];
      }
      return {kind,words,range};
    });
    const out=[];
    parsed.forEach(({kind,words,range},i)=>{
      if(!range||!words.some(w=>/^(?:[-+]|VC)?(?:MI|PR|BC|DR|BL|SH|TS|FZ)?(?:DZ|RA|SN|SG|IC|PL|GR|GS|UP)$/.test(w)))return;
      let [start,end]=range;
      if(kind==='BASE'||kind.startsWith('FM')){
        const next=parsed.slice(i+1).find(x=>(x.kind.startsWith('FM')||x.kind==='BECMG')&&x.range);
        if(next)end=Math.min(end,next.range[0]);
      }
      if(end<=now||start>=now+21600000||end<=start)return;
      out.push({start:Math.floor(start/1000),end:Math.floor(end/1000),
        probability:kind.startsWith('PROB')?+kind.slice(4,6):null,
        temporary:kind==='TEMPO'||kind==='BECMG'||kind.startsWith('PROB')});
    });
    return out.sort((a,b)=>a.start-b.start).slice(0,2);
  }
  function normalize(item,now=Date.now()){
    const raw=String(item?.latestWeather?.rows?.[0]?.wob||'').toUpperCase();
    if(!/^(METAR|SPECI) /.test(raw))return null;
    const stamp=/\b(\d{2})(\d{2})(\d{2})Z\b/.exec(raw);
    if(!stamp)return null;
    const observed=dayTime(+stamp[1],+stamp[2],+stamp[3],now);
    if(!Number.isFinite(observed))return null;
    const wind=/\b(\d{3}|VRB)(\d{2,3})(?:G\d{2,3})?(KT|MPS|KMH)\b/.exec(raw);
    const temp=/\b(M?\d{2})\/(?:M?\d{2}|\/\/)\b/.exec(raw);
    const taf=String(item?.airportReports?.reports?.find(x=>String(x.type).toLowerCase()==='taf')?.origin||'').toUpperCase();
    return {observed:Math.floor(observed/1000),wind_direction:wind?.[1]??null,wind_speed:wind?+wind[2]:null,
      wind_unit:wind?.[3]??null,temperature:temp?(temp[1][0]==='M'?-Number(temp[1].slice(1)):+temp[1]):null,
      precipitation:taf?periods(taf,now):[],has_forecast:!!taf,source:'VariFlight METAR/TAF'};
  }
  root.flightboardWeather={normalize};
})(typeof globalThis!=='undefined'?globalThis:window);
