import {openView} from './navigation.mjs';
import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('historical import requires a current successful preview', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let writes=0, mode='ok';
  const row={month:'2026-07-01',taproom_ml:4730,distribution_keg_ml:19558,distribution_can_ml:473,can_ml:473,total_ml:24761,status:'new'};
  const payload={rows:[{month:'2026-07-01',taproom_pints:10,distribution_kegs:1,distribution_cans:1,pint_ml:473,keg_ml:19558,can_ml:473}]};
  await page.route('**/api/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/preview')){
      expect(route.request().postDataJSON().old_can_ml).toBe(473);
      if(mode==='error') return route.fulfill({status:422,json:{detail:'Invalid CSV'}});
      return route.fulfill({json:{rows:[{...row,status:mode==='conflict'?'conflict':'new'}],importable:mode!=='conflict',import_payload:payload}});
    }
    if(path.endsWith('/import')){
      writes++;
      expect(route.request().postDataJSON()).toEqual(payload);
      if(mode==='write-error') return route.fulfill({status:409,json:{detail:'Import conflict'}});
      return route.fulfill({json:{inserted:1,unchanged:0}});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'Historical import');
  const source=page.getByLabel('Historical CSV or TSV');
  const file=page.getByLabel('Historical sales file');
  const preview=page.getByRole('button',{name:'Preview import'});
  const commit=page.getByRole('button',{name:'Confirm import'});
  await expect(commit).toBeDisabled();
  await file.setInputFiles({name:'large.csv',mimeType:'text/csv',buffer:Buffer.alloc(1000001)});
  await expect(page.getByText('File is too large.')).toBeVisible();
  await file.setInputFiles({name:'sales.csv',mimeType:'text/csv',buffer:Buffer.from('synthetic CSV')});
  await expect(source).toHaveValue('synthetic CSV');
  await preview.click();
  await expect(commit).toBeEnabled();
  await expect(page.getByText('24.76 L')).toBeVisible();
  expect(writes).toBe(0);
  await source.fill('changed');
  await expect(commit).toBeDisabled();
  mode='error';
  await preview.click();
  await expect(page.getByText('Invalid CSV')).toBeVisible();
  mode='conflict';
  await preview.click();
  await expect(page.getByText('Conflicting months must be resolved before importing.')).toBeVisible();
  await expect(commit).toBeDisabled();
  mode='ok';
  await preview.click();
  await expect(commit).toBeEnabled();
  mode='write-error';
  await commit.click();
  await expect(page.getByText('Import conflict')).toBeVisible();
  await expect(commit).toBeEnabled();
  mode='ok';
  await commit.click();
  await expect(page.getByText('Imported 1 months; 0 unchanged.')).toBeVisible();
  await expect(commit).toBeDisabled();
  expect(writes).toBe(2);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/history-import.json',JSON.stringify(coverage));
});
