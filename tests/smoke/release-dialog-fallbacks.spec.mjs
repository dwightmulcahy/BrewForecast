import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('release dialog supports nonmodal fallback and absent release metadata',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.addInitScript(()=>{
    Object.defineProperty(HTMLDialogElement.prototype,'showModal',{configurable:true,value:undefined});
    localStorage.setItem('whatsNew.seenVersion','1.0.0');
  });
  let mode='missing';
  await page.route('**/coverage-release-fallbacks',route=>route.fulfill({
    contentType:'text/html',
    body:'<!doctype html><html><head><script src="/whats-new.js" defer></script></head><body><button data-whats-new hidden>Notes</button></body></html>'
  }));
  await page.route('**/changelog.json',route=>route.fulfill({json:mode==='missing'?{current:'2.0.0',releases:null}:{
    current:'3.0.0',releases:[
      {version:null,sections:[{title:'Unknown',items:[{text:'Unknown version'}]}]},
      {version:'nonnumeric',sections:[{title:'Invalid',items:[{text:'Invalid version'}]}]},
      {version:'2.9'},
      {version:'3',sections:[{title:'Features',items:[{text:'New forecast'}]}]}
    ]
  }}));
  await page.goto('/coverage-release-fallbacks');
  const trigger=page.getByRole('button',{name:'Notes'});
  await expect(trigger).toBeVisible();
  await expect(page.locator('#wn-dlg')).toHaveCount(0);
  await trigger.click();
  const dlg=page.locator('#wn-dlg');
  await expect(dlg).toHaveAttribute('open','');
  await expect(dlg).toContainText('No release notes yet.');
  await dlg.getByRole('button',{name:'Close',exact:true}).click();
  await expect(dlg).not.toHaveAttribute('open','');
  mode='versions';
  await page.reload();
  await expect(dlg).toHaveAttribute('open','');
  await expect(dlg).toContainText('v2.9');
  await expect(dlg).toContainText('New forecast');
  await expect(dlg).not.toContainText('Unknown version');
  await expect(dlg).not.toContainText('Invalid version');
  await dlg.getByRole('button',{name:'Got it'}).click();
  await expect(dlg).not.toHaveAttribute('open','');
  // Execute the shipped script as inline code, where currentScript is null
  // during indirect evaluation. This is a supported initialization fallback.
  await page.evaluate(async()=>{
    const source=await (await fetch('/whats-new.js')).text();
    (0,eval)(source);
  });
  await expect.poll(()=>page.evaluate(()=>typeof window.WhatsNew.open)).toBe('function');
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/release-dialog-fallbacks.json',JSON.stringify(coverage));
});
