import {getRole,prefix} from './api.js';
import {t} from './i18n.js';
import {button,el,modal,notice} from './ui.js';

// The signed CML gateway supplies the existing user's section assertion and CSRF.
// The Hotel SDK is stateless and returns JSON. Never offer an arbitrary RPC console.
export async function connectHotel(signal){
 const target=new URL(prefix+'mcp',location.origin),role=getRole();
 if(role)target.searchParams.set('_role',role);
 // CML accepts a narrow preflight header set. Its gateway signs the body and
 // forwards Accept and Content-Type. Negotiate the version in initialize.
 const protocol='2025-11-25';
 async function rpc(method,params,notify=false){
  // The gateway re-signs each HTTP request. Reconnect once within the same
  // deadline, with a new RPC id but the exact same day, cursor and revision.
  const safe=method==='initialize'||method==='tools/list'||(method==='tools/call'&&
   ['housekeeping_board_list','breakfast_service_list','housekeeping_status_list'].includes(params.name));
  const deadline=AbortSignal.any([signal,AbortSignal.timeout(32000)]);
  for(let attempt=0;;attempt++){
   deadline.throwIfAborted();
   const id=crypto.randomUUID();
   const body=JSON.stringify({jsonrpc:'2.0',...notify?{}:{id},method,params});
   let response,reply;
   try{
    response=await fetch(target,{
     method:'POST',signal:deadline,cache:'no-store',
     headers:{Accept:'application/json, text/event-stream','Content-Type':'application/json'},body
    });
    if(response.ok){
     if(notify)return;
     reply=await response.json();
     if(reply?.jsonrpc!=='2.0'||reply.id!==id||reply.error||!reply.result)throw Error('MCP');
     return reply.result;
    }
    if(![502,503,504].includes(response.status)||response.headers.has('Retry-After'))throw Error('MCP');
    await response.body?.cancel();
   }catch(error){
    if(!(error instanceof TypeError))throw error;
   }
   if(!safe||attempt||deadline.aborted)throw Error('MCP');
   await new Promise(resolve=>setTimeout(resolve,120));
  }
 }
 const hello=await rpc('initialize',{protocolVersion:protocol,clientInfo:{name:'kajovo-hotel-cml',version:'1.0'},capabilities:{}});
 if(hello.protocolVersion!==protocol||!hello.capabilities?.tools)throw Error('MCP');
 await rpc('notifications/initialized',{},true);
 const seen=new Set(),tools=[];
 let cursor;
 do{
  if(seen.has(cursor)||seen.size>=20)throw Error('MCP');
  seen.add(cursor);
  const page=await rpc('tools/list',cursor?{cursor}:{});
  tools.push(...page.tools);
  cursor=page.nextCursor;
 }while(cursor);
 const names=new Set(tools.map(tool=>tool.name));
 if(names.size!==tools.length)throw Error('MCP');
 const read=async(name,fresh=false)=>{
  if(!['housekeeping_board_list','breakfast_service_list','housekeeping_status_list'].includes(name)||!names.has(name))throw Error('MCP');
  const day=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Prague'}).format(new Date());
  const start=performance.now();
  const live=name==='housekeeping_status_list';
  const rooms=name==='housekeeping_board_list';
  const seen=new Set();
  let next,revision;
  do{
   if(seen.has(next)||seen.size>=50)throw Error('MCP');
   seen.add(next);
   const args=live?{}:{day,limit:40};
   if(rooms&&fresh&&next===undefined)args.fresh=true;
   if(next!==undefined){
    if(rooms)args.after_room_id=next;
    else Object.assign(args,{after:next,revision});
   }
   const result=await rpc('tools/call',{name,arguments:args});
   const data=result.structuredContent;
   if(result.isError||!Array.isArray(data?.[live?'rooms':'items']))throw Error('MCP');
   next=live?null:data[rooms?'next_after_room_id':'next_after'];
   if(!rooms&&!live){
    if(revision!==undefined&&revision!==data.revision)throw Error('MCP');
    revision=data.revision;
   }
   if(next!=null&&(rooms?typeof next!=='string'||!next:!Number.isSafeInteger(next)||next<=0||!revision))throw Error('MCP');
  }while(next!=null);
  return Math.round(performance.now()-start);
 };
 const review=async(ref,action,confirmation,password)=>{
  const name='hotel_cml_request_review';
  if(!names.has(name))throw Error('MCP');
  const args={ref,action,confirmation};
  const result=await rpc('tools/call',{name,arguments:args,
   ...(password?{_meta:{'hcasc.cz/smtpPassword':password}}:{})});
  if(result.isError||!result.structuredContent?.state)throw Error('MCP');
  return result.structuredContent;
 };
 return {tools,read,review:names.has('hotel_cml_request_review')?review:null};
}

function requestPanel(review,tools){
 const ref=el('input',{type:'text',maxlength:36,autocomplete:'off',spellcheck:'false','aria-label':t('Kód žádosti ChatGPT')});
 const detail=el('div',{'aria-live':'polite'});
 const warn=()=>notice(t('Neověřeno'),'warning');
 let turn=0;
 ref.addEventListener('input',()=>{turn++;detail.replaceChildren();});
 const inspect=button(t('Zkontrolovat žádost'),async()=>{
  const id=ref.value.trim(),start=++turn;
  detail.replaceChildren();
  if(!/^[a-f0-9]{8}-[a-f0-9]{4}-4[a-f0-9]{3}-[89ab][a-f0-9]{3}-[a-f0-9]{12}$/i.test(id)){
   detail.append(warn());
   return;
  }
  inspect.disabled=true;
  try{
   const data=await review(id,'inspect');
   if(turn!==start)return;
   const tool=tools.find(t=>t.name===data.tool);
   if(!tool||!data.confirmation||data.state!=='pending')throw Error('MCP');
   const smtp=tool.name==='hotel_smtp_configure';
   const password=el('input',{type:'password','aria-label':t('Nové heslo SMTP'),autocomplete:'new-password',maxlength:1024});
   const decide=async action=>{
    if(start!==turn)return;
    turn++;
    ref.disabled=inspect.disabled=true;
    const secret=smtp&&action==='execute'?password.value:'';
    password.value='';
    detail.replaceChildren(notice(t('Načítání')));
    try{
     const answer=await review(id,action,data.confirmation,secret);
     if(answer.state!==(action==='execute'?'completed':'cancelled'))throw Error('MCP');
     detail.replaceChildren(notice(action==='execute'?t('Výsledek čeká na vyzvednutí v ChatGPT.'):t('Žádost zrušena.')));
     ref.value='';
    }catch{detail.replaceChildren(notice(t('Výsledek není ověřen. Zápis neopakujte, ověřte účtenku.'),'warning'));}
    finally{ref.disabled=inspect.disabled=false;}
   };
   detail.replaceChildren(el('strong',{},tool.name),el('p',{},tool.description),
    el('pre',{class:'mcp-arguments',dir:'ltr'},JSON.stringify(data.arguments,null,2)),
    ...(smtp?[el('label',{class:'field'},t('Nové heslo SMTP'),password)]:[]),
    el('div',{class:'actions'},button(t('Odmítnout žádost'),()=>decide('cancel')),
     button(t('Provést a předat výsledek do ChatGPT'),()=>decide('execute'),'primary')));
  }catch{if(start===turn)detail.replaceChildren(warn());}
  finally{inspect.disabled=false;}
 });
 return el('details',{},el('summary',{},'ChatGPT'),el('label',{class:'field'},t('Kód žádosti ChatGPT'),ref),
  el('div',{class:'actions'},inspect),detail);
}

export function catalogButton(){
 return button(t('Nástroje MCP'),event=>{
  // WebKit does not focus a button activated by mouse. Give showModal
  // a return target before it records the previously focused element.
  event.currentTarget.focus({preventScroll:true});
  const controller=new AbortController();
  const output=el('div',{'aria-live':'polite'},t('Načítání'));
  modal(t('Nástroje MCP'),()=>output,{onClose:()=>controller.abort()});
  void connectHotel(controller.signal).then(({tools,read,review})=>{
   const version=tools[0]?._meta?.['hcasc.cz/applicationVersion']??'';
   const checks=el('div',{class:'actions'});
   for(const [name,title,fresh] of [['housekeeping_board_list',t('Pokoje a úklid')],['housekeeping_board_list',t('Čerstvá data pokojů'),true],['breakfast_service_list',t('Snídaně')],['housekeeping_status_list',t('Stav pokojů')]]){
    if(!tools.some(tool=>tool.name===name))continue;
    const run=button(title,async()=>{
     run.disabled=true;
     run.textContent=title+' …';
     try{run.textContent=title+' · '+await read(name,fresh)+' ms';}
     catch{run.textContent=title+' · '+t('Neověřeno');}
     finally{run.disabled=false;}
    });
    checks.append(run);
   }
   const list=el('div',{class:'mcp-tools'});
   const search=el('input',{type:'search','aria-label':t('Nástroje MCP'),placeholder:t('Nástroje MCP')});
   function filter(){
    const term=search.value.trim().toLocaleLowerCase();
    list.replaceChildren(...tools.filter(item=>(item.name+' '+item.description).toLocaleLowerCase().includes(term)).map(item=>
     el('details',{},el('summary',{},item.name),el('p',{},item.description),el('code',{},Object.keys(item.inputSchema.properties??{}).join(', ')))));
   }
   search.addEventListener('input',filter);
   filter();
   output.replaceChildren(el('p',{},version+' · '+t('Nástroje MCP')+' ('+tools.length+')'),checks,...(review?[requestPanel(review,tools)]:[]),search,list);
  }).catch(()=>output.replaceChildren(notice(t('Údaje nejsou dostupné.'),'warning')));
 });
}
