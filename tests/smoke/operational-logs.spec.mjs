import {openView} from './navigation.mjs';
import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('operational logs support safe browsing and bounded export', async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let calls=0, unavailable=false, fail=false, empty=false;
  await page.route('**/api/**',async route=>{
    const url=new URL(route.request().url());
    if(!url.pathname.startsWith('/api/logs/')) return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
    calls++;
    if(fail) return route.fulfill({status:503,json:{detail:'Log storage unavailable'}});
    const offset=Number(url.searchParams.get('offset'));
    const level=url.searchParams.get('level')||'INFO';
    return route.fulfill({json:{records:empty||unavailable?[]:[{timestamp:'2026-01-01T12:00:00+00:00',level,event:offset?'backup_result':'job_result',job:'POS sync'}],
      available:!unavailable,malformed:1,truncated:true,next_offset:offset?null:100}});
  });
  await page.goto('/');
  await openView(page,'Logs');
  await expect(page.getByText('job result',{exact:true})).toBeVisible();
  await page.getByLabel('Live refresh').uncheck();
  await page.getByLabel('Log source').selectOption('worker');
  await page.getByLabel('Log severity').selectOption('ERROR');
  await expect(page.getByRole('cell',{name:'ERROR',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Older logs'}).click();
  await expect(page.getByText('backup result',{exact:true})).toBeVisible();
  const download=page.waitForEvent('download');
  await page.getByRole('button',{name:'Export displayed logs'}).click();
  expect((await download).suggestedFilename()).toBe('brewforecast-worker.jsonl');
  unavailable=true;
  await page.getByRole('button',{name:'Refresh logs'}).click();
  await expect(page.getByText('Log storage unavailable.',{exact:true})).toBeVisible();
  unavailable=false; empty=true;
  await page.getByRole('button',{name:'Refresh logs'}).click();
  await expect(page.getByText('No matching log records.')).toBeVisible();
  fail=true;
  await page.getByRole('button',{name:'Refresh logs'}).click();
  await expect(page.getByText('Log storage unavailable',{exact:true})).toBeVisible();
  fail=false; empty=false;
  await page.getByLabel('Live refresh').check();
  const before=calls;
  await expect.poll(()=>calls,{timeout:8000}).toBeGreaterThan(before);
  await page.getByLabel('Live refresh').uncheck();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/operational-logs.json',JSON.stringify(coverage));
});
