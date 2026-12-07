import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('operator can queue and refresh manual sync status',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let state='idle',requests=0;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/pos/manual-sync')){
      if(route.request().method()==='POST'){
        expect(route.request().headers()['x-brewforecast-request']).toBe('1');
        requests++;
        if(requests>1)return route.fulfill({status:429,json:{state:'succeeded',outcome:'throttled'}});
        state='queued';
      }
      return route.fulfill({json:{state}});
    }
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-01-01',forecasts:[],unmapped_variants:[],invalid_receipt_count:0}});
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/production/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/history/monthly/unified'))return route.fulfill({json:{rows:[]}});
    if(path.endsWith('/worker/status'))return route.fulfill({json:{state:'running',jobs:{'POS sync':{}}}});
    return route.fulfill({json:{}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Dashboard',exact:true}).click();
  await expect(page.getByText('Manual sync: idle',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Sync Now',exact:true}).click();
  await expect(page.getByText('Manual sync: queued',{exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Sync Now',exact:true})).toBeDisabled();
  state='running';
  await page.getByRole('button',{name:'Refresh sync status'}).click();
  await expect(page.getByText('Manual sync: running',{exact:true})).toBeVisible();
  state='succeeded';
  await page.getByRole('button',{name:'Refresh sync status'}).click();
  await expect(page.getByText('Manual sync: succeeded',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Sync Now',exact:true}).click();
  await expect(page.getByText('Manual sync cooldown is active. Try again after five minutes.')).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/manual-sync.json',JSON.stringify(coverage));
});
