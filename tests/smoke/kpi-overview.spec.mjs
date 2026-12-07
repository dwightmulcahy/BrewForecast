import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('overview distinguishes recorded volumes from missing data', async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let empty=true;
  await page.route('**/api/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    const forecast={as_of:'2026-12-06',stale_sales:empty,unmapped_variants:[],invalid_receipt_count:0,
      forecasts:empty?[]:[{name:'Test beer',stock_type:'draft',status:'brew_now',stockout_date:'2026-12-09',brew_date:'2026-12-06',provisional:true}]};
    if(path.endsWith('/forecasts')) return route.fulfill({json:forecast});
    if(path.endsWith('/inventory')) return route.fulfill({json:{stocks:empty?[]:[{stock_type:'draft',volume_ml:12000},{stock_type:'draft',volume_ml:null},{stock_type:'can',volume_ml:0}]}});
    if(path.endsWith('/batches')) return route.fulfill({json:empty?[]:[{status:'planned'},{status:'completed'}]});
    if(path.endsWith('/unified')) return route.fulfill({json:{rows:empty?[]:[{month:'2026-11-01',total_ml:20000,source:'csv',status:'complete'},{month:'2026-12-01',total_ml:5000,source:'pos',status:'partial'}],last_successful_sync:empty?null:'2026-12-06T12:00:00Z'}});
    if(path.endsWith('/worker/status')) return route.fulfill({json:empty?{state:'unavailable',jobs:{}}:{state:'running',jobs:{'POS sync':{consecutive_failures:2}}}});
    return route.fulfill({json:{}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Dashboard',exact:true}).click();
  await expect(page.getByText('No observations',{exact:true})).toBeVisible();
  await expect(page.getByText('Not counted',{exact:true})).toHaveCount(2);
  await expect(page.getByText('No urgent modeled stock types; insufficient history does not imply adequate stock.')).toBeVisible();
  empty=false;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('5.00 L',{exact:true})).toBeVisible();
  await expect(page.getByText('2026-12 · pos · partial')).toBeVisible();
  await expect(page.getByText('20.00 L',{exact:true})).toBeVisible();
  await expect(page.getByText('12.00 L',{exact:true})).toBeVisible();
  await expect(page.getByText('1 of 2 stock records counted')).toBeVisible();
  await expect(page.getByText('0.00 L',{exact:true})).toBeVisible();
  await expect(page.getByText('Failures: 2')).toBeVisible();
  await page.getByText('1 uncounted stock pool',{exact:true}).click();
  await page.getByRole('button',{name:'Select Test beer Draft'}).click();
  await expect(page.getByRole('button',{name:'Select Test beer Draft'})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Test beer · Depletion forecast'})).toBeVisible();
  await page.getByText('Supply details',{exact:true}).click();
  await expect(page.getByRole('cell',{name:'Test beer'})).toBeVisible();
  await expect(page.getByRole('cell',{name:'Provisional'})).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/kpi-overview.json',JSON.stringify(coverage));
});
