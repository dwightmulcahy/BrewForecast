import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
import {openView} from './navigation.mjs';

test('effective dated serving history supports confirmed changes, corrections and reversals',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let entries=[],audit=[],writes=0,failLoad=true,conflict=true;
  const base='/api/pos/mappings/can/serving-history';
  await page.route('**/api/**',route=>{
    const req=route.request(),path=new URL(req.url()).pathname;
    if(path.endsWith('/pos/variants'))return route.fulfill({json:[
      {variant_id:'can',item_name:'IPA cans',variant:{},mapping:{beer_id:1,serving_ml:473,channel:'can'}},
      {variant_id:'food',item_name:'Food',variant:{},mapping:{beer_id:null,serving_ml:0,channel:'ignored'}}
    ]});
    if(path.endsWith('/beers'))return route.fulfill({json:[{id:1,name:'IPA'}]});
    if(path.endsWith('/serving-audit'))return route.fulfill({json:audit});
    if(path===base&&req.method()==='GET'){
      if(failLoad){failLoad=false;return route.fulfill({status:503,json:{detail:'History temporarily unavailable'}});}
      return route.fulfill({json:entries});
    }
    if(path===base){
      const data=req.postDataJSON();writes++;
      expect(data).toEqual({effective_date:'2026-08-01',serving_ml:355,reason:'Verified actual date',confirm_historical_recalculation:true});
      entries=[{...data,recorded_at:'2026-12-19T12:00:00Z'}];
      return route.fulfill({json:entries[0]});
    }
    if(path.startsWith(base+'/')&&path.endsWith('/correct')){
      const data=req.postDataJSON();writes++;
      expect(data.expected_recorded_at).toBe(entries[0].recorded_at);
      expect(data.confirm_historical_recalculation).toBe(true);
      if(conflict){conflict=false;return route.fulfill({status:409,json:{detail:'Serving history changed; reload before correcting'}});}
      const previous=entries[0];
      entries=data.replacement?[{...data.replacement,reason:data.reason,recorded_at:'2026-12-19T12:01:00Z'}]:[];
      audit.unshift({old_entry:previous,new_entry:entries[0]??null,reason:data.reason,changed_at:'2026-12-19T12:01:00Z'});
      return route.fulfill({json:{}});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'POS mappings');
  await page.getByText('IPA cans',{exact:true}).click();
  await page.getByText('Dated serving history',{exact:true}).click();
  const refresh=page.getByRole('button',{name:'Load / refresh serving history'});
  await refresh.click();
  await expect(page.getByText('History temporarily unavailable',{exact:true})).toBeVisible();
  await refresh.click();
  await expect(page.getByText('No dated changes.',{exact:false})).toBeVisible();
  const add=page.locator('form').filter({has:page.getByRole('heading',{name:'Add dated serving change'})});
  await add.getByLabel('Effective local date').fill('2026-08-01');
  await add.getByLabel('Dated serving volume (mL)').fill('355');
  await add.getByLabel('Reason (at least 10 characters)').fill('Verified actual date');
  await add.getByRole('button',{name:'Add serving change'}).click();
  await expect(page.getByText('Confirm historical volume recalculation first.',{exact:true}).first()).toBeVisible();
  await add.getByLabel('Confirm historical volume recalculation').check();
  await add.getByLabel('Reason (at least 10 characters)').fill('short');
  await add.getByRole('button',{name:'Add serving change'}).click();
  await expect(page.getByText('Enter a reason of at least 10 characters.',{exact:true}).first()).toBeVisible();
  await add.getByLabel('Reason (at least 10 characters)').fill('Verified actual date');
  await add.getByLabel('Dated serving volume (mL)').fill('0');
  await add.getByRole('button',{name:'Add serving change'}).click();
  await expect(page.getByText('Enter a positive whole serving volume',{exact:false}).first()).toBeVisible();
  expect(writes).toBe(0);
  await add.getByLabel('Dated serving volume (mL)').fill('355');
  await add.getByRole('button',{name:'Add serving change'}).click();
  await page.locator('summary').filter({hasText:'2026-08-01 · 355 mL'}).click();
  const correct=page.locator('form').filter({has:page.getByRole('heading',{name:'Correct dated change'})});
  await correct.getByLabel('Effective local date').fill('2026-07-15');
  await correct.getByLabel('Dated serving volume (mL)').fill('350');
  await correct.getByLabel('Reason (at least 10 characters)').fill('Correct original date');
  await correct.getByLabel('Confirm historical volume recalculation').check();
  await correct.getByRole('button',{name:'Save dated correction'}).click();
  await expect(page.getByText('Serving history changed; reload before correcting',{exact:true}).first()).toBeVisible();
  await correct.getByRole('button',{name:'Save dated correction'}).click();
  await page.locator('summary').filter({hasText:'2026-07-15 · 350 mL'}).click();
  const reverse=page.locator('form').filter({has:page.getByRole('heading',{name:'Reverse dated change'})});
  await reverse.getByLabel('Reason (at least 10 characters)').fill('Reverse incorrect date');
  await reverse.getByLabel('Confirm historical volume recalculation').check();
  await reverse.getByRole('button',{name:'Reverse serving change'}).click();
  await expect(page.getByText('No dated changes.',{exact:false})).toBeVisible();
  await page.getByText('Correction and reversal audit (2)',{exact:true}).click();
  await expect(page.getByRole('cell',{name:'Removed',exact:true})).toBeVisible();
  await expect(page.getByRole('cell',{name:'Reverse incorrect date',exact:true})).toBeVisible();
  expect(writes).toBe(4);
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/serving-history-editor.json',JSON.stringify(await page.coverage.stopJSCoverage()));
});
