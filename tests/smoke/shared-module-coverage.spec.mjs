import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

async function save(page,name){
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/'+name+'.json',JSON.stringify(coverage));
}

test('build metadata and timestamp boundary values',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.route('**/coverage-metadata-host',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><html><head><title>Test metadata</title></head><body></body></html>'}));
  await page.route('**/api/about',route=>route.fulfill({json:{started_at:''}}));
  await page.goto('/coverage-metadata-host');
  const results=await page.evaluate(async()=>{
    const m=await import('/about.mjs');
    const {formatTimestamp:fmt}=await import('/timestamps.mjs');
    const read=value=>m.readBuildInfo({getElementById:()=>({textContent:value})});
    const result=[read('null'),read('{"version":12}'),read('{"version":"dev"}'),fmt(''),fmt(42),fmt('2026-12-08'),fmt('invalidT00:00Z')];
    const info=document.createElement('script');info.id='build-info';info.type='application/json';info.textContent='{"version":"dev","edition":"custom","commit":"abc"}';document.body.append(info);
    m.initVersionLabel(null,null);
    const dialog=await m.openAbout({version:'dev',edition:'custom',commit:'abc'});
    result.push(dialog.querySelectorAll('a').length,dialog.textContent.includes('abc'));
    dialog.querySelector('button').click();
    result.push(dialog.open);
    return result;
  });
  expect(results).toEqual([null,null,{version:'dev'},'Unavailable','42','2026-12-08','Unavailable',0,true,false]);
  await save(page,'metadata-boundaries');
});

test('release notes handle unavailable local storage and escaped markup',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.route('**/coverage-notes-host',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><html><head><script src="/whats-new.js" defer></script></head><body><button hidden data-whats-new>Notes</button></body></html>'}));
  await page.addInitScript(()=>{Object.defineProperty(Storage.prototype,'getItem',{value(){throw new Error('unavailable')}})});
  await page.route('**/changelog.json',route=>route.fulfill({json:{current:'2.0.0',releases:[{version:'2.0.0',sections:[{title:'Fixes',items:[{text:'<>&"\' (#12)'}]}],internal:1}]}}));
  await page.goto('/coverage-notes-host');
  await expect(page.getByRole('button',{name:'Notes'})).toBeVisible();
  await page.getByRole('button',{name:'Notes'}).click();
  const dialog=page.locator('#wn-dlg');
  await expect(dialog).toContainText('<>&"\' (#12)');
  await expect(dialog.locator('a')).toHaveCount(0);
  await dialog.getByRole('button',{name:'Close'}).click();
  await expect(dialog).toBeHidden();
  await save(page,'release-storage-failure');
});
