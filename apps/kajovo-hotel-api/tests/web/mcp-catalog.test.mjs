import test from 'node:test';
import assert from 'node:assert/strict';
import {connectHotel} from '../../app/web_ui/mcp-catalog.js';

test('Signed section catalog negotiates the protocol and reads only listed boards',async t=>{
 globalThis.location={origin:'https://section.invalid'};
 t.after(()=>delete globalThis.location);
 const methods=[];
 const wire=t.mock.method(globalThis,'fetch',async(url,request)=>{
  assert.equal(url.href,'https://section.invalid/sections/hotel/mcp');
  assert.match(request.headers.Accept,/text\/event-stream/);
  assert.deepEqual([...new Headers(request.headers).keys()].sort(),['accept','content-type']);
  const {id,method,params}=JSON.parse(request.body);
  methods.push(method);
  if(method==='notifications/initialized'){
   assert.equal(id,undefined);
   return new Response(null,{status:202});
  }
  let result;
  if(method==='initialize')result={protocolVersion:params.protocolVersion,capabilities:{tools:{}}};
  if(method==='tools/list')result=params.cursor?{tools:[{name:'hotel_overview_get'}]}:{tools:[{name:'housekeeping_board_list'}],nextCursor:'two'};
  if(method==='tools/call'){
   assert.equal(params.name,'housekeeping_board_list');
   assert.equal(params.arguments.limit,1);
   result={structuredContent:{items:[]}};
  }
  return Response.json({jsonrpc:'2.0',id,result});
 });
 const {tools,read}=await connectHotel(new AbortController().signal);
 assert.equal(tools.length,2);
 await assert.rejects(read('breakfast_service_list'));
 await assert.rejects(read('hotel_smtp_test'));
 assert.equal(typeof await read('housekeeping_board_list'),'number');
 assert.deepEqual(methods,['initialize','notifications/initialized','tools/list','tools/list','tools/call']);
 wire.mock.mockImplementation(async()=>Response.json({jsonrpc:'2.0',id:'unrelated',result:{}}));
 await assert.rejects(connectHotel(new AbortController().signal));
});
