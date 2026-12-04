import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('metadata and release notes edge cases', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let mode='release';
  await page.route('**/',async route=>{
    if(route.request().resourceType()!=='document') return route.continue();
    const response=await route.fetch();
    let html=await response.text();
    const info={version:'1.2.0',commit:'abcdef0',edition:'offline',repository:'https://github.com/dwightmulcahy/BrewForecast',builtAt:'invalid'};
    html=html.replace(/(<script type="application\/json" id="build-info">)[\s\S]*?(<\/script>)/,
      (_,a,b)=>a+(mode==='invalid'?'invalid':JSON.stringify(info))+b);
    if(mode==='release') html=html.replace('data-src="changelog.json" data-key="brewforecast.seenVersion"','data-css="whats-new.css"');
    await route.fulfill({response,body:html});
  });
  await page.route('**/api/about',route=>route.abort());
  await page.route('**/changelog.json',route=>route.fulfill({json:{current:'v1.2.0',repository:'dwightmulcahy/BrewForecast',releases:[
    {version:'1.2.0',sections:[{title:'Features',items:[{text:'New <forecast> (#21)'}]}]},
    {version:'1.1.0',sections:[],internal:2}
  ]}}));
  await page.goto('/');
  await page.getByRole('button',{name:/show build details/}).click();
  const dialog=page.getByRole('dialog');
  await expect(dialog.getByRole('link',{name:'Release notes'})).toBeVisible();
  await expect(dialog.getByRole('link',{name:'abcdef0'})).toBeVisible();
  await expect(dialog).toContainText('Offline');
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await page.getByRole('button',{name:/what's new/}).click();
  await expect(page.locator('#wn-dlg')).toContainText('New <forecast>');
  await expect(page.locator('#wn-style')).toHaveAttribute('rel','stylesheet');
  await page.locator('#wn-dlg').getByRole('button',{name:'Got it'}).click();
  await page.evaluate(()=>window.WhatsNew.open());
  await expect(page.locator('#wn-dlg')).toBeVisible();
  await page.locator('#wn-dlg').getByRole('button',{name:'Got it'}).click();
  mode='invalid';
  await page.reload();
  await expect(page.locator('body')).toHaveAttribute('data-ready','true');
  const checks=await page.evaluate(async()=>{
    const m=await import('/about.mjs');
    const invalid=m.readBuildInfo({getElementById:()=>({textContent:'bad'})});
    const missing=m.readBuildInfo({getElementById:()=>null});
    const dev=m.buildLabel({version:'dev'});
    const dlg=await m.openAbout({version:'dev',edition:'custom',repository:'https://github.com/dwightmulcahy/BrewForecast'},'Test');
    const recent=Boolean(dlg.querySelector('a[href$="/commits"]'));
    dlg.close();
    return {invalid,missing,dev,recent};
  });
  expect(checks).toEqual({invalid:null,missing:null,dev:'dev',recent:true});
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/edges.json',JSON.stringify(coverage));
});
