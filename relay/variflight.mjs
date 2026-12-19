
/** Optional Cloudflare Worker. Only accepts one airport code, two fixed VF calls. */
const UPSTREAM = 'https://c-gw.variflight.com/chat_message/mcp/api';
const AIRPORTS = new Set(['HKG','ZUH','CAN','SZX','MFM']);
const WEB_ORIGIN = 'https://uotonloong.github.io';

function send(status, body, origin) {
  const headers = {'Content-Type':'application/json','Cache-Control':'no-store',Vary:'Origin'};
  if(origin)Object.assign(headers,{'Access-Control-Allow-Origin':origin,'Access-Control-Allow-Methods':'POST, OPTIONS',
    'Access-Control-Allow-Headers':'Authorization, Content-Type','Access-Control-Max-Age':'600'});
  return new Response(body===null?null:JSON.stringify(body),{status,headers});
}
class Rejected extends Error {
  constructor(status){super('Upstream request rejected');this.status=status;}
}
async function rpc(fetcher, key, body, session) {
  const headers={Authorization:key,'Content-Type':'application/json',Accept:'application/json, text/event-stream'};
  if(session) headers['Mcp-Session-Id']=session;
  const res=await fetcher(UPSTREAM,{method:'POST',headers,body:JSON.stringify({jsonrpc:'2.0',...body}),
    redirect:'error',signal:AbortSignal.timeout(12000)});
  if(!res.ok)throw new Rejected([401,403,429].includes(res.status)?res.status:502);
  const text=await res.text();
  let reply;
  if(res.headers.get('Content-Type')?.includes('text/event-stream')){
    for(const block of text.split(/\r?\n\r?\n/)){
      const data=block.split(/\r?\n/).filter(line=>line.startsWith('data:')).map(line=>line.slice(5).trimStart()).join('\n');
      if(!data)continue;
      try{const message=JSON.parse(data);if(message.id===body.id)reply=message;}catch{}
    }
  }else reply=JSON.parse(text);
  if(reply?.id!==body.id||!reply.result||reply.error)throw new Rejected(502);
  return [reply.result,res.headers.get('Mcp-Session-Id')];
}
export async function handle(request, fetcher=fetch) {
  const {pathname}=new URL(request.url);
  if(pathname!=='/variflight') return send(404,null);
  if(request.headers.get('Origin')!==WEB_ORIGIN) return send(403,null);
  if(request.method==='OPTIONS') return send(204,null,WEB_ORIGIN);
  if(request.method!=='POST') return send(405,null,WEB_ORIGIN);
  const key=request.headers.get('Authorization');
  if(!/^Bearer [A-Za-z0-9._~+\/=-]{12,256}$/.test(key||''))return send(401,null,WEB_ORIGIN);
  if(!request.headers.get('Content-Type')?.startsWith('application/json'))return send(415,null,WEB_ORIGIN);
  let airport;
  try{
    const reader=request.body?.getReader();
    if(!reader)return send(400,null,WEB_ORIGIN);
    let length=0;const chunks=[];
    while(true){
      const {done,value}=await reader.read();
      if(done)break;
      length+=value.length;
      if(length>128){await reader.cancel();return send(413,null,WEB_ORIGIN);}
      chunks.push(value);
    }
    const raw=new Uint8Array(length);let i=0;
    for(const chunk of chunks){raw.set(chunk,i);i+=chunk.length;}
    ({airport}=JSON.parse(new TextDecoder().decode(raw)));
    if(!AIRPORTS.has(airport))return send(400,null,WEB_ORIGIN);
  }catch{return send(400,null,WEB_ORIGIN);}
  try{
    const [,session]=await rpc(fetcher,key,{id:1,method:'initialize',params:{
      protocolVersion:'2025-06-18',capabilities:{},clientInfo:{name:'FlightBoard',version:'2.0'}}});
    if(!session)throw new Rejected(502);
    const [dep]=await rpc(fetcher,key,{id:2,method:'tools/call',params:{name:'getAirportFlightBoard',arguments:{local:airport,out:'0'}}},session);
    const [arr]=await rpc(fetcher,key,{id:3,method:'tools/call',params:{name:'getAirportFlightBoard',arguments:{local:airport,out:'1'}}},session);
    let weather=null;
    try{
      const [w]=await rpc(fetcher,key,{id:4,method:'tools/call',params:{name:'getAirportWeatherBriefing',arguments:{airportCode:airport}}},session);
      weather=w?.structuredContent?.item||null;
    }catch{/* Flight results remain available if weather fails. */}
    return send(200,{dep,arr,weather},WEB_ORIGIN);
  }catch(error){return send(error instanceof Rejected?error.status:502,null,WEB_ORIGIN);}
}
export default {fetch(request){return handle(request);}};
