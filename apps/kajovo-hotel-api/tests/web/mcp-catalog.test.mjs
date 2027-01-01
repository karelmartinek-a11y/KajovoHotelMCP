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
   assert.equal(params.arguments.limit,40);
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


test('All pages are timed, fresh only starts the first page and breakfast pins a revision',async t=>{
 globalThis.location={origin:'https://section.invalid'};
 t.after(()=>delete globalThis.location);
 const calls=[];
 let broken=false;
 t.mock.method(globalThis,'fetch',async(url,request)=>{
  const {id,method,params}=JSON.parse(request.body);
  if(method==='notifications/initialized')return new Response(null,{status:202});
  let result;
  if(method==='initialize')result={protocolVersion:params.protocolVersion,capabilities:{tools:{}}};
  if(method==='tools/list')result={tools:[{name:'housekeeping_board_list'},{name:'breakfast_service_list'}]};
  if(method==='tools/call'){
   const args=params.arguments;
   calls.push(args);
   const data=params.name==='housekeeping_board_list'
    ?{items:[{}],next_after_room_id:broken||!args.after_room_id?'second':null}
    :{items:[{}],revision:broken&&args.after?'other':'same',next_after:args.after?null:40};
   result={structuredContent:data};
  }
  return Response.json({jsonrpc:'2.0',id,result});
 });
 const {read}=await connectHotel(new AbortController().signal);
 await read('housekeeping_board_list',true);
 await read('breakfast_service_list');
 assert.equal(calls.length,4);
 assert.equal(calls[0].fresh,true);
 assert.equal(calls[1].after_room_id,'second');
 assert.equal(calls[1].fresh,undefined);
 assert.equal(calls[3].revision,'same');
 assert.equal(calls[3].after,40);
 broken=true;
 await assert.rejects(read('housekeeping_board_list',true));
 await assert.rejects(read('breakfast_service_list'));
});
