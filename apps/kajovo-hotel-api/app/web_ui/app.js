import {t,locale,restoreLocale,languageSelector} from './i18n.js';
import {orderedRooms,roomTile,nightCount} from './room-tiles.js';
import {el,icon,select,button,panel,notice,modal,showError} from './ui.js';
import {api,view,setRole} from './api.js';
import {saveMutation} from './operations.js';
import {overview} from './summary.js';
import {breakfastList,breakfastEditor,breakfastDetail} from './breakfast.js';
import {readBreakfastDate} from './preferences.js';
import {warehouseCards,warehouseCardForm,warehouseCardDetail,warehouseMovements} from './warehouse.js';
import {warehouseForView,inventoryPath,warehouses,warehousePermission} from './warehouse-selection.js';
import {modules,recordList,recordEditor,recordDetail,recordSubmitted} from './records.js';
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Prague'}).format(new Date());
const state={date:today(),identity:null,view:new URLSearchParams(location.search).get('view')??'rooms',generation:0,roomFilter:'',floor:''};
const foundId=new URLSearchParams(location.search).get('id');
if(state.view==='lostfound-detail'&&/^[1-9][0-9]{0,9}$/.test(foundId??'')&&Number(foundId)<=2147483647)state.recordIds=new Map([['lostfound',Number(foundId)]]);
const statuses={clean:[t('Uklizeno pro nájezd'),'check'],dirty:[t('Neuklizeno'),'close'],stay_no_linen:[t('Pobyt bez ložního prádla'),'bed'],stay_with_linen:[t('Uklizeno s ložním prádlem'),'linen'],do_not_disturb:[t('Nerušit'),'do-not-disturb'],technical_issue:[t('Technický problém'),'issue'],windows_cleaned:[t('Umytá okna'),'window'],painted:[t('Vymalováno'),'paint']};
const label=(admin,member)=>state.identity.admin?admin:member;
function defaultView(){
 if(state.identity.admin)return 'overview';
 const permissions=state.identity.permissions;
 for(const [name,permission] of [['rooms','housekeeping:read'],['breakfast','breakfast:read'],['issues','issues:read']]){
  if(permissions.includes(permission))return name;
 }
 return warehouses.find(warehouse=>permissions.includes(warehousePermission(warehouse,'read')))?.view??'lostfound';
}
function heading(id,title,desc,section){
 const main=view(id,title,desc,section);main.append(el('div',{id:'status','aria-live':'polite'}),languageSelector(state.identity,{save:async selected=>{let failure;try{await api('api/auth/locale',{method:'PATCH',body:{locale:selected}});}catch(e){failure=e;}const current=await api('identity');if(current.preferred_locale!==selected)throw failure??Error(t('Výsledek zápisu není ověřený. Načtěte původní výsledek.'));},error}));
 if(!state.identity.cml_modules&&state.identity.roles.length>1){
  const roles=select(t('Pracovní role'),'role',state.identity.roles.map(r=>[r,t(r)]),state.identity.active_role);
  // A role request must cancel an older selection, but an unsuccessful
  // request must not invalidate the current view and its refresh handlers.
  let selection=0;
  roles.querySelector('select').addEventListener('change',async e=>{
   const control=e.currentTarget,role=control.value,generation=state.generation,attempt=++selection;
   try{
    const identity=await api('identity',{roleOverride:role,deferLighting:true});if(generation!==state.generation||attempt!==selection)return;
    state.identity=identity;setRole(identity.active_role);
    if(!new URLSearchParams(location.search).has('view'))state.view=defaultView();
    await render();
   }catch(e){if(generation===state.generation&&attempt===selection){control.value=state.identity.active_role;error(e);}}
  });
  main.append(el('div',{class:'native-bar'},roles));
 }
 return main;
}
const error=e=>showError(document.querySelector('#status')??document.querySelector('#content'),e);
function setDay(value){const day=new Date(value+'T12:00:00Z');if(!/^\d{4}-\d{2}-\d{2}$/.test(value)||value<'0001-01-01'||!Number.isFinite(+day)||day.toISOString().slice(0,10)!==value){error(Error(t('Vyberte platné datum. Původní den zůstává otevřený.')));return false;}state.date=value;render();return true;}
function dateBar(extra,refresh){
 const input=el('input',{type:'date',value:state.date,min:'0001-01-01',max:'9999-12-31',required:true,'aria-label':t('Datum')});input.addEventListener('change',()=>{if(!setDay(input.value))input.value=state.date;});
 const previous=button(icon('arrow-left'),()=>changeDay(-1)),next=button(icon('arrow-right'),()=>changeDay(1));previous.setAttribute('aria-label',t('Předchozí den'));next.setAttribute('aria-label',t('Následující den'));
 return el('div',{class:'room-controls'},el('div',{class:'room-day-nav'},previous,el('strong',{},new Date(state.date+'T12:00:00').toLocaleDateString(locale,{day:'numeric',month:'long',year:'numeric'})),next,button([icon('arrow-right'),t('Dnes')],()=>setDay(today()))),el('div',{class:'room-date-filters'},el('label',{class:'field'},el('span',{},t('Datum')),input),...extra,button([icon('refresh'),t('Obnovit')],refresh)));
}
function changeDay(delta){const d=new Date(state.date+'T12:00:00Z');d.setUTCDate(d.getUTCDate()+delta);setDay(d.toISOString().slice(0,10));}
const roomQuery=()=>'?date='+state.date+'&include_options=true&include_blocks=true';
async function rooms(){
 const generation=state.generation,main=heading(label('hotel.admin.5','hotel.portal.45'),label(t('Pokoje a úklid'),t('Pokojská · stav pokojů')),t('Projděte denní přehled pokojů a nastavte ověřený stav úklidu.'));
 const base='api/v1/housekeeping/rooms'+roomQuery();
 const phase=el('span',{class:'room-phase',role:'status','aria-live':'polite'});
 let data=await api(base+'&progressive=1');
 if(generation!==state.generation)return;
 const pending=t('Ověřuji pobyty a blokace');
 function markPhase(message){
  phase.textContent=message;
  phase.hidden=!message;
 }
 function statusesOnly(board){
  return {...board,rooms:board.rooms.map(r=>({...r,pending:true}))};
 }
 if(data.pending_stays){data=statusesOnly(data);markPhase(pending);}
 else markPhase('');
 const grid=el('div',{class:'rooms'}),search=el('input',{type:'search',value:state.roomFilter,placeholder:t('Číslo pokoje'),'aria-label':t('Hledat pokoj')}),floor=select(t('Patro'),'floor',[['',t('Všechna patra')],...[...new Set(data.rooms.map(r=>r.floor))].map(v=>[v,v])],state.floor);
 let revision=0;
 const tiles=new Map();
 function draw(){
  const visible=orderedRooms(data.rooms).filter(r=>(!state.floor||r.floor===state.floor)&&(!state.roomFilter||r.room_number.includes(state.roomFilter)));
  const ids=new Set(visible.map(r=>r.room_id));
  for(const [id,entry] of tiles)if(!ids.has(id)){entry.node.remove();tiles.delete(id);}
  visible.forEach((room,index)=>{
   const previous=tiles.get(room.room_id);
   if(previous?.room!==room&&(!previous||JSON.stringify(previous.room)!==JSON.stringify(room))){
    const node=roomTile(room,state.date,r=>roomDetail(r,applyRoom,data.pending_stays),statuses[room.housekeeping_status_key]?.[0]??t('Stav není známý'));
    const focused=previous?.node===document.activeElement;
    previous?.node.replaceWith(node);
    tiles.set(room.room_id,{room,node});
    if(focused)node.focus({preventScroll:true});
   }
   const {node}=tiles.get(room.room_id);
   if(grid.children[index]!==node)grid.insertBefore(node,grid.children[index]??null);
  });
 }
 function applyRoom(updated){
  if(generation!==state.generation)return;
  revision++;
  data.rooms=data.rooms.map(item=>item.room_id===updated.room_id?updated:item);
  draw();
  if(data.pending_stays){
   if(refreshing)retryDetails=true;
   else void refresh();
  }
 }
 search.addEventListener('input',()=>{state.roomFilter=search.value;draw();});floor.querySelector('select').addEventListener('change',e=>{state.floor=e.target.value;draw();});draw();
 const legend=el('div',{class:'room-legend'},...[['status-clean',t('Uklizeno pro nájezd')],['status-stay_no_linen',t('Pobytové úklidy')],['status-dirty',t('Neuklizeno')]].map(([status,text])=>el('span',{class:status},el('span',{class:'room-legend-dot','aria-hidden':'true'}),text)),el('span',{},icon('bed'),t('Obsazenost se liší od stavu úklidu')));
 let refreshing=false,forcing=false,queued=false,retryDetails=false,wakeup;
 const refresh=async(force=false,finish=false)=>{
  clearTimeout(wakeup);
  if(generation!==state.generation||(!finish&&(document.hidden||document.querySelector('#dialog[open]'))))return;
  if(refreshing){if(force===true&&!forcing)queued=true;return;}
  refreshing=true;
  forcing=force===true;
  const started=revision,url=base+(forcing?'&fresh=1':'');
  const current=()=>generation===state.generation&&started===revision;
  try{
   if(forcing)markPhase(t('Ověřuji stav úklidu'));
   if(!finish){
    const first=await api(url+'&progressive=1');
    if(!current())return;
    if(first.pending_stays){
     // Preserve the last complete reservation layout during a refresh.
     // Only headers with a matching room identity can receive a new status.
     const previous=new Map(data.rooms.map(room=>[room.room_id,room]));
     data={...first,rooms:first.rooms.map(row=>{
      const old=previous.get(row.room_id);
      return old&&old.room_number===row.room_number?{...old,...row}:{...row,pending:true};
     })};
     markPhase(pending);
     draw();
    }else data=first;
   }
   if(data.pending_stays){
    const resume=forcing&&/^[a-f0-9]{32}$/.test(data.continuation??'')?'&continuation='+data.continuation:'';
    const complete=await api(url+resume);
    if(!current())return;
    if(complete.pending_stays)throw Error(pending);
    data=complete;
   }
   markPhase('');
   draw();
   main.querySelector('#status [role=alert]')?.remove();
   main.querySelector('[data-room-refresh-error]')?.remove();
  }catch(e){
   if(current()){
    markPhase(data.pending_stays?t('Pobyty nejsou ověřené'):'');
    main.querySelector('[data-room-refresh-error]')?.remove();
    const warning=notice(t('Přehled se nepodařilo obnovit. Zobrazené údaje mohou být zastaralé.'),'warning');
    warning.dataset.roomRefreshError='';
    main.querySelector('#status').append(warning);
   }
  }finally{
   refreshing=false;forcing=false;
   if(queued||retryDetails){
    const manual=queued;
    queued=false;retryDetails=false;
    void refresh(manual);
   }
  }
 };
 const wake=()=>{clearTimeout(wakeup);if(!refreshing)wakeup=setTimeout(refresh,160);};
 const timer=setInterval(refresh,34000);addEventListener('focus',wake);addEventListener('pageshow',wake);document.addEventListener('visibilitychange',wake);
 state.cleanup.push(()=>{clearInterval(timer);clearTimeout(wakeup);removeEventListener('focus',wake);removeEventListener('pageshow',wake);document.removeEventListener('visibilitychange',wake);});
 main.append(panel(t('Stav pokojů'),[dateBar([floor,el('label',{class:'field'},el('span',{},t('Hledat pokoj')),search)],()=>refresh(true)),el('div',{class:'actions'},state.identity.permissions.includes('issues:write')?button([icon('plus'),t('Nová závada')],()=>context.go('issues-new')):null,state.identity.permissions.includes('lost_found:write')?button([icon('plus'),t('Nový nález nebo ztráta')],()=>context.go('lostfound-new')):null),legend,grid],'housekeeping'));
 main.querySelector('.panel-title').append(phase);
 if(data.pending_stays)void refresh(false,true);
}
function roomDetail(room,applyRoom,unverified){
 modal(t('Pokoj ')+room.room_number,close=>{
 const content=el('div'),actions=el('div',{class:'room-status-actions'});
 const selectedDate=state.date,query='?date='+selectedDate+'&include_options=true&include_blocks=true';
 for(const [status,[name,ico]]of Object.entries(statuses)){
  const action=button(name,()=>saveMutation(content,{path:'api/v1/housekeeping/rooms/'+encodeURIComponent(room.room_id)+query,method:'PATCH',body:{status,expected_status:room.housekeeping_status_key,note:null},verify:async (result,{read})=>{
   if(result?.room_id!==room.room_id||result.housekeeping_status_key!==status)throw Error(t('Původní odpověď nepotvrzuje požadovaný stav pokoje.'));
   // PATCH already includes independent verification. A recovered receipt may be older.
   if(!content.nativeMutation.reading)return;
   const overview=await read('api/v1/housekeeping/rooms'+query+'&fresh=1'),actual=overview.rooms.find(r=>r.room_id===room.room_id);
   if(actual?.housekeeping_status_key!==status)throw Error(t('Aktuální stav pokoje se liší. Načtěte jej znovu před další změnou.'));
   Object.assign(result,actual);
  },done:result=>{close();applyRoom(result);}}),'cleaning-'+status);
  action.prepend(icon(ico));action.disabled=!state.identity.permissions.includes('housekeeping:write')||!room.housekeeping_status_key;actions.append(action);
 }
 content.append(actions,el('p',{},t('Aktuální stav úklidu: ')+(statuses[room.housekeeping_status_key]?.[0]??t('Neurčen'))),el('p',{},unverified?t('Pobyty nejsou ověřené'):room.occupied?(room.current_persons??room.persons??'?')+t(' osob · uvnitř teď'):t('Prázdný teď')));
 if(unverified){
  content.append(notice(t('Obsazenost není známá')));
  return content;
 }
 for(const block of room.blocks??[])content.append(el('p',{},t('Blokace pokoje / zastavení prodeje: ')+block.arrival+' → '+block.departure+' · '+(block.coverage==='full'?t('Celý den'):block.coverage==='left'?t('Odjezd'):t('Příjezd'))));
 content.append(el('h3',{},t('Pobyty vybraného dne')));
 if(![...room.departures,...room.arrivals,...room.stays].length)content.append(el('p',{},t('Bez pobytu ve vybraný den')));
 for(const [name,stays]of [[t('Odjezdy'),room.departures],[t('Příjezdy'),room.arrivals],[t('Pokračující pobyty'),room.stays]])for(const stay of stays){const guests=stay.guests.map(g=>g.name).filter(Boolean);const body=el('div',{},el('p',{},stay.reservation_code??stay.reservation_id),el('p',{},stay.arrival+' → '+stay.departure),el('p',{},t('Stav: ')+(stay.reservation_status_name??stay.reservation_state??t('neznámý'))),el('p',{},t('Hosté: ')+(guests.join(', ')||'—')),el('p',{},t('Firma: ')+(stay.company_name??'—')),el('p',{},t('Osob: ')+stay.persons+t(' · Dospělí: ')+(stay.adults??'?')+t(' · Děti: ')+(stay.children??'?')+' · Mimina: '+(stay.infants??'?')),el('p',{},t('Příjezd: ')+(stay.arrival_time??'?')+' · Odjezd: '+(stay.departure_time??'?')),el('p',{},t('Noc pobytu: ')+nightCount(stay,selectedDate)),el('p',{},t('Stát: ')+(stay.country_name??stay.country_code??'?')),stay.housekeeping_note?notice(stay.housekeeping_note,'warning'):null);
  body.append(el('p',{},t('Skutečný CHECK-IN: ')+(stay.checked_in??'?')),el('p',{},t('Skutečný CHECK-OUT: ')+(stay.checked_out??'?')));
  for(const charge of stay.charges??[])body.append(el('p',{},charge.label+' · '+charge.quantity+(charge.date?' · '+charge.date:'')));
  for(const kind of ['dog','cot']){
   const quantity=kind==='dog'?stay.dog_count:stay.cot_required===null?null:Number(stay.cot_required),amenity=stay.amenities.find(a=>a.kind===kind),prepared=amenity?.active===true&&amenity.state==='green';if(!quantity)continue;
   let verifiedRoom;
   const version=amenity?.version??0,action=button((kind==='dog'?t('Pes (')+quantity+')':t('Dětská postýlka'))+(prepared?t(' · připraveno'):t(' · potvrdit připravení')),()=>saveMutation(content,{
    path:'api/v1/housekeeping/reservations/'+encodeURIComponent(stay.reservation_id)+'/requirements/'+kind+'/confirm?room_id='+encodeURIComponent(room.room_id)+'&date='+selectedDate,
    body:{quantity,version},verify:async(result,{read})=>{
     if(result?.kind!==kind||result.active!==true||result.state!=='green'||result.version!==version+1)throw Error(t('Původní odpověď nepotvrzuje připravení požadavku.'));
     const overview=await read('api/v1/housekeeping/rooms'+query+'&fresh=1'),actualRoom=overview.rooms.find(row=>row.room_id===room.room_id),actualStay=actualRoom&&[...actualRoom.departures,...actualRoom.arrivals,...actualRoom.stays].find(row=>row.reservation_id===stay.reservation_id),actual=actualStay?.amenities.find(row=>row.kind===kind),actualQuantity=kind==='dog'?actualStay?.dog_count:actualStay?.cot_required===true?1:0;
     if(actualQuantity!==quantity||actual?.active!==true||actual.state!=='green'||actual.version<result.version)throw Error(t('Následné načtení nepotvrdilo připravený požadavek tohoto pokoje, pobytu a dne. Obnovte přehled.'));
     verifiedRoom=actualRoom;
    },done:()=>{close();applyRoom(verifiedRoom);}
   }));action.disabled=prepared||!state.identity.permissions.includes('housekeeping:write');body.append(action);
  }
 content.append(panel(name,body,'bed'));}
 return content;
 },{id:'hotel.housekeeping.room',className:'room-detail-sheet'});
}
const viewPermission={'inventory-cards':'inventory:read','inventory-card-new':'inventory:write','inventory-card-detail':'inventory:read','inventory-movements':'inventory:read','breakfast-new':'breakfast:read','breakfast-edit':'breakfast:read','breakfast-detail':'breakfast:read',reception:'breakfast:read',rooms:'housekeeping:read',breakfast:'breakfast:read',issues:'issues:read',inventory:'inventory:read',reports:'reports:read',lostfound:'lost_found:read',settings:'settings:read'};
async function selectViewRole(name,generation,warehouse){
 const base=name.replace(/-(new|edit|detail|submitted)$/,''),basePermission=viewPermission[name]??(viewPermission[base]&&(/-(new|submitted)$/.test(name)?viewPermission[base].replace(':read',':write'):viewPermission[base]));
 const permission=warehouse&&basePermission?warehousePermission(warehouse,basePermission.split(':')[1]):basePermission;
 if(!permission||state.identity.permissions.includes(permission))return;
 const role=state.identity.roles.find(role=>state.identity.role_permissions?.[role]?.includes(permission));
 if(!role)throw Error(t('Do tohoto pohledu nemáte oprávnění.'));
 const identity=await api('identity',{roleOverride:role,deferLighting:true});if(generation!==state.generation)return;
 state.identity=identity;setRole(identity.active_role);
}
const context={state,heading,isView:name=>state.view===name,go:async name=>{state.view=name;await render();}};
const stockViews=new Map();
function warehouseContext(warehouse){
 const target=name=>name.replace(/^inventory(?=-|$)/,warehouse.view);
 const reference=id=>warehouse.id==='drogerie'?id+'.drogerie':id;
 if(!stockViews.has(warehouse.id))stockViews.set(warehouse.id,{});
 return {...context,warehouse,stock:stockViews.get(warehouse.id),inventoryPath:(suffix,query)=>inventoryPath(warehouse,suffix,query),reference,
  go:name=>context.go(target(name)),isView:name=>context.isView(target(name)),
  heading:(id,title,desc)=>heading(reference(id),title,desc,t(warehouse.title))};
}
async function render(){
 for(const dispose of state.cleanup??[])dispose();state.cleanup=[];
 const generation=++state.generation,warehouse=warehouseForView(state.view);
 const name=warehouse?'inventory'+state.view.slice(warehouse.view.length):state.view;
 const ctx=warehouse?warehouseContext(warehouse):context;
 const content=document.querySelector('#content');content.setAttribute('aria-busy','true');
 try{
  await selectViewRole(name,generation,warehouse);if(generation!==state.generation)return;
  if(name==='overview')await overview(ctx);
  else if(name==='rooms')await rooms();
  else if(name==='breakfast'){
   if(!state.breakfastDate){
    const value=await readBreakfastDate();
    if(generation!==state.generation)return;
    state.breakfastDate=value??today();
   }
   await breakfastList(ctx);
  }
  else if(['breakfast-new','breakfast-edit'].includes(name))await breakfastEditor(ctx);
  else if(name==='breakfast-detail')await breakfastDetail(ctx);
  else if(name==='inventory-cards')await warehouseCards(ctx);
  else if(name==='inventory-card-new')await warehouseCardForm(ctx);
  else if(name==='inventory-card-detail')await warehouseCardDetail(ctx);
  else if(name==='inventory-movements')await warehouseMovements(ctx);
  else if(modules[name])await recordList(ctx,name);
  else if(/-(new|edit|detail|submitted)$/.test(name)){
   const [,key,mode]=name.match(/^(.+)-(new|edit|detail|submitted)$/);
   if(!modules[key])throw Error(t('Pohled neexistuje.'));
   if(mode==='submitted')await recordSubmitted(ctx,key);
   else if(mode==='detail')await recordDetail(ctx,key);
   else await recordEditor(ctx,key,mode);
  }else throw Error(t('Požadovaný pohled neexistuje.'));
  if(generation===state.generation)content.append(el('footer',{},el('span',{},content.dataset.view),el('span',{},'KájovoHotel')));
 }catch(e){if(generation===state.generation)error(e);}
 finally{if(generation===state.generation)content.setAttribute('aria-busy','false');}
}

// The manifest and identity have no dependency on one another. Only the
// breakfast screen depends on the date stored by the surrounding CML window.
let availableViews;
const startup=Promise.all([api('ui-manifest.json'),api('identity',{deferLighting:true})]);
addEventListener('message',event=>{
 const data=event.data;if(event.source!==parent||event.origin!==location.origin||data?.type!=='CML_SECTION_NAVIGATE'||data.prefix!=='/sections/hotel/')return;
 const declared=availableViews?.views.find(view=>view.id===data.id&&view.path===data.path);if(!declared)return;
 const name=new URL(declared.path,location.origin).searchParams.get('view');if(!name)return;
 state.view=name;state.pendingNavigation=true;if(state.initialized)render();
});

try{
 [availableViews,state.identity]=await startup;
 parent.postMessage({type:'CML_SECTION_READY',prefix:'/sections/hotel/'},location.origin);
 setRole(state.identity.active_role);if(!restoreLocale(state.identity)){if(!state.pendingNavigation&&!new URLSearchParams(location.search).has('view'))state.view=defaultView();state.initialized=true;await render();}}catch(e){document.querySelector('#content').replaceChildren(notice(e.message,'error'));}
