import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('dashboard pointer tooltips, pinned points and pool selection remain consistent',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const rows=[
    {beer_id:1,name:'Test IPA',stock_type:'draft',stock_ml:39116,keg_ml:19558,supply_type:'house_brewed',status:'scheduled',depletion_trajectory:[{date:'2026-12-08',closing_ml:35000},{date:'2026-12-09',closing_ml:34000}]},
    {beer_id:2,name:'Test lager',stock_type:'can',stock_ml:3550,can_ml:355,supply_type:'purchased',status:'brew_now',provisional:true}
  ];
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-12-08',forecasts:rows,unmapped_variants:[],invalid_receipt_count:0}});
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    if(path.endsWith('/worker/status'))return route.fulfill({json:{state:'unavailable',jobs:{}}});
    return route.fulfill({json:{}});
  });
  await page.goto('/');
  const chart=page.locator('.dashboard-supply');
  const first=chart.getByRole('button',{name:'Test IPA · draft · 2026-12-08 · 35.00 L',exact:true});
  const second=chart.getByRole('button',{name:'Test IPA · draft · 2026-12-09 · 34.00 L',exact:true});
  const tooltip=chart.getByRole('tooltip');
  await expect(first).toBeVisible();
  await first.dispatchEvent('pointerenter');
  await expect(tooltip).toContainText('35.00 L');
  await first.dispatchEvent('pointerleave');
  await expect(tooltip).toBeHidden();
  await first.focus();
  await first.press('Enter');
  await second.dispatchEvent('pointerenter');
  await expect(tooltip).toContainText('34.00 L');
  await second.dispatchEvent('pointerleave');
  await expect(tooltip).toContainText('35.00 L');
  await first.press('Escape');
  await expect(tooltip).toBeHidden();
  const ipa=page.getByRole('button',{name:'Select Test IPA Draft',exact:true});
  const lager=page.getByRole('button',{name:'Select Test lager Packaged cans',exact:true});
  await expect(ipa).toHaveAttribute('aria-pressed','true');
  await ipa.click();
  await expect(ipa).toHaveAttribute('aria-pressed','false');
  await expect(first).toHaveCount(0);
  await expect(chart.getByRole('heading',{name:'No projections available'})).toBeVisible();
  await expect(chart.locator('svg')).toHaveCount(0);
  await expect(chart).toContainText('Insufficient sales history · provisional: incomplete sales or mappings');
  await lager.click();
  await expect(chart).toContainText('No counted supply available for the selected pools.');
  await ipa.click();
  await expect(first).toBeVisible();
  await expect(ipa).toHaveAttribute('aria-pressed','true');
  await page.getByRole('button',{name:'View supply priorities'}).click();
  await expect(page.getByRole('heading',{name:'Supply priorities',exact:true})).toBeFocused();
  await expect(page.locator('.command-priorities')).toContainText('Order now');
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/dashboard-pointer-selection.json',JSON.stringify(coverage));
});
