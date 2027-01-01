import assert from 'node:assert/strict';
import {readFile} from 'node:fs/promises';
import {createRequire} from 'node:module';
const {chromium,webkit,expect}=createRequire(new URL('../../../kajovo-hotel-web/package.json',import.meta.url))('@playwright/test');
const root=new URL('../../app/web_ui/',import.meta.url);
const prefix='/sections/hotel/',origin='https://hotel.example.test';
const engines=[chromium,webkit];
for(const engine of engines){
 const browser=await engine.launch();
 try{
  for(const width of [390,820,1440]){
   const page=await browser.newPage({viewport:{width,height:780},locale:'cs-CZ'});
   page.setDefaultTimeout(4500);
   const errors=[],calls=[],events=[];
   let dropReply=false,receiptId,releaseDetails,initial=true;
   const manual=[],ticket='1'.repeat(32);
   const detailsReady=new Promise(resolve=>{releaseDetails=resolve;});
   page.on('pageerror',e=>errors.push(e.message));
   const profile={admin:true,roles:['admin'],active_role:'admin',permissions:['breakfast:read','breakfast:write','housekeeping:read','housekeeping:write']};
   const rooms=Array.from({length:96},(_,i)=>({room_id:'r'+i,room_number:String(400+i),floor:'4',occupied:true,
    housekeeping_status_key:'dirty',departures:[],arrivals:[],blocks:[],stays:[{reservation_id:'s'+i,guests:[],persons:1,amenities:[],
     dog_count:1,arrival:'2026-12-30',departure:'2027-01-03',reservation_state:'checked_in'}]}));
   const orders=rooms.map((r,i)=>({id:i+1,room_number:r.room_number,guest_count:1,status:'pending',updated_at:'v1',
    reservations:[{reservation_id:'s'+i,version:1,diet_no_gluten:false,diet_no_milk:false,diet_no_pork:false}]}));
   const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
   const position=node=>node.evaluate(n=>{
    const scroller=n.closest('.table-scroll');
    return [window.scrollY,scroller?.scrollTop??0,scroller?.scrollLeft??0,n.getBoundingClientRect().top];
   });
   const capture=async (label,node,action,settle)=>{
    const before=await position(node),begin=calls.length,t=performance.now();
    await action();await settle();
    const ms=Math.round(performance.now()-t);
    await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
    const after=await position(node),delta=after.map((x,i)=>x-before[i]);
    events.push({label,ms,before,after,delta,requests:calls.slice(begin)});
    {
     assert(before[0]+before[1]>300,label+' must exercise a scrolled page');
     assert(delta.every(x=>Math.abs(x)<=1),JSON.stringify(events.at(-1)));
    }
   };
   await page.route('**/*',async route=>{
    const request=route.request(),url=new URL(request.url());
    assert.equal(url.origin,origin);
    if(url.pathname.startsWith('/assets/'))return route.fulfill({status:204});
    const path=url.pathname.slice(prefix.length),method=request.method();
    if(path==='identity')return route.fulfill({json:profile});
    if(path.startsWith('api/')){
     calls.push(method+' '+path);
     await delay(30);
     if(path==='api/v1/housekeeping/rooms'){
      if(url.searchParams.get('fresh')==='1'){
       manual.push(url.searchParams.get('continuation'));
       if(url.searchParams.has('progressive')){
        const live=rooms.map(({room_id,room_number,floor,housekeeping_status_key})=>({room_id,room_number,floor,housekeeping_status_key}));
        return route.fulfill({json:{pending_stays:true,rooms:live,continuation:ticket}});
       }
      }
      if(initial){
       initial=false;
       assert.equal(url.searchParams.get('progressive'),'1');
       const live=rooms.map(({room_id,room_number,floor,housekeeping_status_key})=>({room_id,room_number,floor,housekeeping_status_key}));
       return route.fulfill({json:{pending_stays:true,rooms:live}});
      }
      await detailsReady;
      return route.fulfill({json:{rooms}});
     }
     if(path==='api/v1/housekeeping/rooms/r63'){
      assert.equal(method,'PATCH');const body=request.postDataJSON();
      assert.equal(body.expected_status,rooms[63].housekeeping_status_key);
      rooms[63].housekeeping_status_key=body.status;
      return route.fulfill({json:rooms[63]});
     }
     if(path==='api/v1/housekeeping/reservations/s63/requirements/dog/confirm'){
      const amenity={kind:'dog',state:'green',active:true,version:1};
      rooms[63].stays[0].amenities=[amenity];return route.fulfill({json:amenity});
     }
     if(path==='api/v1/breakfast/daily-overview')return route.fulfill({json:{orders,summary:{total_guests:orders.length}}});
     if(path==='api/v1/breakfast/64/reservations/s63/diet'){
      const body=request.postDataJSON(),stay=orders[63].reservations[0];
      assert.equal(body.version,stay.version);
      stay.version++;stay[body.kind]=body.enabled;orders[63][body.kind]=body.enabled;
      orders[63].updated_at='v'+stay.version;return route.fulfill({json:orders[63]});
     }
     if(path==='api/request-status'){
      assert.equal(url.searchParams.get('request_id'),receiptId);
      return route.fulfill({json:{state:'completed',status:200,body:orders[63]}});
     }
     if(path==='api/v1/breakfast/64'){
      orders[63].service_date=new Date().toLocaleDateString('sv-SE',{timeZone:'Europe/Prague'});
      orders[63].guest_name='Synthetic';
      if(method==='PUT'){
       const body=request.postDataJSON();
       assert.equal(body.expected_updated_at,orders[63].updated_at);
       orders[63].status=body.status;orders[63].updated_at='v'+(parseInt(orders[63].updated_at.slice(1))+1);
       if(dropReply){
        receiptId=request.headers()['idempotency-key'];assert.ok(receiptId);
        return route.fulfill({status:200,contentType:'application/json',body:'{"id":'});
       }
      }
      return route.fulfill({json:orders[63]});
     }
     throw Error(path);
    }
    const asset=path||'index.html';
    const type={js:'text/javascript',html:'text/html',css:'text/css',json:'application/json',svg:'image/svg+xml',ttf:'font/ttf'}[asset.split('.').pop()];
    return route.fulfill({body:await readFile(new URL(asset,root)),contentType:type});
   });
   await page.goto(origin+prefix+'?view=rooms');
   const room=page.locator('[data-room-id="r63"]');
   await room.evaluate(n=>n.scrollIntoView({block:'center'}));
   await room.locator('.room-pending-label').waitFor();
   assert.match(await room.getAttribute('aria-label'),/Obsazenost není známá/);
   await room.click();
   assert.match(await page.locator('#dialog').innerText(),/Pobyty nejsou ověřené/);
   assert.doesNotMatch(await page.locator('#dialog').innerText(),/Prázdný teď|Bez pobytu/);
   await page.getByRole('button',{name:'Zavřít',exact:true}).click();
   await room.evaluate(n=>n.scrollIntoView({block:'center'}));
   const livePosition=await position(room);
   releaseDetails();
   await room.locator('[data-reservation-id="s63"]').waitFor();
   const completedPosition=await position(room);
   assert.deepEqual(completedPosition,livePosition);
   console.log(JSON.stringify({phase:'room-stays',browser:engine.name(),width,livePosition,completedPosition}));
   await page.getByRole('button',{name:'Obnovit',exact:true}).evaluate(button=>button.click());
   await expect.poll(()=>manual.length).toBe(2);
   await expect(page.locator('.room-phase')).toBeHidden();
   assert.deepEqual(manual,[null,ticket]);
   assert.deepEqual(await position(room),completedPosition);
   for(const status of ['clean','technical_issue','stay_no_linen','stay_with_linen','windows_cleaned','painted','do_not_disturb','dirty']){
    await room.click();
    await capture(status,room,()=>page.locator('#dialog .cleaning-'+status).click(),
     ()=>page.waitForFunction(status=>!document.querySelector('#dialog').open&&document.querySelector('[data-room-id="r63"] .cleaning-'+status),status));
   }
   await room.click();
   await capture('dog',room,()=>page.locator('#dialog').getByRole('button',{name:/Pes/}).click(),
     ()=>room.locator('[data-request-state=green]').waitFor());
   await page.goto(origin+prefix+'?view=breakfast');
   const row=page.locator(width<=640?'.breakfast-serving-tile':'tbody tr').nth(63);
   if(width<=640)await row.locator('summary').click();
   for(const label of ['Bez lepku','Bez laktózy','Bez vepřového']){
    if(width<=640&&!(await row.locator('details').evaluate(n=>n.open)))await row.locator('summary').click();
    const button=row.getByRole('button',{name:label});
    await button.evaluate(n=>n.scrollIntoView({block:'center',inline:'center'}));
    await capture(label,row,()=>button.click(),()=>expect(row.locator('.breakfast-stay-diets button').nth(['Bez lepku','Bez laktózy','Bez vepřového'].indexOf(label))).toHaveAttribute('aria-pressed','true'));
    {
     assert.equal(events.at(-1).requests.length,2);
     if(width<=640)assert(await row.locator('details').evaluate(n=>n.open));
    }
   }
   for(const [label,action,next] of [['serve','Vydat','Vrátit výdej'],['undo','Vrátit výdej','Vydat']]){
    const button=row.getByRole('button',{name:action,exact:true});
    await button.evaluate(n=>n.scrollIntoView({block:'center',inline:'center'}));
    await capture(label,row,()=>button.click(),()=>row.getByRole('button',{name:next,exact:true}).waitFor());
    assert.deepEqual(events.at(-1).requests,['PUT api/v1/breakfast/64','GET api/v1/breakfast/64']);
   }
   const link=row.locator(width<=640?'.breakfast-tile-room':'.breakfast-room-link');
   await link.evaluate(n=>n.scrollIntoView({block:'center',inline:'center',behavior:'instant'}));
   // Measure at the actual click. WebKit and Chromium may finish centering
   // the link between Playwright's actionability check and dispatch.
   await row.evaluate(n=>n.addEventListener('click',()=>{
    const scroller=n.closest('.table-scroll');
    window.positionAtOpen=[scrollY,scroller?.scrollTop??0,scroller?.scrollLeft??0,n.getBoundingClientRect().top];
   },{once:true,capture:true}));
   await link.click();
   await page.getByRole('button',{name:'Upravit',exact:true}).click();
   await page.locator('select[name=status]').selectOption('preparing');
   await page.getByRole('button',{name:'Uložit',exact:true}).click();
   await page.getByRole('button',{name:'Upravit',exact:true}).waitFor();
   await page.getByRole('button',{name:'Zpět na seznam',exact:true}).click();
   await row.waitFor();await page.evaluate(()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r))));
   const originPosition=await page.evaluate(()=>window.positionAtOpen);
   assert(originPosition[0]+originPosition[1]>300);
   const finalPosition=await position(row);
   assert(finalPosition.every((v,i)=>Math.abs(v-originPosition[i])<=1),JSON.stringify({originPosition,finalPosition}));
   assert.equal(orders[63].status,'preparing');
   dropReply=true;
   const start=calls.length;
   await row.getByRole('button',{name:'Vydat',exact:true}).click();
   const recover=row.getByRole('button',{name:'Načíst původní výsledek'});
   await recover.waitFor();
   orders[64].status='served';
   await page.getByRole('button',{name:'Obnovit',exact:true}).click();
   await page.locator(width<=640?'.breakfast-serving-tile':'tbody tr').nth(64).getByRole('button',{name:'Vrátit výdej'}).waitFor();
   await recover.click();
   await row.getByRole('button',{name:'Vrátit výdej'}).waitFor();
   assert.equal(calls.slice(start).filter(s=>s.startsWith('PUT')).length,1);
   assert(calls.slice(start).includes('GET api/request-status'));
   assert.deepEqual(errors,[]);
   console.log(JSON.stringify({browser:engine.name(),width,events,originPosition,finalPosition}));
   await page.close();
  }
 }finally{await browser.close();}
}
