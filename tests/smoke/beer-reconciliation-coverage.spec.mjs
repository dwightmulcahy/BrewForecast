import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('beer reconciliation recovers from preview failure and submits confirmed physical counts',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let beer={id:1,name:'Test IPA',style:'IPA',active:true,keg_ml:19558,loss_bps:400,lead_days:21,safety_days:7,batch_yield_ml:700000,supply_type:'house_brewed',supplier:'',purchase_lead_days:7,draft_enabled:true,can_enabled:true,can_inventory_mode:'separate',can_ml:355,can_loss_bps:0};
  let previews=0, saves=0;
  const expected={token:'test-reconciliation-token'};
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    const method=route.request().method();
    if(path.endsWith('/beers')&&method==='GET')return route.fulfill({json:[beer]});
    if(path.endsWith('/beers/1/reconciliation')&&method==='GET'){
      previews++;
      if(previews===1)return route.fulfill({status:503,json:{detail:'Inventory preview temporarily unavailable'}});
      return route.fulfill({json:{expected,stocks:[{stock_type:'draft',volume_ml:19558},{stock_type:'can',volume_ml:355}],mappings:[{}],batches:[{status:'planned'},{status:'completed'}]}});
    }
    if(path.endsWith('/beers/1/reconciliation')&&method==='POST'){
      const payload=route.request().postDataJSON();
      expect(payload).toMatchObject({expected,draft_ml:19558,can_ml:0,reason:'Verified physical stock',confirm_physical_counts:true,replacement:{name:'Test IPA',can_inventory_mode:'on_demand'}});
      beer={...beer,...payload.replacement};saves++;
      return route.fulfill({json:beer});
    }
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'Beers');
  const editor=page.locator('details').filter({has:page.locator('summary').getByText('Test IPA',{exact:true})});
  await editor.locator('summary').click();
  await editor.getByLabel('Can inventory method',{exact:true}).selectOption('on_demand');
  const preview=editor.getByRole('button',{name:'Preview inventory reconciliation'});
  await expect(editor.getByLabel('Actual keg stock (mL)')).toBeHidden();
  await preview.click();
  await expect(page.getByText('Inventory preview temporarily unavailable',{exact:true})).toBeVisible();
  await expect(preview).toBeEnabled();
  await expect(editor.getByLabel('Actual keg stock (mL)')).toBeHidden();
  await preview.click();
  await expect(editor.getByText(/Current calculated stock:/)).toContainText('Mappings: 1 · Active batches: 1');
  await expect(editor.getByLabel('Actual keg stock (mL)')).toBeEnabled();
  await editor.getByLabel('Actual keg stock (mL)').fill('19558');
  await editor.getByLabel('Actual packaged stock (mL)').fill('0');
  await editor.getByLabel('Reconciliation reason').fill('Verified physical stock');
  await editor.getByLabel('Confirm physical counts').check();
  await preview.click();
  await expect(editor.getByLabel('Confirm physical counts')).not.toBeChecked();
  await editor.getByLabel('Confirm physical counts').check();
  await editor.getByRole('button',{name:'Save beer',exact:true}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  expect(saves).toBe(1);
  expect(previews).toBe(3);
  await editor.locator('summary').click();
  await expect(editor.getByLabel('Can inventory method',{exact:true})).toHaveValue('on_demand');
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/beer-reconciliation-coverage.json',JSON.stringify(coverage));
});
