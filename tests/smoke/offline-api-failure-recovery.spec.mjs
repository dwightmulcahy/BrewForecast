import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

async function collect(page,name){
  const result=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/'+name+'.json',JSON.stringify(result));
}

test('dashboard recovers from non-JSON HTTP errors and sync status failures',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let unavailable=true,syncUnavailable=true;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/forecasts')){
      if(unavailable)return route.fulfill({status:502,contentType:'text/plain',body:'Bad gateway'});
      return route.fulfill({json:{as_of:'2026-12-10',forecasts:[],unmapped_variants:[],invalid_receipt_count:0}});
    }
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    if(path.endsWith('/worker/status'))return route.fulfill({json:{state:'running',jobs:{'POS sync':{}}}});
    if(path.endsWith('/pos/manual-sync')){
      if(syncUnavailable)return route.fulfill({status:503,json:{detail:'Sync status unavailable'}});
      return route.fulfill({json:{state:'completed',requested_at:'2026-12-10T12:00:00Z',finished_at:'2026-12-10T12:01:00Z'}});
    }
    return route.fulfill({json:{}});
  });
  await page.goto('/');
  await expect(page.getByText('Request failed (502)',{exact:true})).toBeVisible();
  unavailable=false;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Brewery overview'})).toBeVisible();
  await expect(page.getByText('Sync status unavailable',{exact:true})).toBeVisible();
  syncUnavailable=false;
  await page.getByRole('button',{name:'Refresh sync status'}).click();
  await expect(page.getByText(/Manual sync: completed.*Finished.*Requested/)).toBeVisible();
  await expect(page.getByRole('button',{name:'Sync Now',exact:true})).toBeEnabled();
  await collect(page,'api-failure-recovery');
});

test('offline edition does not request inventory or forecast data',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let requests=0;
  await page.route('**/api/**',route=>{requests++;return route.abort();});
  await page.route('**/offline-coverage-fixture',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><html><head><script id="build-info" type="application/json">{"version":"dev","edition":"offline"}</script><script type="module" src="/app.mjs"></script></head><body><header class="topbar"></header><div id="navigation"></div><main id="main"></main></body></html>'}));
  await page.goto('/offline-coverage-fixture');
  await expect(page.getByText('The live BrewForecast server is required for inventory and forecasts.',{exact:true})).toBeVisible();
  await expect(page.getByRole('navigation',{name:'Brewery operations'})).toHaveCount(0);
  await page.getByLabel('Volume display units').selectOption('bbl');
  await expect(page.getByLabel('Volume display units')).toHaveValue('bbl');
  expect(requests).toBe(0);
  await collect(page,'offline-edition');
});
