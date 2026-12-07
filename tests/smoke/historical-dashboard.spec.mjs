import {openView} from './navigation.mjs';
import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test.use({timezoneId:'America/Costa_Rica'});

test('historical dashboard displays actual imported volumes and comparable months', async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let empty=true;
  let includePos=false;
  let verified=false;
  let blocked=false;
  const rows=[
    {month:'2024-01-01',taproom_ml:10000,distribution_keg_ml:10000,distribution_can_ml:0,total_ml:20000},
    {month:'2025-01-01',taproom_ml:20000,distribution_keg_ml:10000,distribution_can_ml:0,total_ml:30000},
    {month:'2025-02-01',taproom_ml:0,distribution_keg_ml:0,distribution_can_ml:0,total_ml:0},
    {month:'2026-02-01',taproom_ml:10000,distribution_keg_ml:0,distribution_can_ml:0,total_ml:10000}
  ];
  const available={factors:Array(12).fill(1),years:[2023,2024],status:'available'};
  const missing={factors:null,years:[],status:'insufficient_history'};
  await page.route('**/api/**',async route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/pos/variants')) return route.fulfill({json:[{variant_id:'snack',item_name:'Test snack',variant:{},mapping:null}]});
    if(path.endsWith('/beers')) return route.fulfill({json:[]});
    if(path.endsWith('/pos/mappings/snack')){
      expect(route.request().postDataJSON()).toEqual({channel:'ignored'});
      blocked=false;
      return route.fulfill({json:{channel:'ignored'}});
    }
    if(path.includes('/verification/')) {
      if(path.endsWith('/compare')) {
        const report=route.request().postDataJSON();
        expect(report).toMatchObject({month:'2025-03-01',timezone:'America/Costa_Rica',
          scope:'all_stores_all_mapped_beer_channels',basis:'net_sales_excluding_cancelled',
          reference:'External report matches'});
        const channels=['taproom_pints','distribution_kegs','distribution_cans'].map(channel=>({
          channel,observed:'0',reported:report[channel],difference:String(-Number(report[channel])),
          matches:Number(report[channel])===0}));
        return route.fulfill({json:{channels,can_verify:channels.every(c=>c.matches)}});
      }
      if(route.request().method()==='PUT') {
        expect(route.request().postDataJSON()).toEqual({fingerprint:'a'.repeat(64),note:'External report matches',confirmed_complete:true,external_report:{month:'2025-03-01',timezone:'America/Costa_Rica',scope:'all_stores_all_mapped_beer_channels',basis:'net_sales_excluding_cancelled',reference:'External report matches',taproom_pints:'0',distribution_kegs:'0',distribution_cans:'0'}});
        verified=true;
      }
      if(route.request().method()==='DELETE') {
        expect(route.request().headers()['x-brewforecast-request']).toBe('1');
        verified=false;
        return route.fulfill({json:{revoked:true}});
      }
      return route.fulfill({json:{status:verified?'complete':'unverified',can_verify:!blocked,
        fingerprint:'a'.repeat(64),total_ml:0,taproom_ml:0,distribution_keg_ml:0,distribution_can_ml:0,
        unmapped_lines:blocked?1:0,unmapped_products:blocked?[{variant_id:'snack',item_name:'Test snack',line_count:1,first_day:'2025-03-01',last_day:'2025-03-01'}]:[],invalid_lines:0,confirmed_zero:verified,verification_note:'External report matches'}});
    }
    if(path.endsWith('/backtest')) return route.fulfill({json:{profiles:{
      taproom:{preferred_model:'historical_seasonal',models:{recent_daily_rate:{observations:12,mae_ml:1000,wape_pct:10,bias_ml:500},historical_seasonal:{observations:12,mae_ml:500,wape_pct:null,bias_ml:-100}}},
      distribution_keg:{models:null},distribution_can:{models:null}
    }}});
    if(path.endsWith('/seasonality')) return route.fulfill({json:{profiles:{taproom:available,distribution_keg:missing,distribution_can:missing}}});
    if(path.endsWith('/unified')) return route.fulfill({json:{
      rows:empty?[]:[...rows.map(r=>({...r,source:'csv',status:'complete'})),...(includePos?[{
        month:'2026-03-01',source:'pos',status:'partial',first_receipt_day:'2026-03-01',
        last_receipt_day:'2026-03-05',taproom_ml:6000,distribution_keg_ml:-1000,distribution_can_ml:355,
        total_ml:5355,unmapped_lines:1,invalid_lines:0
      }]:[])],last_successful_sync:includePos?'2026-03-05T12:00:00Z':null,invalid_receipts:includePos?1:0
    }});
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'Historical sales');
  await expect(page.getByText('Import historical sales to see trends.')).toBeVisible();
  empty=false;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  const tab=name=>page.getByRole('tab',{name,exact:true}).click();
  await expect(page.getByRole('tab',{name:'Overview'})).toHaveAttribute('aria-selected','true');
  await expect(page.locator('.analytics-kpi')).toHaveCount(4);
  await expect(page.getByRole('heading',{name:'Comparable year-to-date sales'})).toHaveCount(0);
  await tab('Seasonality');
  const heatmap=page.locator('.seasonal-heatmap');
  await expect(heatmap.getByRole('heading',{name:'Seasonal sales heatmap'})).toBeVisible();
  const year2025=heatmap.locator('tbody tr').filter({hasText:/^2025/});
  await expect(year2025.getByRole('cell').nth(1)).toHaveText('30.00 L');
  await expect(year2025.getByRole('cell').nth(2)).toHaveText('0.00 L');
  await expect(year2025.getByRole('cell').nth(3)).toHaveText('Missing');
  await tab('Comparisons');
  const stacks=page.locator('.channel-stacks');
  await expect(stacks.getByRole('heading',{name:'2025-02 · complete'})).toBeVisible();
  await expect(stacks.locator('[title="Taproom draft: 20.00 L"]')).toHaveCount(1);
  await expect(stacks.locator('[title="Distribution cans: 0.00 L"]')).toHaveCount(0);
  const comparison=page.locator('.historical-comparison');
  await expect(comparison.locator('meter')).toHaveCount(4);
  await expect(comparison.getByLabel('2025-01 current matched volume')).toHaveAttribute('value','30000');
  await expect(comparison.getByLabel('2025-01 prior matched volume')).toHaveAttribute('value','20000');
  await expect(comparison.getByLabel('2026-02 prior matched volume')).toHaveAttribute('value','0');
  const ytd = page.locator('table').filter({has:page.getByRole('columnheader',{name:'YTD change'})});
  await expect(ytd.getByRole('row').filter({has:page.getByRole('cell',{name:'2025',exact:true})})).toContainText('50.0%');
  await expect(ytd.getByRole('row').filter({has:page.getByRole('cell',{name:'2026',exact:true})})).toContainText('No comparable period');
  await expect(page.getByText('50.0%',{exact:true})).toHaveCount(2);
  await expect(page.locator('table').filter({has:page.getByRole('columnheader',{name:'YoY total'})}).getByText('Not comparable',{exact:true})).toHaveCount(3);
  await tab('Seasonality');
  await expect(page.getByText('1.00×',{exact:true})).toHaveCount(12);
  await expect(page.getByText('Unavailable: insufficient history',{exact:true})).toHaveCount(2);
  await tab('Comparisons');
  await expect(page.locator('meter[aria-label$="sold volume"]')).toHaveCount(4);
  await tab('Forecast Accuracy');
  await expect(page.getByText('Preferred model: historical seasonal')).toBeVisible();
  await expect(page.getByText('10.0%',{exact:true})).toBeVisible();
  await expect(page.getByText('Insufficient comparable months for backtesting.')).toHaveCount(2);
  includePos=true;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByRole('tab',{name:'Forecast Accuracy'})).toHaveAttribute('aria-selected','true');
  await tab('Comparisons');
  await expect(page.locator('table').filter({has:page.getByRole('columnheader',{name:'YoY total'})}).getByText('Loyverse POS',{exact:true})).toBeVisible();
  await expect(page.locator('table').filter({has:page.getByRole('columnheader',{name:'YoY total'})}).getByText('partial',{exact:true})).toBeVisible();
  await expect(page.getByText('2026-03-01 to 2026-03-05',{exact:true})).toBeVisible();
  await expect(page.getByText('Last successful POS sync: Mar 5, 2026, 6:00:00 AM')).toBeVisible();
  await tab('Overview');
  await expect(page.getByText('Invalid POS receipts: 1')).toBeVisible();
  await tab('Comparisons');
  await expect(stacks.getByRole('heading',{name:'2026-03 · partial'})).toBeVisible();
  await expect(stacks.locator('[title="Distribution cans: 0.35 L"]')).toHaveCount(1);
  const refund=stacks.locator('[title="Distribution kegs: -1.00 L"]');
  await expect(refund).toHaveCount(1);
  await expect(refund.locator('..')).toHaveCSS('justify-content',/^(flex|flow)-end$/);
  await expect(stacks.locator('[title="Taproom draft: 6.00 L"]').locator('..')).not.toHaveCSS('justify-content',/^(flex|flow)-end$/);
  await expect(comparison.locator('meter')).toHaveCount(4);
  await tab('Seasonality');
  await expect(heatmap.locator('.seasonal-cell.seasonal-mtd')).toContainText('5.36 L');
  await expect(heatmap.locator('.seasonal-cell.seasonal-mtd')).toContainText('Month to date');
  await tab('Overview');
  const annual=page.locator('.annual-observed');
  await annual.getByText('Annual volume details').click();
  const annual2026=annual.getByRole('row').filter({has:page.getByRole('cell',{name:'2026',exact:true})});
  await expect(annual2026.getByRole('cell').nth(5)).toHaveText('5.36 L');
  await expect(annual2026.getByRole('cell').last()).toHaveText('15.36 L');
  await expect(page.getByText('Latest POS receipt date: 2026-03-05')).toBeVisible();
  await page.getByRole('button',{name:'Review and verify POS months'}).click();
  await expect(page.getByLabel('POS month to review')).toBeFocused();
  await expect(page.getByRole('heading',{name:'POS receipt diagnostics'})).toBeVisible();
  await tab('Comparisons');
  await expect(page.locator('table').filter({has:page.getByRole('columnheader',{name:'YoY total'})}).getByText('Not comparable',{exact:true})).toHaveCount(4);
  await expect(ytd.getByRole('row').filter({has:page.getByRole('cell',{name:'2026',exact:true})})).toContainText('No comparable period');
  await tab('Explore Data');
  await page.getByLabel('Month coverage').selectOption('complete');
  await expect(page.getByText('4 matching months · 60.00 L observed net volume')).toBeVisible();
  await page.getByLabel('Month coverage').selectOption('incomplete');
  await expect(page.getByText('1 matching months · 5.36 L observed net volume')).toBeVisible();
  await page.getByLabel('Sales source').selectOption('csv');
  await expect(page.getByText('No months match the selected filters.')).toBeVisible();
  await expect(page.getByRole('button',{name:'Export filtered CSV'})).toBeDisabled();
  await page.getByLabel('Month coverage').selectOption('all');
  await page.getByLabel('Sales source').selectOption('all');
  await page.getByLabel('Sales source').selectOption('pos');
  await page.getByLabel('Sales channel').selectOption('distribution_can_ml');
  await expect(page.getByText('1 matching months · 0.35 L observed net volume')).toBeVisible();
  await expect(page.getByText('Prior year not comparable',{exact:true})).toBeVisible();
  const downloaded=page.waitForEvent('download');
  await page.getByRole('button',{name:'Export filtered CSV'}).click();
  expect((await downloaded).suggestedFilename()).toBe('brewforecast-historical-sales.csv');
  await page.getByLabel('Through month').fill('2025-01');
  await expect(page.getByText('No months match the selected filters.')).toBeVisible();
  await expect(page.getByRole('button',{name:'Export filtered CSV'})).toBeDisabled();
  await tab('POS Verification');
  await page.getByRole('button',{name:'Review POS month'}).click();
  await expect(page.getByText('Choose a completed month.')).toBeVisible();
  await page.getByLabel('POS month to review').fill('2025-03');
  blocked=true;
  await page.getByRole('button',{name:'Review POS month'}).click();
  await expect(page.getByText('Cannot verify: complete the sync and resolve receipt diagnostics.')).toBeVisible();
  await expect(page.getByRole('heading',{name:'Test snack',exact:true})).toBeVisible();
  await page.getByLabel('Confirm this is not beer').check();
  await page.getByRole('button',{name:'Not a beer',exact:true}).click();
  await expect(page.getByRole('status',{name:'POS verification result'})).toHaveText('Saved.');
  await expect(page.getByLabel('POS month to review')).toHaveValue('2025-03');
  await page.getByLabel('External report evidence (at least 10 characters)').fill('short');
  for(const label of ['External net draft pints','External net distribution kegs','External net cans']) await page.getByLabel(label,{exact:true}).fill('0');
  await page.getByRole('button',{name:'Verify month',exact:true}).click();
  await expect(page.getByRole('status',{name:'POS verification result'})).toHaveText('Confirm external report comparison first.');
  await expect(page.getByLabel('External report evidence (at least 10 characters)')).toHaveValue('short');
  await page.getByLabel('I checked all stores and mapped beer channels in Costa Rica time, net of refunds excluding cancelled receipts').check();
  await page.getByRole('button',{name:'Verify month',exact:true}).click();
  await expect(page.getByRole('status',{name:'POS verification result'})).toHaveText('Provide at least 10 characters of evidence.');
  await page.getByLabel('External report evidence (at least 10 characters)').fill('External report matches');
  await page.getByLabel('External net cans',{exact:true}).fill('1');
  await page.getByRole('button',{name:'Compare external report'}).click();
  await expect(page.getByRole('status',{name:'External report comparison'})).toContainText('Discrepancy');
  await page.getByRole('button',{name:'Verify month',exact:true}).click();
  await expect(page.getByRole('status',{name:'POS verification result'})).toHaveText('Report differs from observed totals or receipt diagnostics remain.');
  await page.getByLabel('External net cans',{exact:true}).fill('0');
  await page.getByRole('button',{name:'Compare external report'}).click();
  await expect(page.getByRole('status',{name:'External report comparison'})).toContainText('Totals match; manual approval still required.');
  await page.getByRole('button',{name:'Verify month',exact:true}).click();
  await expect(page.getByRole('status',{name:'POS verification result'})).toHaveText('Saved.');
  await expect(page.getByLabel('POS month to review')).toHaveValue('2025-03');
  await expect(page.getByText('Confirmed zero net sales.')).toBeVisible();
  await page.getByRole('button',{name:'Revoke verification'}).click();
  await expect(page.getByRole('status',{name:'POS verification result'})).toHaveText('Confirm revocation first.');
  await page.getByLabel('Confirm revocation').check();
  await page.getByRole('button',{name:'Revoke verification'}).click();
  await expect(page.getByRole('status',{name:'POS verification result'})).toHaveText('Saved.');
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/historical-dashboard.json',JSON.stringify(coverage));
});
