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

test('leaving operational logs during a refresh discards the stale response',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let calls=0,release,started;
  const pending=new Promise(resolve=>{release=resolve;});
  const requested=new Promise(resolve=>{started=resolve;});
  await page.route('**/api/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.startsWith('/api/logs/')){
      calls++;
      if(calls===2){started();await pending;}
      return route.fulfill({json:{records:[{timestamp:'2026-01-01T12:00:00Z',level:'INFO',event:calls===1?'initial_record':'stale_record'}],available:true,next_offset:null}});
    }
    if(path.endsWith('/beers'))return route.fulfill({json:[]});
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'Logs');
  await expect(page.getByText('initial record',{exact:true})).toBeVisible();
  await expect(page.getByText('Showing 1 records from offset 0',{exact:true})).toBeVisible();
  await page.getByLabel('Live refresh').uncheck();
  await page.getByRole('button',{name:'Refresh logs'}).click();
  await requested;
  await openView(page,'Beers');
  await expect(page.getByRole('heading',{name:'Beer configuration'})).toBeVisible();
  const response=page.waitForResponse(response=>response.url().includes('/api/logs/'));
  release();
  await (await response).finished();
  await expect(page.getByRole('heading',{name:'Beer configuration'})).toBeVisible();
  await expect(page.getByText('stale record',{exact:true})).toHaveCount(0);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/logs-stale-response.json',JSON.stringify(coverage));
});
