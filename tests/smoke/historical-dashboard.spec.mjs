import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('historical dashboard displays actual imported volumes and comparable months', async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let empty=true;
  let includePos=false;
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
    if(path.endsWith('/backtest')) return route.fulfill({json:{profiles:{
      taproom:{preferred_model:'historical_seasonal',models:{recent_daily_rate:{observations:12,mae_ml:1000,wape_pct:10,bias_ml:500},historical_seasonal:{observations:12,mae_ml:500,wape_pct:null,bias_ml:-100}}},
      distribution_keg:{models:null},distribution_can:{models:null}
    }}});
    if(path.endsWith('/seasonality')) return route.fulfill({json:{profiles:{taproom:available,distribution_keg:missing,distribution_can:missing}}});
    if(path.endsWith('/unified')) return route.fulfill({json:{
      rows:empty?[]:[...rows.map(r=>({...r,source:'csv',status:'complete'})),...(includePos?[{
        month:'2026-03-01',source:'pos',status:'partial',first_receipt_day:'2026-03-01',
        last_receipt_day:'2026-03-05',taproom_ml:5000,distribution_keg_ml:0,distribution_can_ml:355,
        total_ml:5355,unmapped_lines:1,invalid_lines:0
      }]:[])],last_successful_sync:includePos?'2026-03-05T12:00:00Z':null,invalid_receipts:includePos?1:0
    }});
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Historical sales',exact:true}).click();
  await expect(page.getByText('Import historical sales to see trends.')).toBeVisible();
  empty=false;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('50.0%',{exact:true})).toBeVisible();
  await expect(page.getByText('Not comparable',{exact:true})).toHaveCount(3);
  await expect(page.getByText('1.00×',{exact:true})).toHaveCount(12);
  await expect(page.getByText('Unavailable: insufficient history',{exact:true})).toHaveCount(2);
  await expect(page.locator('meter')).toHaveCount(4);
  await expect(page.getByText('Preferred model: historical seasonal')).toBeVisible();
  await expect(page.getByText('10.0%',{exact:true})).toBeVisible();
  await expect(page.getByText('Insufficient comparable months for backtesting.')).toHaveCount(2);
  includePos=true;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('Loyverse POS',{exact:true})).toBeVisible();
  await expect(page.getByText('partial',{exact:true})).toBeVisible();
  await expect(page.getByText('2026-03-01 to 2026-03-05',{exact:true})).toBeVisible();
  await expect(page.getByText('Last successful POS sync: 2026-03-05T12:00:00Z')).toBeVisible();
  await expect(page.getByText('Invalid POS receipts: 1')).toBeVisible();
  await expect(page.getByRole('heading',{name:'POS receipt diagnostics'})).toBeVisible();
  await expect(page.getByText('Not comparable',{exact:true})).toHaveCount(4);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/historical-dashboard.json',JSON.stringify(coverage));
});
