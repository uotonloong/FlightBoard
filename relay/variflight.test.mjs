
import assert from 'node:assert/strict';
import test from 'node:test';
import {handle} from './variflight.mjs';

const origin='https://uotonloong.github.io';
const url='https://relay.example/variflight';
const key='Bearer testing-credential-only';
const req=(airport='HKG',o=origin)=>new Request(url,{method:'POST',headers:{
  Origin:o,Authorization:key,'Content-Type':'application/json'},body:JSON.stringify({airport})});
test('Only Pages origin and supported airport accepted',async()=>{
  const never=()=>assert.fail('invalid request forwarded');
  assert.equal((await handle(req('HKG','https://evil.example'),never)).status,403);
  assert.equal((await handle(req('LHR'),never)).status,400);
  const r=await handle(new Request(url,{method:'OPTIONS',headers:{Origin:origin}}),never);
  assert.equal(r.status,204);
  assert.equal(r.headers.get('Access-Control-Allow-Origin'),origin);
});
test('Relay performs MCP handshake and fixed schedule queries; no session or key leaks',async()=>{
  let calls=0;
  const r=await handle(req(),async (url,init)=>{
    assert.equal(url,'https://c-gw.variflight.com/chat_message/mcp/api');
    assert.equal(init.headers.Authorization,key);
    assert.equal(init.redirect,'error');
    const b=JSON.parse(init.body);calls++;
    if(calls===1){assert.equal(b.method,'initialize');return Response.json({id:1,result:{}},{headers:{'Mcp-Session-Id':'private-test-session'}});}
    assert.equal(init.headers['Mcp-Session-Id'],'private-test-session');
    if(calls===4){
      assert.equal(b.params.name,'getAirportWeatherBriefing');
      assert.deepEqual(b.params.arguments,{airportCode:'HKG'});
      return Response.json({id:calls,result:{structuredContent:{item:{latestWeather:{rows:[]}}}}});
    }
    assert.equal(b.params.name,'getAirportFlightBoard');
    assert.deepEqual(b.params.arguments,{local:'HKG',out:String(calls-2)});
    const data=JSON.stringify({id:calls,result:{structuredContent:{items:[{flightNumber:'CX100',flightStatus:'Boarding'}]}}});
    return new Response('event: message\ndata: '+data+'\n\n',{headers:{'Content-Type':'text/event-stream'}});
  });
  assert.equal(calls,4);assert.equal(r.status,200);assert.equal(r.headers.get('Mcp-Session-Id'),null);
  assert.equal(r.headers.get('Cache-Control'),'no-store');
  const result=await r.json();assert.deepEqual(result.dep,result.arr);
  assert.equal(result.dep.structuredContent.items[0].flightStatus,'Boarding');
  assert.deepEqual(result.weather.latestWeather.rows,[]);
});
test('Reject invalid or quota-limited credentials without relaying upstream error bodies',async()=>{
  for(const status of [401,429,500]){
    const r=await handle(req(),async()=>new Response('details',{status}));
    assert.equal(r.status,status===500?502:status);
    assert.equal(await r.text(),'');
  }
});
