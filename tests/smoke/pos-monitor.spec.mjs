import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('POS monitor distinguishes job progress, freshness and unverified history',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let unavailable=false,stale=false;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/worker/status')) {
      if(unavailable) return route.fulfill({status:503,json:{detail:'Unavailable'}});
      return route.fulfill({json:{state:'running',heartbeat_at:new Date(Date.now()-(stale?600000:1000)).toISOString(),active_job:stale?null:'POS sync',jobs:{'POS sync':{last_success_at:'2026-12-06T12:00:00Z',consecutive_failures:2,last_error_type:'TimeoutError',last_duration_ms:500}}}});
    }
    if(path.endsWith('/pos/history')) {
      if(unavailable) return route.fulfill({status:503,json:{detail:'Unavailable'}});
      return route.fulfill({json:{watermark:'2026-12-06T12:00:00Z',sync_current:!stale,completeness:'unverified',warning:'Receipt-free days do not prove completeness.',receipt_counts:{sale:12,refund:1,cancelled:0,invalid:0},receipt_free_gaps:stale?[]:[{start:'2026-11-01',end:'2026-11-09',days:9}]}});
    }
    return route.fulfill({json:{as_of:'2026-12-06',forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'POS monitor');
  await expect(page.getByRole('heading',{name:'POS monitoring'})).toBeVisible();
  await expect(page.getByText('Recent heartbeat',{exact:true})).toBeVisible();
  await expect(page.getByText('Running; page-level progress unavailable')).toBeVisible();
  await expect(page.getByRole('cell',{name:'TimeoutError',exact:true})).toBeVisible();
  await expect(page.getByRole('cell',{name:'unverified',exact:true})).toBeVisible();
  await expect(page.getByRole('cell',{name:'2026-11-01',exact:true})).toBeVisible();
  stale=true;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('Heartbeat older than 3 minutes')).toBeVisible();
  await expect(page.getByText('Stale or missing',{exact:true})).toBeVisible();
  await expect(page.getByText('No long gaps reported; this does not verify completeness.')).toBeVisible();
  unavailable=true;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('POS worker job unavailable or not configured.')).toBeVisible();
  await expect(page.getByText('Receipt diagnostics unavailable.')).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/pos-monitor.json',JSON.stringify(coverage));
});
