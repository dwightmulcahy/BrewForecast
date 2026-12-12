import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('verification explains missing variant identifiers and failed post-mapping reload',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let mapped=false,updates=0;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    if(path.includes('/verification/')){
      if(mapped)return route.fulfill({status:503,json:{detail:'Review temporarily unavailable'}});
      return route.fulfill({json:{status:'unverified',can_verify:false,total_ml:0,taproom_ml:0,distribution_keg_ml:0,distribution_can_ml:0,invalid_lines:0,unmapped_lines:2,unmapped_products:[
        {line_count:1,first_day:'2025-01-01',last_day:'2025-01-01'},
        {variant_id:'food',line_count:1,first_day:'2025-01-01',last_day:'2025-01-01'}
      ]}});
    }
    if(path.endsWith('/pos/variants'))return route.fulfill({json:[{variant_id:'food',item_name:'Snack',variant:{}}]});
    if(path.endsWith('/beers'))return route.fulfill({json:[]});
    if(path.endsWith('/pos/mappings/food')){
      expect(route.request().method()).toBe('PUT');
      expect(route.request().postDataJSON()).toEqual({channel:'ignored'});
      mapped=true;updates++;
      return route.fulfill({json:{channel:'ignored'}});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/#historical-verification');
  const section=page.locator('#pos-verification');
  await section.getByLabel('POS month to review').fill('2025-01');
  await section.getByRole('button',{name:'Review POS month'}).click();
  await expect(section.getByRole('heading',{name:'Missing variant ID',exact:true})).toBeVisible();
  const snack=section.locator('article').filter({has:page.getByRole('heading',{name:'Snack',exact:true})});
  await snack.getByLabel('Confirm this is not beer').check();
  await snack.getByRole('button',{name:'Not a beer',exact:true}).click();
  await expect(section.getByText('Review temporarily unavailable',{exact:true}).first()).toBeVisible();
  await expect(section.getByRole('button',{name:'Review POS month'})).toBeEnabled();
  expect(updates).toBe(1);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/pos-verification-reload-failure.json',JSON.stringify(coverage));
});
