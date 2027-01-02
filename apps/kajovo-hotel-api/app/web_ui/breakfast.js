import {t,locale} from './i18n.js';
import {api,getRole,exportLink} from './api.js';
import {el,icon,field,select,button,table,panel,notice,modal,formData,showError} from './ui.js';
import {saveMutation} from './operations.js';
import {writeBreakfastDate} from './preferences.js';
const labels={pending:t('Čeká na výdej'),preparing:t('Připravuje se'),served:t('Vydáno'),cancelled:t('Zrušeno')};
const diets=[['diet_no_gluten',t('Bez lepku'),'diet-gluten'],['diet_no_milk',t('Bez laktózy'),'diet-lactose'],['diet_no_pork',t('Bez vepřového'),'diet-pork']];
const today=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Prague'}).format(new Date());
const manager=ctx=>ctx.state.identity.cml_modules?ctx.state.identity.permissions.includes('breakfast:write'):['admin','recepce'].includes(ctx.state.identity.active_role);
const ref=(ctx,admin,member)=>ctx.state.identity.admin?admin:member;
const formatter=new Intl.DateTimeFormat(locale,{timeZone:'Europe/Prague'});
const regions=new Intl.DisplayNames([locale],{type:'region'});
const clock=new Intl.DateTimeFormat('en-GB',{timeZone:'Europe/Prague',hour:'2-digit',minute:'2-digit',hourCycle:'h23'});
const roomSort=new Intl.Collator('cs',{numeric:true});
const readableDate=value=>formatter.format(new Date(value+'T12:00:00Z'));
const country=value=>{if(!value)return t('Neuvedeno');try{return regions.of(value.toUpperCase());}catch{return value;}};
async function move(ctx,mode,row){
 const state=ctx.state;
 if(state.view==='breakfast'){
  const table=document.querySelector('.breakfast-orders .table-scroll');
  state.breakfastReturn={day:state.breakfastDate,role:getRole(),x:window.scrollX,y:window.scrollY,
   top:table?.scrollTop??0,left:table?.scrollLeft??0};
 }
 state.breakfastId=row?.id??null;
 const position=state.breakfastReturn;
 const navigation=ctx.go(mode==='list'?'breakfast':'breakfast-'+mode);
 const generation=state.generation;
 await navigation;
 if(mode!=='list'||generation!==state.generation||state.view!=='breakfast'||!position)return;
 delete state.breakfastReturn;
 if(position.day!==state.breakfastDate||position.role!==getRole())return;
 const table=document.querySelector('.breakfast-orders .table-scroll');
 if(!table)return;
 table.scrollTo({top:position.top,left:position.left,behavior:'instant'});
 window.scrollTo({top:position.y,left:position.x,behavior:'instant'});
}
function breakfastLighting(ctx){
 if(!ctx.state.identity.breakfast_lighting||!ctx.state.identity.permissions.includes('breakfast:write'))return null;
 const path='api/v1/breakfast/lighting',generation=ctx.state.generation;
 const label=t('Světla v prvním patře'),status=el('span',{role:'status'});
 const action=button(icon('bulb'),()=>switchLighting(!state?.active),'breakfast-lighting-button');
 const retry=button(t('Znovu nastavit světla'),()=>switchLighting(state?.active));retry.hidden=true;
 action.title=label;action.setAttribute('aria-label',label);action.disabled=true;
 const control=el('div',{class:'breakfast-lighting'},action,retry,status);
 let state,timer,sequence=0;
 const current=request=>request===sequence&&generation===ctx.state.generation&&control.isConnected;
 const show=result=>{
  state=result;action.disabled=result.status==='pending';
  retry.hidden=!['partial','interrupted'].includes(result.status);retry.disabled=false;
  action.setAttribute('aria-pressed',String(result.active));
  status.textContent={
   pending:t('Ověřuji nastavení světel…'),
   partial:t('Některá světla se nepodařilo ověřit.'),
   interrupted:t('Nastavení světel bylo přerušeno.'),
  }[result.status]??'';
  if(result.status==='partial'&&Number.isInteger(result.unresolved)&&Number.isInteger(result.affected))status.textContent+=' ('+result.unresolved+' / '+result.affected+')';
  if(result.status==='pending')timer=setTimeout(read,1500);
  else if(result.active)timer=setTimeout(read,15000);
 };
 async function read(){
  clearTimeout(timer);const request=++sequence;
  try{const result=await api(path);if(current(request))show(result);}
  catch(error){
   if(!current(request))return;
   if(error.status===404){control.hidden=true;return;}
   action.disabled=!state;retry.disabled=!state;status.textContent=error.message;
   if(!state||state.active||state.status==='pending')timer=setTimeout(read,5000);
  }
 }
 async function switchLighting(active){
  if(!state||action.disabled)return;
  clearTimeout(timer);const request=++sequence;action.disabled=true;retry.disabled=true;
  status.textContent=t('Ověřuji nastavení světel…');
  try{
   const result=await api(path,{method:'POST',body:{active,revision:state.revision}});
   if(current(request))show(result);
  }catch(error){
   if(!current(request))return;
   status.textContent=error.message;
   if(error.uncertain)timer=setTimeout(read,1500);
   else{action.disabled=false;retry.disabled=false;if(state.active)timer=setTimeout(read,5000);}
  }
 }
 ctx.state.cleanup.push(()=>clearTimeout(timer));
 void read();
 return control;
}
function dateNavigation(ctx){
 const input=field(t('Datum'),'breakfast-date','date',ctx.state.breakfastDate,{required:true});
 const change=day=>{if(!/^\d{4}-\d{2}-\d{2}$/.test(day)||!Number.isFinite(Date.parse(day+'T12:00:00Z'))||new Date(day+'T12:00:00Z').toISOString().slice(0,10)!==day){showError(document.querySelector('#content'),Error(t('Vyberte platné datum.')));return false;}ctx.state.breakfastDate=day;void writeBreakfastDate(day);ctx.go('breakfast');};
 const offset=delta=>{const day=new Date(ctx.state.breakfastDate+'T12:00:00Z');day.setUTCDate(day.getUTCDate()+delta);change(day.toISOString().slice(0,10));};
 const previous=button(icon('arrow-left'),()=>offset(-1)),next=button(icon('arrow-right'),()=>offset(1));previous.setAttribute('aria-label',t('Předchozí den'));next.setAttribute('aria-label',t('Další den'));
 input.querySelector('input').addEventListener('change',event=>{if(change(event.target.value)===false)event.target.value=ctx.state.breakfastDate;});
 return el('div',{class:'breakfast-date-bar'},el('div',{},el('div',{class:'actions'},previous,el('strong',{},new Date(ctx.state.breakfastDate+'T12:00:00Z').toLocaleDateString(locale,{timeZone:'Europe/Prague',day:'numeric',month:'long',year:'numeric'})),next,button([icon('arrow-right'),t('Dnes')],()=>change(today()))),breakfastLighting(ctx)),input);
}
function mark(order,status,container,apply){
 let verified;
 container.dataset.nativeRole=getRole();
 const path='api/v1/breakfast/'+order.id;
 return saveMutation(container,{
  path,method:'PUT',body:{status,expected_updated_at:order.updated_at},
  verify:async(result,{read})=>{
   if(result.id!==order.id||result.status!==status)throw Error(t('Původní výsledek nepotvrzuje požadovaný stav.'));
   const actual=await read(path);
   if(actual.id!==order.id||actual.status!==status)throw Error(t('Stav snídaně se mezitím změnil. Načtěte jej znovu.'));
   verified=actual;
  },
  done:()=>apply(verified)
 });
}
function dietControls(ctx,order,apply,run){
 const box=el('div',{class:'breakfast-diets'});box.dataset.nativeRole=getRole();
 if(!order.reservations.length){box.append(el('span',{},diets.filter(([key])=>order[key]).map(([,label])=>label).join(' · ')||t('Bez evidované diety')),el('small',{},t('Bez ověřené vazby na pobyt.')));return box;}
 for(const stay of order.reservations){
  const controls=el('div',{class:'breakfast-stay-diets'});controls.dataset.nativeRole=getRole();
  for(const [kind,title,ico] of diets){
   const enabled=!stay[kind],reservation=stay.reservation_id;
   const action=button([icon(ico),title],()=>run(controls,()=>{
    let verified;
    return saveMutation(controls,{
     path:'api/v1/breakfast/'+order.id+'/reservations/'+encodeURIComponent(reservation)+'/diet',
     method:'PATCH',body:{kind,enabled,version:stay.version},
     verify:async(result,{read})=>{
      const returned=result.reservations.find(r=>r.reservation_id===reservation);
      if(result.id!==order.id||!returned||returned[kind]!==enabled||returned.version!==stay.version+1)throw Error(t('Odpověď nepotvrdila změnu diety konkrétního pobytu.'));
      const actual=await read('api/v1/breakfast/'+order.id),saved=actual.reservations.find(r=>r.reservation_id===reservation);
      if(actual.id!==order.id||!saved||saved[kind]!==enabled||saved.version<returned.version)throw Error(t('Dieta pobytu nebyla potvrzena následným načtením.'));
      verified=actual;
     },
     done:()=>apply(verified)
    });
   }));
   action.disabled=!manager(ctx);action.setAttribute('aria-pressed',String(stay[kind]));controls.append(action);
  }
  box.append(controls,el('small',{},(stay.guest_name??t('Pobyt'))+(stay.arrival&&stay.departure?' · '+readableDate(stay.arrival)+' – '+readableDate(stay.departure):'')));
 }
 return box;
}
export async function breakfastList(ctx){
 ctx.state.breakfastDate??=today();const day=ctx.state.breakfastDate,generation=ctx.state.generation;
 const main=ctx.heading(ref(ctx,'hotel.admin.6','hotel.portal.46'),t('Snídaně'),t('Zkontrolujte počty, diety jednotlivých pobytů a průběh výdeje snídaní.'));
 const identity=ctx.state.identity;
 const lighting=identity.breakfast_lighting_deferred?api('identity').catch(()=>null):null;
 let data=await api('api/v1/breakfast/daily-overview?service_date='+day);if(generation!==ctx.state.generation)return;
 let refreshing=false,revision=0,lastPaint=0,paintRevision=0;
 const pending=new Set(),recovering=new Set(),entries=new Map();
 const busy=()=>generation!==ctx.state.generation||document.hidden||document.querySelector('dialog[open]')||pending.size>recovering.size;
 const refresh=async event=>{
  if(refreshing||busy())return;
  if(['focus','pageshow','visibilitychange'].includes(event?.type)&&revision===paintRevision&&performance.now()-lastPaint<1200)return;
  refreshing=true;
  const before=revision,alert=main.querySelector('#status [role=alert]');
  try{
   const latest=await api('api/v1/breakfast/daily-overview?service_date='+day);
   if(before!==revision||busy())return;
   alert?.remove();
   main.querySelector('[data-breakfast-refresh-error]')?.remove();
   data=latest;
   renderOrders();
  }catch(error){
   if(generation===ctx.state.generation&&!main.querySelector('[data-breakfast-refresh-error]')){
    const warning=notice(t('Přehled se nepodařilo obnovit. Zobrazené údaje mohou být zastaralé.'),'warning');
    warning.dataset.breakfastRefreshError='';main.querySelector('#status')?.append(warning);
   }
  }finally{refreshing=false;}
 };
 const refreshTimer=setInterval(refresh,60000);addEventListener('focus',refresh);addEventListener('pageshow',refresh);document.addEventListener('visibilitychange',refresh);ctx.state.cleanup.push(()=>{clearInterval(refreshTimer);removeEventListener('focus',refresh);removeEventListener('pageshow',refresh);document.removeEventListener('visibilitychange',refresh);});
 const tools=el('div',{class:'actions'},manager(ctx)?exportLink('api/v1/breakfast/export/daily?service_date='+day,t('Export snídaní (PDF)')):null,manager(ctx)?button([icon('plus'),t('Nový snídaňový záznam')],()=>move(ctx,'new')):null,button([icon('refresh'),t('Obnovit')],refresh),manager(ctx)?button([icon('menu'),t('Další operace')],()=>breakfastManagement(ctx)):null);
 const navigation=dateNavigation(ctx);
 main.append(panel(t('Denní přehled snídaní'),[navigation,tools],'breakfast'));
 if(lighting)void lighting.then(result=>{
  if(!result||generation!==ctx.state.generation||identity!==ctx.state.identity||identity.active_role!==result.active_role)return;
  identity.breakfast_lighting_deferred=false;
  identity.breakfast_lighting=Boolean(result.breakfast_lighting);
  const control=breakfastLighting(ctx);
  if(control)navigation.firstElementChild.append(control);
 });
 const list=el('div'),tiles=el('div',{class:'breakfast-serving-tiles'});
 const orders=panel(t('Snídaně a diety pobytů'),table([t('Pokoj'),t('Ubytovaní'),t('Národnost'),t('Snídaní'),t('Diety'),t('Poznámka'),t('Akce')],[]),'breakfast');orders.classList.add('breakfast-orders');orders.querySelector('.panel-body').append(tiles);

 const tbody=orders.querySelector('tbody'),empty=tbody.firstElementChild;
 main.append(orders,list);
 renderOrders();

 function renderOrders(){
  const time=clock.format(new Date());
  const canServe=manager(ctx)||ctx.state.identity.active_role==='snídaně'&&day===today()&&time>='05:00'&&time<='11:00';
  const rows=data.orders.filter(order=>ctx.state.identity.cml_modules||ctx.state.identity.active_role!=='snídaně'||order.guest_count>0)
   .sort((a,b)=>roomSort.compare(a.room_number,b.room_number)||a.id-b.id);
  const ids=new Set(rows.map(order=>order.id));
  for(const [id,entry] of entries)if(!ids.has(id)&&!recovering.has(id)){entry.tr.remove();entry.tile.remove();entries.delete(id);}
  if(rows.length)empty.remove();else if(!empty.isConnected)tbody.append(empty);
  let tileIndex=0;
  rows.forEach((order,index)=>{
   const previous=entries.get(order.id);
   if(!recovering.has(order.id)&&(!previous||previous.canServe!==canServe||JSON.stringify(order)!==JSON.stringify(previous.order))){
    replaceOrder(order,canServe);
   }
   const {tr,tile}=entries.get(order.id);
   if(tbody.children[index]!==tr)tbody.insertBefore(tr,tbody.children[index]??null);
   if(order.guest_count>0){
    if(tiles.children[tileIndex]!==tile)tiles.insertBefore(tile,tiles.children[tileIndex]??null);
    tileIndex++;
   }else tile.remove();
  });
  updateTotals();
  // Initial rendering can outlast the focus debounce on large days.
  lastPaint=performance.now();
  paintRevision=revision;
 }

 function replaceOrder(order,canServe){
  const previous=entries.get(order.id);
  const {tile,cells}=buildOrder(order,canServe);
  const tr=el('tr',{'data-order-id':order.id},cells.map(value=>el('td',{},value)));
  tile.dataset.orderId=String(order.id);
  if(previous){
   const expanded=previous.tile.querySelector('details')?.open;
   if(expanded&&tile.querySelector('details'))tile.querySelector('details').open=true;
   const source=previous.tile.contains(document.activeElement)?previous.tile:previous.tr;
   const index=[...source.querySelectorAll('button,summary')].indexOf(document.activeElement);
   previous.tr.replaceWith(tr);
   previous.tile.replaceWith(tile);
   if(index>=0)(source===previous.tr?tr:tile).querySelectorAll('button,summary')[index]?.focus({preventScroll:true});
  }
  entries.set(order.id,{order,tile,tr,canServe});
 }

 function buildOrder(order,canServe){
  // The card and table are two representations of ONE operation. A lost
  // acknowledgement keeps its recovery control mounted across focus events.
  async function run(container,task){
   if(pending.has(order.id)||generation!==ctx.state.generation)return;
   pending.add(order.id);
   const {tr,tile}=entries.get(order.id);
   const siblings=[...tr.querySelectorAll('button'),...tile.querySelectorAll('button')]
    .filter(button=>!container.contains(button)&&!button.disabled);
   for(const node of [tr,tile])node.setAttribute('aria-busy','true');
   siblings.forEach(button=>button.disabled=true);
   try{await task();}
   finally{
    if(!container.nativeMutation){
     pending.delete(order.id);
     siblings.forEach(button=>button.disabled=false);
    }else if(pending.has(order.id)){
     // Keep the receipt on this record only. Other orders and day totals
     // may still be refreshed while the outcome of this one is unknown.
     recovering.add(order.id);
    }
    for(const node of [tr,tile])node.removeAttribute('aria-busy');
   }
  }
  function apply(actual){
   pending.delete(order.id);recovering.delete(order.id);
   if(generation!==ctx.state.generation)return;
   revision++;
   const index=data.orders.findIndex(row=>row.id===actual.id);
   if(index<0||actual.service_date&&actual.service_date!==day){void refresh();return;}
   data.summary.total_guests+=actual.guest_count-data.orders[index].guest_count;
   data.orders[index]=actual;
   replaceOrder(actual,canServe);
   updateTotals();
  }
  const makeActions=(compact=false)=>{const actions=el('div',{class:'actions'});actions.dataset.nativeRole=getRole();

  if(['pending','preparing'].includes(order.status)){const serve=button(compact||!manager(ctx)?t('Vydat'):[icon('check'),t('Vydat')],()=>run(actions,()=>mark(order,'served',actions,apply)),'primary');serve.disabled=!canServe;actions.append(serve);if(!canServe)serve.title=t('Výdej dnes 5:00–11:00.');}
  else if(order.status==='served'&&manager(ctx))actions.append(button([icon('undo'),t('Vrátit výdej')],()=>run(actions,()=>mark(order,'pending',actions,apply))));
  else {const unavailable=button(labels[order.status]??t('Neznámý stav'),()=>{},'secondary');unavailable.disabled=true;actions.append(unavailable);}
  return actions;};const actions=makeActions(true);
  const stays=order.reservations??[],companies=[...new Set(stays.map(r=>r.company_name?.trim()).filter(Boolean))];
  const counts=['breakfast_adults','breakfast_children_0_2','breakfast_children_3_17','breakfast_age_unknown'].map(key=>stays.reduce((sum,r)=>sum+(r[key]??0),0));
  const nights=stays.filter(r=>r.arrival&&r.departure).map(r=>{const start=Date.parse(r.arrival+'T00:00:00Z')/86400000,end=Date.parse(r.departure+'T00:00:00Z')/86400000,now=Date.parse(day+'T00:00:00Z')/86400000;return Math.max(0,Math.min(end-start,now-start))+'/'+(end-start)+t(' nocí');});
  const active=el('span',{class:'breakfast-tile-diets'},diets.filter(([key])=>order[key]).map(([key,title])=>el('span',{title,'aria-label':title},el('img',{src:'/assets/icons/hotel-'+({diet_no_gluten:'no-gluten',diet_no_milk:'no-milk',diet_no_pork:'no-pork'}[key])+'.svg',alt:'',class:'breakfast-diet-art'}))));
  const tile=el('article',{class:'breakfast-serving-tile'+(order.status==='served'?' served':''),'data-room-number':order.room_number},
   el('div',{class:'breakfast-tile-header'},button(el('strong',{},order.room_number),()=>move(ctx,'detail',order),'breakfast-tile-room'),companies.length?el('span',{class:'breakfast-tile-company'},t('Firma: ')+companies.join(', ')):el('span'),active),
   el('div',{class:'breakfast-tile-body'},el('strong',{class:'breakfast-tile-guest'},order.guest_names||order.guest_name||t('Pokoj ')+order.room_number),el('span',{},order.country_code?country(order.country_code):'—'),nights.length?el('span',{class:'breakfast-tile-nights'},nights.join(' · ')):null,
    el('span',{class:'breakfast-tile-count'},t('Snídaní: ')+order.guest_count+t(' · Dospělí: ')+counts[0]+t(' · 0–2 roky: ')+counts[1]+t(' · 3–17 let: ')+counts[2]+(counts[3]?t(' · Věk neuveden: ')+counts[3]:'')),order.note?el('span',{class:'breakfast-tile-note',title:order.note},order.note):null,el('div',{class:'breakfast-tile-action'},actions)));
  if(manager(ctx))tile.append(el('details',{},el('summary',{},t('Diety pobytu')),dietControls(ctx,order,apply,run)));
  // Separate controls retain the original table on larger screens.
  const desktopActions=makeActions();
  return {tile,cells:[button(el('strong',{},order.room_number),()=>move(ctx,'detail',order),'breakfast-room-link'),order.guest_names||order.guest_name||t('Pokoj ')+order.room_number,order.country_code?country(order.country_code):'—',order.guest_count,manager(ctx)?dietControls(ctx,order,apply,run):active.cloneNode(true),order.note?el('span',{class:'breakfast-note'},icon('warning'),order.note):'—',desktopActions]};
 }
 function updateTotals(){
  list.replaceChildren();
 const {served,remaining}=countsForDay();
 list.append(el('div',{class:'breakfast-metrics'},[[t('Snídaní celkem'),data.summary.total_guests,t('Porce v denním přehledu'),'coffee'],[t('Vydáno'),served,t('Potvrzené porce'),'check'],[t('Zbývá vydat'),remaining,t('Dosud nevydané porce'),'clock']].map(([title,value,description,ico])=>el('article',{class:'hotel-summary-card'},el('div',{},title,icon(ico)),el('strong',{},value),el('small',{},description)))),el('p',{},t('Poslední zdrojová synchronizace: ')+(data.summary.source_imported_at?new Date(data.summary.source_imported_at).toLocaleString(locale,{hourCycle:'h23',timeZone:'Europe/Prague'}):t('neuvedena'))+t('. Diety se mění podle konkrétního pobytu.')));
 }
 function countsForDay(){
  const served=data.orders.filter(row=>row.status==='served').reduce((sum,row)=>sum+row.guest_count,0),remaining=data.orders.filter(row=>['pending','preparing'].includes(row.status)).reduce((sum,row)=>sum+row.guest_count,0);
  return {served,remaining};
 }
}
export async function breakfastEditor(ctx){
 const mode=ctx.state.view==='breakfast-new'?'new':'edit',key=mode+':'+(ctx.state.breakfastId??'new');ctx.state.breakfastDrafts??=new Map();
 const id=mode==='new'?ref(ctx,'hotel.admin.7','hotel.portal.47'):ref(ctx,'hotel.admin.9','hotel.portal.49'),title=mode==='new'?t('Nový snídaňový záznam'):t('Upravit snídaňový záznam');
 const main=ctx.heading(id,title,t('Zadejte datum služby, pokoj, hosta a počet porcí. Diety se mění samostatně u ověřeného pobytu.'));
 if(!manager(ctx)){main.append(notice(t('Plánování snídaní je dostupné pouze recepci a správci.'),'warning'),button(t('Zpět na seznam'),()=>move(ctx,'list')));return;}
 let draft=ctx.state.breakfastDrafts.get(key);
 if(!draft){
  const generation=ctx.state.generation,row=mode==='edit'?await api('api/v1/breakfast/'+ctx.state.breakfastId):null;if(generation!==ctx.state.generation)return;
  const form=el('form',{class:'record-form'},el('div',{class:'form-grid'},field(t('Datum služby'),'service_date','date',row?.service_date??ctx.state.breakfastDate??today(),{required:true}),field(t('Pokoj'),'room_number','text',row?.room_number??'',{required:true,maxlength:32}),field(t('Host'),'guest_name','text',row?.guest_name??'',{required:true,maxlength:255}),field(t('Počet hostů'),'guest_count','number',row?.guest_count??1,{required:true,min:1,max:20,step:1}),select(t('Stav'),'status',Object.entries(labels),row?.status??'pending')),el('div',{class:'form-actions actions'},button([icon('close'),t('Zrušit')],()=>{ctx.state.breakfastDrafts.delete(key);move(ctx,'list');}),el('button',{type:'submit',class:'primary'},icon('save'),t('Uložit'))));
  form.dataset.nativeRole=getRole();draft={form,row};ctx.state.breakfastDrafts.set(key,draft);
  form.addEventListener('submit',event=>{
   event.preventDefault();const values=formData(form),count=Number(values.guest_count);if(!Number.isSafeInteger(count)||count<1||count>20){showError(form,Error(t('Počet hostů musí být celé číslo od 1 do 20.')));return;}
   const payload={service_date:values.service_date,room_number:values.room_number,guest_name:values.guest_name,guest_count:count,status:values.status,...(row?{expected_updated_at:row.updated_at}:{})};
   saveMutation(form,{path:'api/v1/breakfast'+(row?'/'+row.id:''),method:row?'PUT':'POST',body:payload,verify:async(result,{read})=>{if(!result?.id)throw Error(t('Chybí identita uložené snídaně.'));const actual=await read('api/v1/breakfast/'+result.id);for(const field of ['service_date','room_number','guest_name','guest_count','status'])if(actual[field]!==payload[field])throw Error(t('Následné načtení nepotvrdilo údaj: ')+field);},done:async result=>{ctx.state.breakfastDrafts.delete(key);if(ctx.state.view==='breakfast-'+mode)await move(ctx,'detail',result);}});
  });
 }
 main.append(panel(title,[button([icon('arrow-left'),t('Zpět na seznam')],()=>move(ctx,'list')),draft.form],'breakfast'));
}
export async function breakfastDetail(ctx){
 const generation=ctx.state.generation,main=ctx.heading(ref(ctx,'hotel.admin.8','hotel.portal.48'),t('Detail snídaně'),t('Projděte uložené údaje, stav a oprávněné akce konkrétní snídaně.'));
 const row=await api('api/v1/breakfast/'+ctx.state.breakfastId);if(generation!==ctx.state.generation)return;
 const details=el('div',{class:'breakfast-details'},[[t('Datum služby'),readableDate(row.service_date)],[t('Pokoj'),row.room_number],[t('Host'),row.guest_names||row.guest_name],[t('Počet hostů'),row.guest_count],[t('Stav'),labels[row.status]??t('Neznámý stav')],[t('Diety'),diets.filter(([key])=>row[key]).map(([,label])=>label).join(' · ')||t('Bez evidované diety')]].map(([title,value])=>el('div',{},el('small',{},title),el('strong',{},value))));
 main.append(panel(t('Detail snídaně'),[details,row.note?notice(row.note,'warning'):null,el('div',{class:'actions'},button([icon('arrow-left'),t('Zpět na seznam')],()=>move(ctx,'list')),manager(ctx)?button([icon('edit'),t('Upravit')],()=>move(ctx,'edit',row)):null,manager(ctx)?button([icon('trash'),t('Odstranit')],()=>breakfastDelete(ctx,row),'danger'):null)],'breakfast'));
}

function breakfastDelete(ctx,row){
 modal(t('Smazat snídaňový záznam'),close=>{
  const content=el('div',{},notice(readableDate(row.service_date)+' · '+t('Pokoj ')+row.room_number+' · '+row.guest_name+t('. Smazání nelze automaticky vrátit.'),'warning'));
  content.append(button([icon('trash'),t('Smazat tento snídaňový záznam')],()=>saveMutation(content,{path:'api/v1/breakfast/'+row.id,method:'DELETE',verify:async(_,{read})=>{try{await read('api/v1/breakfast/'+row.id);}catch(error){if(error.status===404)return;throw error;}throw Error(t('Záznam stále existuje.'));},done:async()=>{close();if(ctx.state.view==='breakfast-detail'&&ctx.state.breakfastId===row.id)await move(ctx,'list');}}),'danger'));return content;
 },{id:'hotel.breakfast.delete'});
}
function breakfastManagement(ctx){
 const day=ctx.state.breakfastDate,admin=ctx.state.identity.cml_modules?manager(ctx):ctx.state.identity.active_role==='admin',nativeRole=getRole();
 modal(t('Správa snídaní'),close=>{
  const content=el('div',{},notice(t('Pracovní den ')+readableDate(day)+t('. Hromadné změny se provedou pouze příslušným tlačítkem.')));
  const refresh=async()=>{close();if(ctx.state.view==='breakfast')await ctx.go('breakfast');};
  if(admin)content.append(button(t('Vrátit všechny vydané snídaně dne'),()=>saveMutation(content,{path:'api/v1/breakfast/reactivate-all?service_date='+day,verify:async(_,{read})=>{const orders=await read('api/v1/breakfast?service_date='+day);if(orders.some(order=>order.status==='served'))throw Error(t('Některá snídaně je znovu evidována jako vydaná. Načtěte aktuální údaje.'));},done:refresh})));
  content.append(button([icon('trash'),t('Smazat snídaně vybraného dne')],()=>{
   close();modal(t('Smazat snídaně vybraného dne'),end=>{const box=el('div',{},notice(t('Odstraní se snídaňové záznamy dne ')+readableDate(day)+t('. Smazání nelze automaticky vrátit.'),'warning'));box.dataset.nativeRole=nativeRole;box.append(button(t('Smazat všechny snídaně dne'),()=>saveMutation(box,{path:'api/v1/breakfast/day/delete?service_date='+day,method:'DELETE',verify:async(_,{read})=>{if((await read('api/v1/breakfast?service_date='+day)).length)throw Error(t('Původní API stále vrací snídaně vybraného dne.'));},done:async()=>{end();if(ctx.state.view==='breakfast')await ctx.go('breakfast');}}),'danger'));return box;},{id:'hotel.breakfast.day-delete'});
  },'danger'));
  if(admin){
   const form=el('form',{class:'record-form'},el('h3',{},t('Smazat období')),el('div',{class:'form-grid'},field(t('První den období'),'date_from','date',day,{required:true}),field(t('Poslední den období'),'date_to','date',day,{required:true})),notice(t('Smažou se snídaňové záznamy od prvního do posledního dne včetně. Smazání nelze automaticky vrátit.'),'warning'),el('button',{type:'submit',class:'danger'},icon('trash'),t('Smazat snídaně v období')));form.dataset.nativeRole=getRole();
   form.addEventListener('submit',event=>{event.preventDefault();const values=formData(form);if(values.date_from>values.date_to){showError(form,Error(t('První den nesmí být po posledním dni.')));return;}saveMutation(form,{path:'api/v1/breakfast/period/delete?'+new URLSearchParams(values),method:'DELETE',verify:async(_,{read})=>{const orders=await read('api/v1/breakfast');if(orders.some(order=>order.service_date>=values.date_from&&order.service_date<=values.date_to))throw Error(t('Původní API stále vrací snídaně z tohoto období.'));},done:refresh});});content.append(form);
  }
  return content;
 },{id:'hotel.breakfast.manage'});
}
