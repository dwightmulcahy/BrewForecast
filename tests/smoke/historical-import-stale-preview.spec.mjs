import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('historical import discards stale previews and prevents unapproved imports',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let releasePreview,signalPreview,imports=0;
  const previewStarted=new Promise(resolve=>{signalPreview=resolve;});
  const pending=new Promise(resolve=>{releasePreview=resolve;});
  let previews=0;
  await page.route('**/api/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/history/monthly/preview')){
      previews++;
      if(previews===1){signalPreview();await pending;}
      return route.fulfill({json:{rows:[{month:'2025-01-01',taproom_ml:1000,distribution_keg_ml:0,distribution_can_ml:0,can_ml:473,total_ml:1000,status:'new'}],importable:true,import_payload:{rows:[]}}});
    }
    if(path.endsWith('/history/monthly/import')){imports++;return route.fulfill({json:{inserted:0,unchanged:0}});}
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-12-10',forecasts:[],unmapped_variants:[],invalid_receipt_count:0}});
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    return route.fulfill({json:{state:'unavailable',jobs:{}}});
  });
  await page.goto('/');
  await openView(page,'Historical import');
  const source=page.getByLabel('Historical CSV or TSV');
  const file=page.getByLabel('Historical sales file');
  const preview=page.getByRole('button',{name:'Preview import',exact:true});
  const confirm=page.getByRole('button',{name:'Confirm import',exact:true});
  await source.fill('month,pints\n2025-01,1');
  await file.dispatchEvent('change');
  await expect(source).toHaveValue('month,pints\n2025-01,1');
  await preview.click();
  await previewStarted;
  await source.fill('month,pints\n2025-02,2');
  releasePreview();
  await expect(preview).toBeEnabled();
  await expect(confirm).toBeDisabled();
  await expect(page.getByText('Review the preview before confirming.')).toHaveCount(0);
  await expect(page.getByRole('table')).toHaveCount(0);
  await preview.click();
  await expect(confirm).toBeEnabled();
  await expect(page.getByText('Review the preview before confirming.')).toBeVisible();
  await source.fill('month,pints\n2025-03,3');
  await expect(confirm).toBeDisabled();
  // A queued synthetic click must still be rejected by the handler after invalidation.
  await confirm.dispatchEvent('click');
  expect(imports).toBe(0);
  await expect(page.getByRole('table')).toHaveCount(0);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/historical-import-stale-preview.json',JSON.stringify(coverage));
});
