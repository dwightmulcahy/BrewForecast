import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('POS review distinguishes reconciled, blocked and independently verified months',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const base={source:'pos',taproom_ml:10000,distribution_keg_ml:0,distribution_can_ml:0,total_ml:10000};
  let comparisonRequests=0;
  let failReview=false;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[
      {...base,month:'2025-01-01',status:'unverified'},
      {...base,month:'2025-02-01',status:'reconciled'}
    ],last_successful_sync:null,invalid_receipts:0}});
    if(path.endsWith('/compare')){
      comparisonRequests++;
      return route.fulfill({status:503,json:{detail:'External comparison unavailable'}});
    }
    if(path.includes('/verification/')){
      if(failReview)return route.fulfill({status:503,json:{detail:'Review temporarily unavailable'}});
      const row={...base,unmapped_lines:0,invalid_lines:0,fingerprint:'a'.repeat(64)};
      if(path.endsWith('2025-01-01'))return route.fulfill({json:{...row,status:'unverified',can_verify:false,reconciliation_blockers:['initial_month_coverage_unknown'],verification_blockers:['sync_before_month_end','custom diagnostic'],unmapped_lines:1,unmapped_products:[]}});
      if(path.endsWith('2025-03-01'))return route.fulfill({json:{...row,status:'complete',confirmed_zero:false,verification_note:'Independent report matched'}});
      return route.fulfill({json:{...row,status:'reconciled',can_verify:true}});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/#historical-verification');
  const section=page.locator('#pos-verification');
  const month=section.getByLabel('POS month to review');
  await expect(month).toHaveValue('2025-02');
  await section.getByRole('button',{name:'2025-01',exact:true}).click();
  await expect(month).toHaveValue('2025-01');
  await expect(section).toContainText('Automatic reconciliation is unavailable because initial POS history starts after the first day');
  await expect(section).toContainText('POS sync has not reached month end');
  await expect(section).toContainText('custom diagnostic');
  await expect(section).toContainText('No product details returned');
  await section.getByRole('button',{name:'2025-02',exact:true}).click();
  await expect(section).toContainText('Automatically reconciled.');
  await section.getByLabel('External report evidence (at least 10 characters)').fill('Independent report');
  const compare=section.getByRole('button',{name:'Compare external report'});
  const result=section.getByRole('status',{name:'External report comparison'});
  await compare.click();
  await expect(result).toContainText('Enter all three independent report totals');
  expect(comparisonRequests).toBe(0);
  for(const label of ['External net draft pints','External net distribution kegs','External net cans'])await section.getByLabel(label,{exact:true}).fill('0');
  await compare.click();
  await expect(result).toContainText('External comparison unavailable');
  await expect(compare).toBeEnabled();
  expect(comparisonRequests).toBe(1);
  await month.fill('2025-03');
  await section.getByRole('button',{name:'Review POS month'}).click();
  await expect(section).toContainText('Verified complete month.');
  await expect(section).toContainText('Independent report matched');
  failReview=true;
  await section.getByRole('button',{name:'Review POS month'}).click();
  await expect(section).toContainText('Review temporarily unavailable');
  await expect(section.getByRole('button',{name:'Review POS month'})).toBeEnabled();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/pos-reconciliation-review.json',JSON.stringify(coverage));
});
