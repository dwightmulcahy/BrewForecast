import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
test('command center selects physical stock pools and preserves unknown data',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const draft={name:'Demo IPA',beer_id:1,stock_type:'draft',stock_ml:39116,keg_ml:19558,status:'brew_now',days_remaining:6,stockout_date:'2026-12-13',brew_date:'2026-12-07',shared_keg_inventory:true,supply_type:'brewed',depletion_trajectory:[{date:'2026-12-07',closing_ml:35000}],conditional_trajectory:[]};
  const purchased={name:'Demo lager',beer_id:2,stock_type:'can',stock_ml:3550,can_ml:355,status:'scheduled',days_remaining:20,supply_type:'purchased'};
  const unknown={name:'Demo stout',beer_id:3,stock_type:'draft',stock_ml:null,status:'insufficient_history',provisional:true};
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-12-07',forecasts:[draft,purchased,unknown],unmapped_variants:[],invalid_receipt_count:0}});
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[{month:'2026-10-01',status:'complete',source:'historical',total_ml:120000},{month:'2026-11-01',status:'complete',source:'POS',total_ml:150000},{month:'2026-12-01',status:'partial',source:'POS',total_ml:9000}]}});
    if(path.endsWith('/worker/status'))return route.fulfill({json:{state:'unavailable',jobs:{}}});
    return route.fulfill({json:{}});
  });
  await page.goto('/');
  await expect(page.getByRole('heading',{name:'Brewery overview',exact:true})).toBeVisible();
  const trend=page.locator('section.command-panel').filter({has:page.getByRole('heading',{name:'Monthly sales trend',exact:true})});
  await trend.getByText('Chart data table',{exact:true}).click();
  await expect(trend.getByRole('cell',{name:'120.00',exact:true})).toBeVisible();
  await expect(trend.getByRole('cell',{name:'150.00',exact:true})).toBeVisible();
  await expect(trend.getByRole('cell',{name:'2026-12-01',exact:true})).toHaveCount(0);
  await expect(page.getByRole('button',{name:'Dashboard',exact:true})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByRole('button',{name:'Select Demo IPA Shared draft / on-demand cans'})).toHaveAttribute('aria-pressed','true');
  await expect(page.getByText('2.0 sixtels',{exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Demo IPA · Depletion forecast'})).toBeVisible();
  await page.getByRole('button',{name:'Select Demo lager Packaged cans'}).click();
  await expect(page.getByText('10 cans equivalent',{exact:true})).toBeVisible();
  await expect(page.getByText('Purchased beer',{exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Demo lager · Depletion forecast'})).toBeVisible();
  await expect(page.locator('.compact-beer')).toHaveCount(2);
  await expect(page.locator('.uncounted-section')).not.toHaveAttribute('open','');
  await expect(page.getByRole('button',{name:'Select Demo stout Draft',includeHidden:true})).toBeHidden();
  await page.getByText('1 uncounted stock pool',{exact:true}).click();
  await page.getByRole('button',{name:'Select Demo stout Draft'}).click();
  await expect(page.getByRole('heading',{name:'Demo stout · Depletion forecast'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Select Demo stout Draft'})).toContainText('Days unavailable');
  for(const width of [320,390]) {
    await page.setViewportSize({width,height:844});
    expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBeTruthy();
  }
  await page.reload();
  await expect(page.getByRole('heading',{name:'Brewery overview',exact:true})).toBeVisible();
  await expect(page.getByRole('button',{name:'Select Demo IPA Shared draft / on-demand cans'})).toHaveAttribute('aria-pressed','true');
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/command-center.json',JSON.stringify(coverage));
});
