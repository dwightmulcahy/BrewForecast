import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('historical mapping correction requires confirmation and recovers from API errors',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let mapping={beer_id:99,serving_ml:473,channel:'draft'};
  let empty=false, attempts=0;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/pos/variants'))return route.fulfill({json:empty?[]:[
      {variant_id:'legacy',item_name:'',variant:{},mapping},
      {variant_id:'unlabelled',item_name:'',variant:{},mapping:null}
    ]});
    if(path.endsWith('/beers'))return route.fulfill({json:[{id:1,name:'Test IPA',active:true}]});
    if(path.endsWith('/pos/mappings/legacy/correct')){
      expect(route.request().method()).toBe('POST');
      expect(route.request().postDataJSON()).toEqual({
        expected:{beer_id:99,serving_ml:473,channel:'draft'},
        replacement:{channel:'ignored'},reason:'Confirmed non beer product',
        confirm_historical_recalculation:true
      });
      attempts++;
      if(attempts===1)return route.fulfill({status:409,json:{detail:'Mapping changed; reload and retry'}});
      mapping={beer_id:null,serving_ml:0,channel:'ignored'};
      return route.fulfill({json:mapping});
    }
    if(path.endsWith('/pos/mappings/unlabelled')){
      expect(route.request().method()).toBe('PUT');
      expect(route.request().postDataJSON()).toEqual({channel:'ignored'});
      return route.fulfill({json:{channel:'ignored'}});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'POS mappings');
  await page.getByText('legacy',{exact:true}).click();
  const editor=page.locator('details.editor').filter({has:page.getByText('legacy',{exact:true})});
  await expect(editor).toContainText('Unknown beer');
  await editor.getByLabel('Channel',{exact:true}).selectOption('ignored');
  await editor.getByLabel('Reason (at least 10 characters)').fill('Confirmed non beer product');
  const apply=editor.getByRole('button',{name:'Apply correction'});
  await apply.click();
  await expect(page.getByRole('status').filter({hasText:'Confirm historical recalculation first.'})).toBeVisible();
  expect(attempts).toBe(0);
  await editor.getByLabel('Recalculate historical sales and inventory').check();
  await apply.click();
  await expect(page.getByRole('status').filter({hasText:'Mapping changed; reload and retry'})).toBeVisible();
  await expect(apply).toBeEnabled();
  await apply.click();
  await expect(editor.getByText('Not a beer · Excluded from forecasts',{exact:true})).toBeAttached();
  expect(attempts).toBe(2);
  const item=page.locator('.mapping-item').filter({has:page.getByRole('heading',{name:'unlabelled',exact:true})});
  await item.getByLabel('Channel',{exact:true}).selectOption('ignored');
  await item.getByRole('button',{name:'Save mapping'}).click();
  await expect(page.getByRole('status').filter({hasText:'Saved.'})).toBeVisible();
  empty=true;
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(page.getByText('No POS variants imported yet.',{exact:true})).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/pos-mapping-correction-edges.json',JSON.stringify(coverage));
});
