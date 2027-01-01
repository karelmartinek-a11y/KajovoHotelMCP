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
  const id=crypto.randomUUID();
  const response=await fetch(target,{
   method:'POST',signal:AbortSignal.any([signal,AbortSignal.timeout(32000)]),cache:'no-store',
   headers:{Accept:'application/json, text/event-stream','Content-Type':'application/json'},
   body:JSON.stringify({jsonrpc:'2.0',...notify?{}:{id},method,params})
  });
  if(!response.ok)throw Error('MCP');
  if(notify)return;
  const reply=await response.json();
  if(reply.jsonrpc!=='2.0'||reply.id!==id||reply.error||!reply.result)throw Error('MCP');
  return reply.result;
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
 const read=async name=>{
  if(!['housekeeping_board_list','breakfast_service_list','housekeeping_status_list'].includes(name)||!names.has(name))throw Error('MCP');
  const day=new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Prague'}).format(new Date());
  const start=performance.now();
  const live=name==='housekeeping_status_list';
  const result=await rpc('tools/call',{name,arguments:live?{}:{day,limit:1}});
  if(result.isError||!Array.isArray(result.structuredContent?.[live?'rooms':'items']))throw Error('MCP');
  return Math.round(performance.now()-start);
 };
 return {tools,read};
}

export function catalogButton(){
 return button(t('Nástroje MCP'),()=>{
  const controller=new AbortController();
  const output=el('div',{'aria-live':'polite'},t('Načítání'));
  modal(t('Nástroje MCP'),()=>output,{onClose:()=>controller.abort()});
  void connectHotel(controller.signal).then(({tools,read})=>{
   const version=tools[0]?._meta?.['hcasc.cz/applicationVersion']??'';
   const checks=el('div',{class:'actions'});
   for(const [name,title] of [['housekeeping_board_list',t('Pokoje a úklid')],['breakfast_service_list',t('Snídaně')],['housekeeping_status_list',t('Stav pokojů')]]){
    if(!tools.some(tool=>tool.name===name))continue;
    const run=button(title,async()=>{
     run.disabled=true;
     run.textContent=title+' …';
     try{run.textContent=title+' · '+await read(name)+' ms';}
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
   output.replaceChildren(el('p',{},version+' · '+t('Nástroje MCP')+' ('+tools.length+')'),checks,search,list);
  }).catch(()=>output.replaceChildren(notice(t('Údaje nejsou dostupné.'),'warning')));
 });
}
