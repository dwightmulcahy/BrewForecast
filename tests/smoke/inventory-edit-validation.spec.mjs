import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('inventory edits preserve compatible units and require confirmation before mutation',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const beers=[{id:1,name:'Test IPA',active:true,keg_ml:19558,can_ml:355}];
  let event={id:1,revision:1,event_key:'manual-test',beer_id:1,stock_type:'draft',kind:'adjustment',volume_ml:-1000,original_quantity:null,original_unit:null,occurred_at:'2026-12-06T12:00:00Z',note:'Original adjustment'};
  let previews=0,updates=0,deletes=0;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    const method=route.request().method();
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[],unmapped_variants:[]}});
    if(path.endsWith('/events'))return route.fulfill({json:[event]});
    if(path.endsWith('/beers'))return route.fulfill({json:beers});
    if(path.endsWith('/packaging'))return route.fulfill({json:[{effective_month:'2025-01-01',can_ml:355}]});
    if(path.endsWith('/events/1/preview')){
      const body=route.request().postDataJSON();
      expect(body.expected_revision).toBe(event.revision);
      if(body.action==='delete'){
        deletes++;
        return route.fulfill({status:409,json:{detail:'Inventory revision changed'}});
      }
      expect(body.action).toBe('edit');
      expect(body.event).toMatchObject({event_key:'manual-test',beer_id:1,stock_type:'can',kind:'adjustment',quantity:'-2',unit:'l',note:'Corrected adjustment'});
      previews++;
      return route.fulfill({json:{impact:[{name:'Test IPA',stock_type:'can',before_ml:5000,after_ml:3000}]}});
    }
    if(path.endsWith('/events/1')&&method==='PUT'){
      const body=route.request().postDataJSON();
      expect(body.expected_revision).toBe(1);
      expect(body.event).toMatchObject({stock_type:'can',quantity:'-2',unit:'l'});
      event={...event,...body.event,revision:2,volume_ml:-2000,original_quantity:'-2',original_unit:'l'};
      updates++;
      return route.fulfill({json:event});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'Inventory');
  const entry=page.locator('form').filter({has:page.getByRole('heading',{name:'Record inventory event',exact:true})});
  await entry.getByLabel('Event',{exact:true}).selectOption('adjustment');
  await entry.getByLabel('Quantity',{exact:true}).fill('-2');
  await entry.getByLabel('Unit',{exact:true}).selectOption('l');
  await entry.getByLabel('Quantity',{exact:true}).dispatchEvent('input');
  await expect(entry).toContainText(/Equivalent inventory volume: -2[,.]?000 mL/);
  await page.getByRole('button',{name:'Edit inventory event #1',exact:true}).click();
  const edit=page.locator('form').filter({has:page.getByRole('heading',{name:'Edit inventory event #1',exact:true})});
  await expect(edit.getByLabel('Quantity',{exact:true})).toHaveValue('-1000');
  await edit.getByLabel('Unit',{exact:true}).selectOption('l');
  await edit.getByLabel('Stock type',{exact:true}).selectOption('can');
  await expect(edit.getByLabel('Unit',{exact:true})).toHaveValue('l');
  await expect(edit.getByLabel('Unit',{exact:true}).locator('option[value="sixtel"]')).toHaveCount(0);
  await edit.getByLabel('Unit',{exact:true}).selectOption('can');
  await edit.getByLabel('Stock type',{exact:true}).selectOption('draft');
  await expect(edit.getByLabel('Unit',{exact:true})).toHaveValue('sixtel');
  await edit.getByLabel('Stock type',{exact:true}).selectOption('can');
  await edit.getByLabel('Unit',{exact:true}).selectOption('l');
  await edit.getByLabel('Quantity',{exact:true}).fill('-2');
  await edit.getByLabel('Reason / reference').fill('Corrected adjustment');
  page.once('dialog',dialog=>dialog.dismiss());
  await edit.getByRole('button',{name:'Save changes'}).click();
  await expect(page.getByText('Edit cancelled.',{exact:true})).toBeVisible();
  expect(previews).toBe(1);
  expect(updates).toBe(0);
  page.once('dialog',dialog=>dialog.accept());
  await edit.getByRole('button',{name:'Save changes'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  expect(updates).toBe(1);
  expect(previews).toBe(2);
  const remove=page.getByRole('button',{name:'Delete inventory event #1',exact:true});
  await remove.click();
  await expect(page.getByText('Inventory revision changed',{exact:true})).toBeVisible();
  await expect(remove).toBeEnabled();
  expect(deletes).toBe(1);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/inventory-edit-validation.json',JSON.stringify(coverage));
});
