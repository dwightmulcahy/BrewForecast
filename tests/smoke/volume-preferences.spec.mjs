import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

async function mockHistory(page){
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[
      {month:'2025-01-01',source:'csv',status:'complete',taproom_ml:117348,distribution_keg_ml:0,distribution_can_ml:0,total_ml:117348}
    ],last_successful_sync:null,invalid_receipts:0}});
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
}
async function save(page,name){
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/'+name+'.json',JSON.stringify(coverage));
}
test('volume units convert historical totals and persist across reloads',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await mockHistory(page);
  await page.goto('/#historical-overview');
  const units=page.getByLabel('Volume display units');
  const total=page.locator('.analytics-kpi').filter({has:page.getByRole('heading',{name:'2025 observed sales',exact:true})}).locator('strong');
  await expect(units).toHaveValue('l');
  await expect(total).toHaveText('117.35 L');
  await units.selectOption('bbl');
  await expect(total).toHaveText('1.00 bbl');
  expect(await page.evaluate(()=>localStorage.getItem('brewforecast.volumeUnit'))).toBe('bbl');
  await page.reload();
  await expect(units).toHaveValue('bbl');
  await expect(total).toHaveText('1.00 bbl');
  await units.selectOption('sixtel');
  await expect(total).toHaveText('6.00 sixtels');
  await page.reload();
  await expect(units).toHaveValue('sixtel');
  await expect(total).toHaveText('6.00 sixtels');
  await units.selectOption('l');
  await expect(total).toHaveText('117.35 L');
  await page.evaluate(()=>localStorage.setItem('brewforecast.volumeUnit','invalid'));
  await page.reload();
  await expect(units).toHaveValue('l');
  await expect(total).toHaveText('117.35 L');
  await save(page,'volume-preferences');
});

test('theme and volume selectors remain usable when preference storage is denied',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await mockHistory(page);
  await page.addInitScript(()=>{
    const get=Storage.prototype.getItem,set=Storage.prototype.setItem;
    const denied=key=>['brewforecast.theme','brewforecast.volumeUnit'].includes(key);
    Storage.prototype.getItem=function(key){if(denied(key))throw new DOMException('Storage denied','SecurityError');return get.call(this,key);};
    Storage.prototype.setItem=function(key,value){if(denied(key))throw new DOMException('Storage denied','SecurityError');return set.call(this,key,value);};
  });
  await page.goto('/#historical-overview');
  const units=page.getByLabel('Volume display units');
  const theme=page.getByLabel('Color theme');
  const total=page.locator('.analytics-kpi').filter({has:page.getByRole('heading',{name:'2025 observed sales',exact:true})}).locator('strong');
  await expect(theme).toHaveValue('system');
  await expect(units).toHaveValue('l');
  await theme.selectOption('dark');
  await expect(page.locator('html')).toHaveAttribute('data-theme','dark');
  await units.selectOption('sixtel');
  await expect(total).toHaveText('6.00 sixtels');
  await page.reload();
  await expect(theme).toHaveValue('system');
  await expect(units).toHaveValue('l');
  await expect(total).toHaveText('117.35 L');
  await save(page,'preference-storage-denied');
});
