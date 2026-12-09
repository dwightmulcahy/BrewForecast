import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

async function save(page,name){
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/'+name+'.json',JSON.stringify(coverage));
}

test('About handles release metadata, unavailable start time, clipboard rejection and release dialog navigation',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.route('**/coverage-about-release',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><html><head><title>Test release</title></head><body></body></html>'}));
  await page.route('**/api/about',route=>route.fulfill({status:503,body:'unavailable'}));
  await page.goto('/coverage-about-release');
  await page.evaluate(async()=>{
    const m=await import('/about.mjs');
    const info=document.createElement('script');
    info.id='build-info';info.type='application/json';
    info.textContent=JSON.stringify({version:'dev',commit:'abc123'});
    document.body.append(info);
    const button=document.createElement('button');document.body.append(button);
    m.initVersionLabel(button,null);
    Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw new Error('permission denied')}}});
    window.WhatsNew={open(){document.body.dataset.notesOpened='yes'}};
    await m.openAbout({version:'2.1.0',commit:'abc123',edition:'web',repository:'https://github.com/example/example'});
  });
  await expect(page.getByRole('button',{name:"Version dev abc123: what's new"})).toBeVisible();
  const dialog=page.locator('dialog.about');
  await expect(dialog).toContainText('v2.1.0');
  await expect(dialog.getByRole('link',{name:'abc123'})).toHaveAttribute('href','https://github.com/example/example/commit/abc123');
  await expect(dialog.getByRole('link',{name:'Release notes'})).toHaveAttribute('href','https://github.com/example/example/releases/tag/v2.1.0');
  await expect(dialog.getByText('Server up since')).toHaveCount(0);
  await dialog.getByRole('button',{name:'Copy details'}).click();
  await expect(dialog.getByRole('status')).toContainText("Couldn't copy");
  await dialog.getByRole('button',{name:"What's new"}).click();
  await expect(dialog).toHaveCount(0);
  await expect(page.locator('body')).toHaveAttribute('data-notes-opened','yes');
  await page.route('**/api/about',route=>route.fulfill({json:{}}));
  await page.evaluate(async()=>{const m=await import('/about.mjs');await m.openAbout({version:'dev',edition:'offline'});});
  await expect(page.locator('dialog.about').getByText('Server up since')).toHaveCount(0);
  await page.locator('dialog.about').getByRole('button',{name:'Close'}).click();
  await save(page,'about-release-fallbacks');
});

test('release notes handle sparse version data, keyboard Space, backdrop and missing sections',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.route('**/coverage-notes-sparse',route=>route.fulfill({contentType:'text/html',body:'<!doctype html><html><head><script src="/whats-new.js" defer></script></head><body><span role="button" tabindex="0" data-whats-new hidden>Notes</span></body></html>'}));
  await page.addInitScript(()=>localStorage.setItem('whatsNew.seenVersion','v1'));
  await page.route('**/changelog.json',route=>route.fulfill({json:{current:'2.0.0',releases:[
    {version:'1.1'}, {version:'2.0.0',internal:1,sections:[{title:'Changes',items:[{text:null}]}]}
  ]}}));
  await page.goto('/coverage-notes-sparse');
  const dialog=page.locator('#wn-dlg');
  await expect(dialog).toBeVisible();
  await expect(dialog).toContainText('internal changes only');
  await expect(dialog).toContainText('+ 1 internal change (build, tests, docs)');
  await dialog.evaluate(d=>d.dispatchEvent(new MouseEvent('click',{bubbles:true})));
  await expect(dialog).toBeHidden();
  const trigger=page.getByRole('button',{name:'Notes'});
  await trigger.focus();await trigger.press('Space');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('button',{name:'Got it'}).click();
  await expect(dialog).toBeHidden();
  await save(page,'notes-sparse-versions');
});
