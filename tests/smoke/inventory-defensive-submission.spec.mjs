import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('inventory submission rejects missing beer and quantity before contacting the API',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let writes=0;
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(route.request().method()!=='GET'){writes++;return route.fulfill({json:{}});}
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[],unmapped_variants:[]}});
    if(path.endsWith('/beers'))return route.fulfill({json:[{id:1,name:'IPA',active:true,keg_ml:19558,can_ml:355}]});
    if(path.endsWith('/events')||path.endsWith('/packaging')||path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    return route.fulfill({json:{forecasts:[],unmapped_variants:[],invalid_receipt_count:0}});
  });
  await page.goto('/');
  await openView(page,'Inventory');
  const editor=page.locator('form').filter({has:page.getByRole('heading',{name:'Record inventory event',exact:true})});
  const beer=editor.getByLabel('Beer',{exact:true});
  await beer.evaluate(node=>{node.selectedIndex=-1;});
  await editor.dispatchEvent('submit');
  await expect(page.getByText('Add a beer first.',{exact:true})).toBeVisible();
  await beer.selectOption('1');
  await editor.getByLabel('Quantity',{exact:true}).fill('');
  await editor.dispatchEvent('submit');
  await expect(page.getByText('Enter a valid quantity.',{exact:true})).toBeVisible();
  expect(writes).toBe(0);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/inventory-defensive-submission.json',JSON.stringify(coverage));
});
