import assert from 'node:assert/strict';
import {createRequire} from 'node:module';
import {readFile} from 'node:fs/promises';
const {chromium, webkit, expect} = createRequire(new URL('../../../kajovo-hotel-web/package.json',import.meta.url))('@playwright/test');
const root = new URL('../../app/web_ui/',import.meta.url);
const prefix = '/sections/hotel/';
for(const engine of [chromium,webkit]){
 const browser=await engine.launch();
 try{
  for(const width of [390,820,1440]){
   const page=await browser.newPage({viewport:{width,height:800}});
   page.setDefaultTimeout(4000);
   page.on('pageerror',error=>console.error(error.message));
   const orders=Array.from({length:60},(_,id)=>({id,room_number:String(100+id),guest_count:2,status:'pending',updated_at:'v1',reservations:[]}));
   const writes=[];let loads=0;
   await page.route('https://hotel.example.test/**',async route=>{
    const req=route.request(),asset=new URL(req.url()).pathname.slice(prefix.length);
    if(asset==='api/v1/breakfast/daily-overview'){loads++;return route.fulfill({json:{orders,summary:{total_guests:120}}});}
    if(asset==='api/v1/breakfast/35'){
     if(req.method()==='PUT'){
      const body=req.postDataJSON();
      writes.push(body.expected_updated_at);
      orders[35].status=body.status;
      orders[35].updated_at='v'+(writes.length+1);
     }
     return route.fulfill({json:orders[35]});
    }
    if(asset==='test.html')return route.fulfill({contentType:'text/html; charset=utf-8',body:`<!doctype html><link rel="stylesheet" href="ui.css"><main id="content"></main><script type="module">
     import {breakfastList} from './breakfast.js';
     import {view,setRole} from './api.js';
     setRole('admin');
     await breakfastList({heading:view,go:()=>{throw Error('Unexpected navigation')},state:{generation:1,view:'breakfast',cleanup:[],identity:{admin:true,active_role:'admin',permissions:['breakfast:write']}}});
    </script>`});
    if(!asset.includes('/')&&/\.(js|css)$/.test(asset))return route.fulfill({contentType:asset.endsWith('.js')?'text/javascript':'text/css',body:await readFile(new URL(asset,root))});
    return route.fulfill({status:204});
   });
   // Model a slow first paint without relying on wall-clock sleeps or CPU load.
   if(width===820)await page.addInitScript(()=>{
    const real=performance.now.bind(performance);
    let elapsed=0;
    Object.defineProperty(performance,'now',{value:()=>{
     if(!elapsed&&document.querySelectorAll('tbody tr').length>=35)elapsed=1800;
     return real()+elapsed;
    }});
   });
   await page.goto('https://hotel.example.test'+prefix+'test.html');
   const row=page.locator(width<=640?'.breakfast-serving-tile':'tbody tr').nth(35);
   await row.evaluate(n=>n.scrollIntoView({block:'center'}));
   await page.evaluate(()=>{dispatchEvent(new Event('focus'));dispatchEvent(new Event('pageshow'));});
   await page.evaluate(()=>new Promise(done=>requestAnimationFrame(()=>requestAnimationFrame(done))));
   assert.equal(loads,1);
   const position=()=>row.evaluate(n=>[scrollY,n.closest('.table-scroll')?.scrollTop??0,n.getBoundingClientRect().top]);
   const start=await position();
   assert(start[0]+start[1]>500);
   for(const [label,count] of [['Vydat',2],['Vrátit výdej',0]]){
    await row.getByRole('button',{name:label}).click();
    await expect(page.locator('.breakfast-metrics strong')).toHaveText(['120',String(count),String(120-count)]);
    assert.deepEqual(await position(),start);
   }
   assert.deepEqual(writes,['v1','v2']);
   orders[0].status='served';
   await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
   await expect(page.locator('.breakfast-metrics strong').nth(1)).toHaveText('2');
   assert.deepEqual(await position(),start);
   console.log(engine.name(),width,start);
   await page.close();
  }
 }finally{await browser.close();}
}
