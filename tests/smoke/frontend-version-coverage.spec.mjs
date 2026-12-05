import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('release metadata, upgrade notice and keyboard access', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.addInitScript(()=>localStorage.setItem('brewforecast.seenVersion','1.0.0'));
  await page.route('**/changelog.json', route=>route.fulfill({json:{
    current:'1.2.0',repository:'dwightmulcahy/BrewForecast',releases:[
      {version:'1.2.0',date:'2026-12-04',sections:[{type:'feature',title:'Features',items:[{text:'New forecast (#21)'}]}],internal:1},
      {version:'1.1.0',sections:[],internal:2},
    ]
  }}));
  await page.route('**/api/about',route=>route.fulfill({json:{started_at:'2026-12-04T00:00:00Z'}}));
  await page.route('**/',async route=>{
    if (route.request().resourceType() !== 'document') return route.continue();
    const response=await route.fetch();
    const html=(await response.text()).replace(/(<script type="application\/json" id="build-info">)[\s\S]*?(<\/script>)/,
      (_,a,b)=>a+JSON.stringify({version:'1.2.0',commit:'abcdef0',edition:'web',repository:'https://github.com/dwightmulcahy/BrewForecast',builtAt:'2026-12-04T00:00:00Z'})+b);
    await route.fulfill({response,body:html});
  });
  await page.goto('/');
  const notes=page.locator('#wn-dlg');
  await expect(notes).toContainText("What's new since v1.0.0");
  await expect(notes).toContainText('Also v1.1.0');
  await expect(notes.getByRole('link',{name:'#21'})).toBeVisible();
  await notes.getByRole('button',{name:'Got it'}).click();
  await page.evaluate(()=>{
    const trigger=document.createElement('span');
    trigger.tabIndex=0; trigger.setAttribute('role','button');
    trigger.setAttribute('data-whats-new',''); trigger.textContent='Keyboard release notes';
    document.body.append(trigger);
  });
  await page.getByRole('button',{name:'Keyboard release notes'}).focus();
  await page.keyboard.press('Enter');
  await expect(notes).toBeVisible();
  await notes.getByRole('button',{name:'Got it'}).click();
  await page.evaluate(()=>window.WhatsNew.open());
  await expect(notes).toBeVisible();
  await notes.getByRole('button',{name:'Got it'}).click();
  await page.getByRole('button',{name:/show build details/}).click();
  const about=page.getByRole('dialog');
  await expect(about.getByRole('link',{name:'Release notes'})).toHaveAttribute('href','https://github.com/dwightmulcahy/BrewForecast/releases/tag/v1.2.0');
  await expect(about.getByRole('link',{name:'abcdef0'})).toBeVisible();
  await page.evaluate(()=>Object.defineProperty(navigator,'clipboard',{configurable:true,value:{writeText:async()=>{throw new Error('denied');}}}));
  await about.getByRole('button',{name:'Copy details'}).click();
  await expect(about.getByRole('status')).toContainText("Couldn't copy");
  await about.getByRole('button',{name:'Close',exact:true}).click();
  await page.unroute('**/changelog.json');
  await page.route('**/changelog.json',route=>route.fulfill({status:404,body:''}));
  await page.reload();
  await page.getByRole('button',{name:/what's new/}).click();
  await expect(notes).toContainText("Release notes aren't included");
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/version.json',JSON.stringify(coverage));
});
