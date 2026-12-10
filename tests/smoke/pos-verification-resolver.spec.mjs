import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('POS verification resolves catalog gaps and requires explicit exclusion',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const beer={id:1,name:'Test IPA',active:true};
  let catalogFailure=true,mapped=false,excluded=false,updates=0;
  const products=['existing','missing','draft-item','food'].map(variant_id=>({variant_id,item_name:variant_id==='missing'?'':undefined,line_count:1,first_day:'2025-01-01',last_day:'2025-01-31'}));
  const variants=()=>[
    {variant_id:'existing',item_name:'Existing beer',variant:{},mapping:{beer_id:1,channel:'draft',serving_ml:473}},
    {variant_id:'draft-item',item_name:'Draft IPA',variant:{},mapping:mapped?{beer_id:1,channel:'draft',serving_ml:473}:null},
    {variant_id:'food',item_name:'Food item',variant:{},mapping:excluded?{channel:'ignored',beer_id:null,serving_ml:0}:null}
  ];
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[],last_successful_sync:null,invalid_receipts:0}});
    if(path.includes('/verification/'))return route.fulfill({json:{
      status:'unverified',can_verify:false,total_ml:0,taproom_ml:0,distribution_keg_ml:0,distribution_can_ml:0,invalid_lines:0,
      unmapped_lines:products.length,unmapped_products:products,verification_blockers:['unmapped_lines']
    }});
    if(path.endsWith('/pos/variants')){
      if(catalogFailure)return route.fulfill({status:503,json:{detail:'Catalog unavailable'}});
      return route.fulfill({json:variants()});
    }
    if(path.endsWith('/beers'))return route.fulfill({json:[beer]});
    if(path.endsWith('/pos/mappings/draft-item')){
      expect(route.request().method()).toBe('PUT');
      expect(route.request().postDataJSON()).toEqual({beer_id:1,channel:'draft',serving_ml:473});
      mapped=true;updates++;
      return route.fulfill({json:{channel:'draft'}});
    }
    if(path.endsWith('/pos/mappings/food')){
      expect(route.request().method()).toBe('PUT');
      expect(route.request().postDataJSON()).toEqual({channel:'ignored'});
      excluded=true;updates++;
      return route.fulfill({json:{channel:'ignored'}});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/#historical-verification');
  const section=page.locator('#pos-verification');
  await section.getByLabel('POS month to review').fill('2025-01');
  const review=section.getByRole('button',{name:'Review POS month'});
  await review.click();
  await expect(section).toContainText('Unable to load mapping controls: Catalog unavailable');
  catalogFailure=false;
  await review.click();
  const article=name=>section.locator('article').filter({has:page.getByRole('heading',{name,exact:true})});
  await expect(article('Existing beer')).toContainText('Mapping already exists; review this month again.');
  await expect(article('missing')).toContainText('Variant is absent from the POS catalog.');
  const draft=article('Draft IPA');
  await draft.getByLabel('Beer',{exact:true}).selectOption('1');
  await draft.getByLabel('Serving volume (mL)').fill('473');
  await draft.getByRole('button',{name:'Save mapping'}).click();
  await expect(section.getByRole('status',{name:'POS verification result'})).toHaveText('Saved.');
  await expect(draft).toContainText('Mapping already exists');
  const food=article('Food item');
  await food.getByRole('button',{name:'Not a beer',exact:true}).click();
  await expect(section.getByRole('status',{name:'POS verification result'})).toHaveText('Confirm this product is not beer before excluding it.');
  expect(updates).toBe(1);
  await food.getByLabel('Confirm this is not beer').check();
  await food.getByRole('button',{name:'Not a beer',exact:true}).click();
  await expect(food).toContainText('Mapping already exists');
  expect(updates).toBe(2);
  await section.getByRole('button',{name:'Open POS mappings'}).click();
  await expect(page.getByRole('heading',{name:'Loyverse product mappings'})).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/pos-verification-resolver.json',JSON.stringify(coverage));
});
