import {test,expect} from '@playwright/test';
import {mkdir,writeFile,readFile} from 'node:fs/promises';

test('historical confidence filters distinguish reconciled and independently verified months',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const row=(month,source,status,volume,extra={})=>({month,source,status,total_ml:volume,taproom_ml:volume,distribution_keg_ml:0,distribution_can_ml:0,...extra});
  const rows=[
    row('2024-01-01','csv','complete',10000),
    row('2024-02-01','csv','complete',20000),
    row('2025-01-01','pos','reconciled',15000),
    row('2025-02-01','pos','complete',30000,{confidence:'independently_verified'}),
    row('2025-03-01','pos','complete',0,{confidence:'independently_verified',confirmed_zero:true}),
    row('2025-04-01','pos','complete',4000),
    row('2025-05-01','pos','unverified',5000)
  ];
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/unified'))return route.fulfill({json:{rows,last_successful_sync:null,invalid_receipts:0}});
    if(path.endsWith('/seasonality')){
      const profile={factors:Array(12).fill(1),years:[2024,2025],month_years:Array.from({length:12},(_,i)=>i<3?[2024,2025]:[2024]),status:'available'};
      const unavailable={factors:null,years:[],status:'insufficient_history'};
      return route.fulfill({json:{profiles:{taproom:profile,distribution_keg:unavailable,distribution_can:unavailable}}});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/#historical-overview');
  await page.getByRole('tab',{name:'Explore Data',exact:true}).click();
  const coverage=page.getByLabel('Month coverage');
  await coverage.selectOption('reconciled');
  await expect(page.getByText('1 matching months · 15.00 L observed net volume',{exact:true})).toBeVisible();
  await expect(page.getByLabel('2025-01 comparable prior year')).toHaveAttribute('value','10000');
  await coverage.selectOption('verified');
  await expect(page.getByText('2 matching months · 30.00 L observed net volume',{exact:true})).toBeVisible();
  await page.getByLabel('Sales source').selectOption('pos');
  await page.getByLabel('Sales channel').selectOption('taproom_ml');
  await expect(page.getByLabel('2025-02 comparable prior year')).toHaveAttribute('value','20000');
  const pending=page.waitForEvent('download');
  await page.getByRole('button',{name:'Export filtered CSV'}).click();
  const download=await pending;
  const csv=await readFile(await download.path(),'utf8');
  expect(csv.trim().split('\n')).toEqual([
    'month,source,status,channel,volume_ml,prior_year_volume_ml',
    '2025-02-01,pos,complete,taproom_ml,30000,20000',
    '2025-03-01,pos,complete,taproom_ml,0,'
  ]);
  await page.getByLabel('From month').fill('2025-03');
  await expect(page.getByText('1 matching months · 0.00 L observed net volume',{exact:true})).toBeVisible();
  await page.getByRole('tab',{name:'Comparisons',exact:true}).click();
  await expect(page.getByText('confirmed zero',{exact:true})).toBeVisible();
  await page.getByRole('tab',{name:'Seasonality',exact:true}).click();
  await expect(page.locator('.seasonal-cell').filter({hasText:'Verified'})).toHaveCount(2);
  await expect(page.locator('.seasonal-cell').filter({hasText:'Complete'})).toHaveCount(1);
  await expect(page.getByLabel('Jan: 1.00× · Years: 2024, 2025',{exact:true})).toBeVisible();
  await expect(page.getByLabel('Dec: 1.00× · Years: 2024',{exact:true})).toBeVisible();
  // The export object URL is revoked asynchronously; collect coverage after it runs.
  await page.waitForTimeout(1100);
  const result=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/historical-coverage-filter.json',JSON.stringify(result));
});
