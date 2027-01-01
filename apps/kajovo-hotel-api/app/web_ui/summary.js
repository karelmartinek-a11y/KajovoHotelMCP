import {t,locale} from './i18n.js';
import {api} from './api.js';
import {catalogButton} from './mcp-catalog.js';
import {warehouses,warehousePermission} from './warehouse-selection.js';
import {el,icon,button,panel,notice} from './ui.js';
const agendas=[['rooms',t('Pokoje a úklid'),'housekeeping',t('Stavy pokojů, pobyty a požadavky')],['breakfast',t('Snídaně'),'breakfast',t('Počty, diety a výdej')],['lostfound',t('Ztráty a nálezy'),'lostfound',t('Evidence nálezů a ztrát')],['issues',t('Závady'),'issue',t('Opravy a průběh řešení')],...warehouses.map(warehouse=>[warehouse.view,t(warehouse.title),'inventory',t('Zásoby a skladové pohyby')])];
const permission={rooms:'housekeeping:read',breakfast:'breakfast:read',lostfound:'lost_found:read',issues:'issues:read',...Object.fromEntries(warehouses.map(warehouse=>[warehouse.view,warehousePermission(warehouse,'read')])),reports:'reports:read'};
function agendaCards(ctx,only){return el('div',{class:'hotel-agenda-cards'},agendas.filter(([id])=>(!only||only.includes(id))&&(ctx.state.identity.available_permissions??ctx.state.identity.permissions).includes(permission[id])).map(([id,title,ico,description])=>button([icon(ico),el('div',{},el('strong',{},title),el('p',{},description))],()=>ctx.go(id))));}
export async function overview(ctx){
 const generation=ctx.state.generation,main=ctx.heading(ctx.state.identity.admin?'hotel.admin.4':'hotel.portal.42',ctx.state.identity.admin?t('Hotel · přehled správce'):t('Hotel · provozní přehled'),t('Provozní souhrn a dostupné pracovní agendy.'));
 const specs=[
  [t('Snídaně dnes'),'breakfast','breakfast:read',data=>[data.breakfast_today,t('Zítra: ')+(data.breakfast_tomorrow??t('Neověřeno'))]],
  [t('Neopravené závady'),'issue','issues:read',data=>[data.open_issues,t('Aktuálně otevřené závady')]],
  [t('Nezpracované nálezy'),'search','lost_found:read',data=>[data.new_lost_found,t('Čekají na zpracování')]],
  ...warehouses.map(warehouse=>[t(warehouse.title),'inventory',warehousePermission(warehouse,'read'),data=>{
   const stock=data.warehouses?.[warehouse.id];
   if(!stock)return [];
   return [Object.entries(stock.totals_by_unit).map(([unit,total])=>total+' '+unit).join(' · ')||t('0 položek'),t('Položek v evidenci: ')+stock.items];
  }]),
 ];
 const permissions=ctx.state.identity.available_permissions??ctx.state.identity.permissions;
 const cards=el('div',{class:'hotel-summary-cards'});
 const available=specs.filter(([, ,permission])=>permissions.includes(permission));
 let loading=false;
 const refresh=async()=>{
  if(loading||generation!==ctx.state.generation||!available.length)return;
  loading=true;cards.setAttribute('aria-busy','true');
  try{
   const data=await api('api/overview');
   if(generation!==ctx.state.generation)return;
   cards.replaceChildren(...available.map(([title,ico,,project])=>{
    const [value,description]=project(data);
    return el('article',{class:'hotel-summary-card'},el('div',{},title,icon(ico)),el('strong',{},value??t('Neověřeno')),el('small',{},value==null?t('Údaje nejsou dostupné.'):description));
   }));
  }catch{
   if(generation===ctx.state.generation)cards.replaceChildren(notice(t('Údaje nejsou dostupné.'),'warning'));
  }finally{loading=false;cards.removeAttribute('aria-busy');}
 };
 main.append(cards,panel(t('Provozní agendy'),[agendaCards(ctx),available.length?button([icon('refresh'),t('Obnovit')],refresh):null,catalogButton()],'hotel'));
 await refresh();
}
