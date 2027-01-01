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

test('Interrupted gateway only replays safe reads within one deadline',async t=>{
 globalThis.location={origin:'https://section.invalid'};
 t.after(()=>delete globalThis.location);
 const controller=new AbortController(),calls=[];
 let fail=null;
 t.mock.method(globalThis,'fetch',async(url,request)=>{
  const {id,method,params}=JSON.parse(request.body);
  if(method==='notifications/initialized')return new Response(null,{status:202});
  let result;
  if(method==='initialize')result={protocolVersion:params.protocolVersion,capabilities:{tools:{}}};
  if(method==='tools/list')result={tools:[{name:'breakfast_service_list'},{name:'hotel_cml_request_review'}]};
  if(method==='tools/call'){
   calls.push({params,id,signal:request.signal});
   if(fail)return fail(params);
   result={structuredContent:{items:[],revision:'r',next_after:40}};
   if(params.arguments.after===40){
    if(calls.length===2)throw new TypeError('connection reset');
    result.structuredContent.next_after=null;
   }
  }
  return Response.json({jsonrpc:'2.0',id,result});
 });
 const {read,review}=await connectHotel(controller.signal);
 await read('breakfast_service_list');
 assert.equal(calls.length,3);
 assert.deepEqual(calls[1].params,calls[2].params);
 assert.equal(calls[2].params.arguments.revision,'r');
 assert.equal(calls[1].signal,calls[2].signal);
 assert.notEqual(calls[1].id,calls[2].id);
 for(const [status,headers,count] of [[503,{},2],[502,{},2],[504,{},2],[503,{'Retry-After':'4'},1],[429,{},1],[403,{},1],[401,{},1]]){
  calls.length=0;
  fail=()=>new Response(null,{status,headers});
  await assert.rejects(read('breakfast_service_list'));
  assert.equal(calls.length,count);
 }
 calls.length=0;
 fail=()=>{throw new TypeError('lost acknowledgement');};
 await assert.rejects(review('a','approve','yes'));
 assert.equal(calls.length,1);
 fail=()=>{controller.abort();throw new TypeError('cancelled');};
 await assert.rejects(read('breakfast_service_list'));
 assert.equal(calls.length,2);
});
