import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('dashboard chart supports pinned points, horizon changes and provisional pools',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const rows=[{beer_id:1,name:'Projected IPA',stock_type:'draft',stock_ml:39116,keg_ml:19558,
    supply_type:'house_brewed',status:'scheduled',provisional:false,depletion_trajectory:[
      {date:'2026-12-08',closing_ml:35000},{date:'2026-12-09',closing_ml:34000}]},
    {beer_id:2,name:'Provisional lager',stock_type:'can',stock_ml:3550,can_ml:355,
    supply_type:'purchased',status:'scheduled',provisional:true,depletion_trajectory:[{date:'2026-12-08',closing_ml:1000}]},
    {beer_id:3,name:'Nonphysical can record',stock_type:'can',stock_ml:100,physical_pool:false},
    {beer_id:4,name:'Unforecast stout',stock_type:'draft',stock_ml:19558,keg_ml:19558,
    supply_type:'house_brewed',status:'insufficient_history',provisional:true,forecast:null},
    {beer_id:5,name:'Modeled porter',stock_type:'draft',stock_ml:19558,keg_ml:19558,
    supply_type:'house_brewed',status:'scheduled',provisional:false,forecast:{daily_ml:100}}];
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-12-08',forecasts:rows,stale_sales:true,unmapped_variants:[{id:'v1'}],invalid_receipt_count:2}});
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    if(path.endsWith('/worker/status'))return route.fulfill({json:{state:'unavailable',jobs:{}}});
    return route.fulfill({json:{}});
  });
  await page.goto('/');
  const chart=page.locator('.dashboard-supply');
  const first=chart.getByRole('button',{name:'Projected IPA · draft · 2026-12-08 · 35.00 L'});
  const second=chart.getByRole('button',{name:'Projected IPA · draft · 2026-12-09 · 34.00 L'});
  await expect(first).toBeVisible();
  await expect(chart.getByRole('button',{name:'Provisional lager · can (provisional) · 2026-12-08 · 1.00 L'})).toBeVisible();
  await expect(chart).toContainText('Dashed lines are provisional (stale POS sales, 1 unmapped POS variants, 2 invalid receipts)');
  await expect(chart).toContainText('4 selected physical pools · 4 counted · 2 projected');
  const flat=chart.locator('.unprojected-supply');
  await expect(chart.getByRole('heading',{name:'Counted stock without a projection'})).toBeVisible();
  await expect(flat.getByRole('row',{name:/Unforecast stout · draft/})).toContainText('Insufficient sales history · provisional: stale POS sales, 1 unmapped POS variants, 2 invalid receipts');
  await expect(flat.getByRole('row',{name:/Modeled porter · draft/})).toContainText('Projection unavailable');
  await expect(page.getByRole('button',{name:/Select Nonphysical/})).toHaveCount(0);
  await first.focus();
  await first.press('Space');
  await second.focus();
  await expect(chart.getByRole('tooltip')).toContainText('34.00 L');
  await page.getByLabel('Supply projection horizon').focus();
  await expect(chart.getByRole('tooltip')).toContainText('35.00 L');
  await first.focus();
  await first.press('Space');
  await expect(chart.getByRole('tooltip')).toBeHidden();
  await page.getByLabel('Supply projection horizon').selectOption('30');
  await expect(chart.locator('svg').getByText('2027-01-06',{exact:true})).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/dashboard-interactions.json',JSON.stringify(coverage));
});
