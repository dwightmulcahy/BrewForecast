import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('production batch editing and cancellation persist only confirmed changes',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const equipment=[
    {id:1,name:'Test brewhouse',kind:'brewhouse',active:true,capacity_ml:700000},
    {id:2,name:'Test fermenter',kind:'fermenter',active:true,capacity_ml:700000},
    {id:3,name:'Test brite',kind:'brite',active:true,capacity_ml:700000}
  ];
  let batch={id:1,batch_key:'existing-batch-key',beer_id:1,status:'planned',brew_date:'2026-12-06',transfer_date:'2026-12-10',ready_date:'2026-12-12',brewhouse_id:1,fermenter_id:2,brite_id:3,draft_ml:1000,can_ml:0};
  let beers=[{id:1,name:'Test IPA',active:true}];
  let cancels=0, edits=0, equipmentUpdates=0;
  await page.clock.setFixedTime(new Date('2026-12-07T18:00:00Z'));
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    const method=route.request().method();
    if(path.endsWith('/equipment'))return route.fulfill({json:equipment});
    if(path.endsWith('/batches'))return route.fulfill({json:[batch]});
    if(path.endsWith('/beers'))return route.fulfill({json:beers});
    if(path.endsWith('/batches/1')&&method==='PUT'){
      const payload=route.request().postDataJSON();
      expect(payload).toEqual({batch_key:'existing-batch-key',beer_id:1,brew_date:'2026-12-06',transfer_date:'2026-12-10',ready_date:'2026-12-14',brewhouse_id:1,fermenter_id:2,brite_id:3,draft_ml:1200,can_ml:0});
      batch={...batch,...payload};edits++;
      return route.fulfill({json:batch});
    }
    if(path.endsWith('/batches/1/status')&&method==='POST'){
      expect(route.request().postDataJSON()).toEqual({status:'cancelled'});
      batch={...batch,status:'cancelled'};cancels++;
      return route.fulfill({json:batch});
    }
    if(path.endsWith('/equipment/2')&&method==='PUT'){
      const payload=route.request().postDataJSON();
      expect(payload).toEqual({capacity_ml:750000,active:false});
      Object.assign(equipment[1],payload);equipmentUpdates++;
      return route.fulfill({json:equipment[1]});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[],as_of:'2026-12-07'}});
  });
  await page.goto('/');
  await openView(page,'Production');
  const card=page.locator('.batch-card');
  await expect(card).toHaveCount(1);
  const openBatch=()=>card.locator('summary').click();
  await openBatch();
  await card.getByLabel('Ready date').fill('2026-12-14');
  await card.getByLabel('Expected draft (mL)').fill('1200');
  await card.getByRole('button',{name:'Save batch'}).click();
  await expect(card).toContainText('Planned ready: 2026-12-14');
  expect(edits).toBe(1);
  await openBatch();
  page.once('dialog',dialog=>dialog.dismiss());
  await card.getByRole('button',{name:'Cancel batch',exact:true}).click();
  await expect(page.getByRole('status').filter({hasText:'Cancellation aborted.'})).toBeVisible();
  expect(cancels).toBe(0);
  page.once('dialog',dialog=>dialog.accept());
  await card.getByRole('button',{name:'Cancel batch',exact:true}).click();
  await expect(card.getByText('Cancelled batch',{exact:true})).toBeVisible();
  expect(cancels).toBe(1);
  await openBatch();
  await expect(card).toContainText('This batch is closed; no production actions available.');
  await expect(card.getByRole('button',{name:'Cancel batch',exact:true})).toHaveCount(0);
  const editor=page.locator('details.editor').filter({has:page.locator('summary').filter({hasText:/^Test fermenter · /})});
  await editor.locator('summary').click();
  await editor.getByLabel('Capacity (mL)').fill('750000');
  await editor.getByLabel('Active',{exact:true}).uncheck();
  await editor.getByRole('button',{name:'Save equipment'}).click();
  await expect(page.locator('.vessel-card').filter({has:page.getByRole('heading',{name:'Test fermenter',exact:true})})).toContainText('Inactive');
  expect(equipmentUpdates).toBe(1);
  beers=[];
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('Add an active beer first.',{exact:true})).toBeVisible();
  await expect(card).toContainText('Unknown beer');
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/production-batch-mutations.json',JSON.stringify(coverage));
});
