import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('shared release dialog is styled under CSP and opens once per upgrade',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.addInitScript(()=>{
    if(!sessionStorage.getItem('wn-test-initialized')){
      localStorage.setItem('brewforecast.seenVersion','1.0.0');
      sessionStorage.setItem('wn-test-initialized','1');
    }
  });
  await page.route('**/changelog.json',route=>route.fulfill({json:{
    current:'1.1.0',repository:'dwightmulcahy/BrewForecast',
    releases:[{version:'1.1.0',date:'2026-12-06',sections:[
      {type:'feature',title:'Features',items:[{text:'Local timestamps (#105)'}]}
    ]}]
  }}));
  await page.goto('/');
  const dialog=page.locator('#wn-dlg');
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#wn-title')).toHaveText("What's new since v1.0.0");
  await expect(dialog.getByRole('link',{name:'#105'})).toHaveAttribute('href','https://github.com/dwightmulcahy/BrewForecast/pull/105');
  await expect(page.locator('link#wn-style')).toHaveAttribute('href','./whats-new.css');
  await expect(dialog).toHaveCSS('position','fixed');
  await expect(dialog).toHaveCSS('border-radius','12px');
  await dialog.getByRole('button',{name:'Got it'}).click();
  await expect(dialog).not.toBeVisible();
  await Promise.all([page.waitForResponse(r=>r.url().endsWith('/changelog.json')),page.reload()]);
  await expect.poll(()=>page.evaluate(()=>localStorage.getItem('brewforecast.seenVersion'))).toBe('1.1.0');
  await expect(dialog).not.toBeVisible();
  await page.locator('#buildVersion').click();
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('#wn-title')).toHaveText("What's new");
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await expect(dialog).not.toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/shared-whats-new.json',JSON.stringify(coverage));
});
