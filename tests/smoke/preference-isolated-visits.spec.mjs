import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

async function mockDashboard(page){
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-12-10',forecasts:[],unmapped_variants:[],invalid_receipt_count:0}});
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[{stock_type:'draft',volume_ml:117348}]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    return route.fulfill({json:{state:'unavailable',jobs:{}}});
  });
}
async function collect(page,name){
  const records=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/'+name+'.json',JSON.stringify(records));
}

test('saved volume preference applies on initial document load',async ({page})=>{
  await page.addInitScript(()=>localStorage.setItem('brewforecast.volumeUnit','bbl'));
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await mockDashboard(page);
  await page.goto('/');
  await expect(page.getByLabel('Volume display units')).toHaveValue('bbl');
  const draft=page.locator('.command-kpi').filter({has:page.getByRole('heading',{name:'Draft inventory',exact:true})});
  await expect(draft.locator('strong')).toHaveText('1.00 bbl');
  await collect(page,'preference-isolated-startup');
});

test('denied preference writes still update the live dashboard',async ({page})=>{
  await page.addInitScript(()=>{
    const original=Storage.prototype.setItem;
    Storage.prototype.setItem=function(key,value){
      if(key==='brewforecast.theme'||key==='brewforecast.volumeUnit')throw new DOMException('Storage denied','SecurityError');
      return original.call(this,key,value);
    };
  });
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await mockDashboard(page);
  await page.goto('/');
  const draft=page.locator('.command-kpi').filter({has:page.getByRole('heading',{name:'Draft inventory',exact:true})});
  await expect(draft.locator('strong')).toHaveText('117.35 L');
  await page.getByLabel('Color theme').selectOption('dark');
  await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
  await page.getByLabel('Volume display units').selectOption('sixtel');
  await expect(draft.locator('strong')).toHaveText('6.00 sixtels');
  expect(await page.evaluate(()=>localStorage.getItem('brewforecast.volumeUnit'))).toBeNull();
  await collect(page,'preference-isolated-denied');
});
