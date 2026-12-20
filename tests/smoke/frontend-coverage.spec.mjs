import {openView} from './navigation.mjs';
import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('dashboard coverage across operational workflows', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const beer={id:1,name:'IPA',style:'IPA',active:true,keg_ml:19558,loss_bps:400,lead_days:21,safety_days:7,batch_yield_ml:700000};
  const equipment=[{id:1,name:'Brewhouse',kind:'brewhouse',active:true,capacity_ml:821448},{id:2,name:'FV',kind:'fermenter',active:true,capacity_ml:821448},{id:3,name:'Brite',kind:'brite',active:true,capacity_ml:821448}];
  const batch={id:1,batch_key:'test',beer_id:1,brew_date:'2026-12-05',transfer_date:'2026-12-20',ready_date:'2026-12-26',brewhouse_id:1,fermenter_id:2,brite_id:3,draft_ml:700000,can_ml:0,status:'planned'};
  let beers=[beer], batches=[batch], variants=[{variant_id:'v',item_name:'Pint',variant:{sku:'IPA'},mapping:null}];
  let fail=false, writes=[];
  let eventRecord={id:1,revision:1,event_key:'synthetic-count',beer_id:1,stock_type:'draft',
    kind:'count',volume_ml:19558,note:'test',occurred_at:'2026-12-01',deleted_at:null};
  await page.route('**/api/**',async route=>{
    const req=route.request(), path=new URL(req.url()).pathname.slice(5), method=req.method();
    let data={};
    if(method!=='GET'){
      const body=req.postDataJSON(); writes.push({path,method,body});
      if(fail){fail=false;return route.fulfill({status:409,json:{detail:'Test conflict'}});}
      if(path==='inventory/events/1/preview') return route.fulfill({json:{impact:[
        {name:'IPA',stock_type:'draft',before_ml:19558,after_ml:body.event?39116:0}]}});
      if(path==='inventory/events/1' && method==='PUT'){
        eventRecord={...eventRecord,revision:eventRecord.revision+1,
          volume_ml:Math.round(Number(body.event.quantity)*(body.event.unit==='sixtel'?19558:1)),
          note:body.event.note};
      }
      if(path==='inventory/events/1' && method==='DELETE'){
        eventRecord={...eventRecord,revision:eventRecord.revision+1,deleted_at:'2026-12-06'};
      }
      if(path==='inventory/events/1/restore'){
        eventRecord={...eventRecord,revision:eventRecord.revision+1,deleted_at:null};
      }
      if(path==='beers/1') beers=[{...beer,...body}];
      if(path==='pos/mappings/v') variants[0].mapping={...body};
      if(path==='pos/mappings/v/correct') variants[0].mapping={...body.replacement};
      if(path==='production/batches/1/status') batch.status=body.status;
      if(path==='production/batches/1/complete') batch.status='completed';
      return route.fulfill({json:body});
    }
    if(path==='beers') data=beers;
    if(path==='inventory') data={stocks:[{...beer,stock_type:'draft',volume_ml:19558,counted_at:'2026-12-01'}],unmapped_variants:['v']};
    if(path==='inventory/events') data=[eventRecord];
    if(path==='history/packaging') data=[{effective_month:'0001-01-01',pint_ml:473,keg_ml:19558,can_ml:473},{effective_month:'2026-08-01',pint_ml:473,keg_ml:19558,can_ml:355}];
    if(path==='pos/variants') data=variants;
    if(path==='production/equipment') data=equipment;
    if(path==='production/batches') data=batches;
    if(path==='forecasts') data={receipt_history:{completeness:'unverified',warning:'Historical completeness is unverified.'},as_of:'2026-12-04',stale_sales:true,unmapped_variants:['v'],invalid_receipt_count:1,forecasts:[{name:'IPA',stock_type:'draft',status:'brew_now',stock_ml:19558,forecast:{daily_ml:1000,backtest_mae_ml:20,method:'annual_weekday'},days_remaining:19,brew_date:'2026-12-04',stockout_date:'2026-12-23',reorder_ml:28000,provisional:true,with_scheduled_supply:{stockout_date:'2027-01-10',brew_date:'2026-12-20'},scheduled_receipts:[{ready_date:'2026-12-15',volume_ml:700000}]},{name:'IPA',stock_type:'can',status:'missing_count',stock_ml:null,provisional:false}]};
    if(path==='about') data={started_at:'2026-12-04T00:00:00Z'};
    await route.fulfill({json:data});
  });
  const tab=async (name, heading)=>{await openView(page,name);await expect(page.getByRole('heading',{name:heading,exact:true})).toBeVisible();};
  await page.route('**/changelog.json',route=>route.fulfill({json:{current:'1.2.0',repository:'dwightmulcahy/BrewForecast',releases:[{version:'1.2.0',date:'2026-12-04',sections:[{type:'breaking',title:'Changes',items:[{text:'Example <change> (#21)'}]}],internal:2},{version:'1.1.0',sections:[],internal:1}]}}));
  await page.addInitScript(()=>localStorage.setItem('brewforecast.seenVersion','1.2.0'));
  await page.goto('/');
  await openView(page,'Forecasts');
  await expect(page.getByText('Conditional stockout with scheduled supply: 2027-01-10')).toBeVisible();
  await expect(page.getByText('Annual and weekday pattern (calendar-day projection)')).toBeVisible();
  await expect(page.getByText('Historical completeness is unverified.')).toBeVisible();
  await tab('Beers','Beer configuration');
  await page.locator('details').filter({hasText:'IPA'}).locator('summary').click();
  const edit=page.locator('#main details form');
  await edit.getByLabel('Active',{exact:true}).uncheck();
  await edit.getByRole('button',{name:'Save beer'}).click();
  await expect(page.getByText('IPA (inactive)',{exact:true})).toBeVisible();
  expect(writes.at(-1).body.active).toBe(false);
  beers=[beer];
  await tab('Inventory','Inventory');
  const inv=page.locator('form').first();
  await inv.getByLabel('Event',{exact:true}).selectOption('waste');
  await inv.getByLabel('Quantity',{exact:true}).fill('0.1');
  await inv.getByLabel('Reason / reference').fill('test');
  fail=true;
  await inv.getByRole('button',{name:'Record event'}).click();
  await expect(page.getByText('Test conflict',{exact:true})).toBeVisible();
  const first=writes.at(-1).body;
  await inv.getByRole('button',{name:'Record event'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  expect(writes.at(-1).body.event_key).toBe(first.event_key);
  expect(first.quantity).toBe('0.1');
  expect(first.unit).toBe('sixtel');
  expect(first.kind).toBe('waste');
  let row=page.locator('table').last().getByRole('row').filter({hasText:'test'});
  await row.getByRole('button',{name:'Edit inventory event #1'}).click();
  const editEvent=page.locator('details.editor').filter({hasText:'Edit event #1'});
  await editEvent.getByLabel('Unit',{exact:true}).selectOption('sixtel');
  await editEvent.getByLabel('Quantity',{exact:true}).fill('2');
  await Promise.all([
    page.waitForEvent('dialog').then(dialog=>dialog.accept()),
    editEvent.getByRole('button',{name:'Save changes'}).click(),
  ]);
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  row=page.locator('table').last().getByRole('row').filter({hasText:'test'});
  await Promise.all([
    page.waitForEvent('dialog').then(dialog=>dialog.dismiss()),
    row.getByRole('button',{name:'Delete inventory event #1'}).click(),
  ]);
  await Promise.all([
    page.waitForEvent('dialog').then(dialog=>dialog.accept()),
    row.getByRole('button',{name:'Delete inventory event #1'}).click(),
  ]);
  row=page.locator('table').last().getByRole('row').filter({hasText:'test'});
  await Promise.all([
    page.waitForEvent('dialog').then(dialog=>dialog.accept()),
    row.getByRole('button',{name:'Restore inventory event #1'}).click(),
  ]);
  await tab('POS mappings','Loyverse product mappings');
  await page.getByLabel('Beer',{exact:true}).selectOption('1');
  await page.getByRole('button',{name:'Save mapping'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await page.getByText('Pint · IPA',{exact:true}).click();
  const correction=page.locator('form').filter({has:page.getByRole('heading',{name:'Correct historical mapping'})});
  await correction.getByLabel('Reason (at least 10 characters)').fill('Correct serving size');
  await correction.getByRole('button',{name:'Apply correction'}).click();
  await expect(page.getByText('Confirm historical recalculation first.')).toBeVisible();
  await correction.getByLabel('Recalculate historical sales and inventory').check();
  await correction.getByLabel('Serving volume (mL)').fill('500');
  await correction.getByRole('button',{name:'Apply correction'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  expect(writes.at(-1).body.replacement.serving_ml).toBe(500);
  await tab('Production','Production scheduling');
  const detail=()=>page.locator('details').filter({hasText:/Batch 1/}).first();
  for(const state of ['brewing','fermenting','conditioning']){
    await detail().locator('summary').click();
    await detail().getByRole('button',{name:'Mark '+state}).click();
    await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
    await expect(detail().locator('summary')).toContainText(state);
  }
  await detail().locator('summary').click();
  page.once('dialog',d=>d.dismiss());
  await detail().getByRole('button',{name:'Cancel batch'}).click();
  await expect(page.getByText('Cancellation aborted.')).toBeVisible();
  await detail().getByRole('button',{name:'Complete and add inventory'}).click();
  await expect(detail().locator('summary')).toContainText('completed');
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Production scheduling'})).toBeVisible();
  await page.getByRole('button',{name:/show build details/}).click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await page.context().grantPermissions(['clipboard-read','clipboard-write']);
  await page.getByRole('button',{name:'Copy details'}).click();
  await expect(page.getByText('Copied.',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Close',exact:true}).click();
  await page.getByRole('button',{name:/what's new/}).click();
  await expect(page.locator('#wn-dlg')).toBeVisible();
  await page.getByRole('button',{name:'Got it'}).click();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/browser.json',JSON.stringify(coverage));
});
