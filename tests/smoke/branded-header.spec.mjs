import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('branded header exposes grouped navigation and About on desktop and mobile',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.goto('/');
  const header=page.locator('.topbar');
  const nav=header.getByRole('navigation',{name:'Brewery operations'});
  await expect(header.locator('.brand img')).toHaveAttribute('src','./favicon.svg');
  await expect(header.getByRole('heading',{name:'BrewForecast'})).toBeVisible();
  await expect(page.locator('link[rel="icon"]')).toHaveAttribute('href','./favicon.svg');
  await expect(nav.locator('details.active')).toHaveCount(0);
  await expect(nav.locator('summary')).toHaveCount(3);
  await expect(nav.getByRole('button',{name:'Production',exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{name:'Brewery overview',exact:true})).toBeVisible();
  await expect(nav.getByRole('button',{name:'Dashboard',exact:true})).toHaveAttribute('aria-pressed','true');
  for(const [label,names] of [
    ['Beers & Inventory',['Inventory','Forecasts']],
    ['Analytics',['Historical sales']],
    ['Settings',['Settings home','Brewery equipment','Beers','POS mappings','POS monitor','Historical import','Logs']]
  ]){
    const group=nav.locator('details').filter({has:page.locator('summary').filter({hasText:new RegExp('^'+label+'$')})});
    await group.locator('summary').click();
    for(const name of names) await expect(group.getByRole('button',{name,exact:true})).toBeVisible();
    await group.locator('summary').press('Escape');
    await expect(group).not.toHaveAttribute('open','');
  }
  await nav.getByRole('button',{name:'Production',exact:true}).focus();
  await nav.getByRole('button',{name:'Production',exact:true}).press('Enter');
  await expect(page.getByRole('heading',{name:'Production scheduling',exact:true})).toBeFocused();
  await expect(nav.getByRole('button',{name:'Production',exact:true})).toHaveAttribute('aria-pressed','true');
  await nav.getByText('Beers & Inventory',{exact:true}).click();
  await nav.getByRole('button',{name:'Forecasts',exact:true}).click();
  await expect(nav.locator('details.active summary')).toHaveText('Beers & Inventory');
  await nav.getByRole('button',{name:'Refresh',exact:true}).click();
  await expect(nav.locator('details.active summary')).toHaveText('Beers & Inventory');
  await header.getByRole('button',{name:'About: show build details'}).click();
  const dialog=page.getByRole('dialog',{name:'About BrewForecast'});
  await expect(dialog).toBeVisible();
  await expect(dialog.locator('.about-brand img')).toBeVisible();
  await expect(dialog.getByText('Version',{exact:true})).toBeVisible();
  await dialog.getByRole('button',{name:'Close',exact:true}).click();
  await expect(dialog).not.toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await expect(nav).toBeVisible();
  await nav.getByText('Settings',{exact:true}).click();
  await expect(nav.getByRole('button',{name:'Beers',exact:true})).toBeVisible();
  await nav.getByRole('button',{name:'Settings home',exact:true}).focus();
  await nav.getByRole('button',{name:'Settings home',exact:true}).press('Enter');
  await expect(page.getByRole('heading',{name:'Brewery settings',exact:true})).toBeFocused();
  for(const label of ['Beer configuration','Product mappings','POS synchronization','Historical sales import','Operational logs'])
    await expect(page.getByRole('button',{name:'Open '+label,exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Open Brewery equipment',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Brewery equipment',exact:true})).toBeVisible();
  const add=page.locator('form').first();
  await add.getByLabel('Equipment name').fill('Responsive test FV '+Date.now());
  await add.getByLabel('Capacity (US bbl)').fill('7.5');
  await add.getByRole('button',{name:'Add equipment',exact:true}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  const vessel=page.locator('details').filter({hasText:'Responsive test FV'}).last();
  await vessel.locator('summary').click();
  await vessel.getByLabel('Active',{exact:true}).uncheck();
  await vessel.getByRole('button',{name:'Save equipment'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await nav.getByText('Settings',{exact:true}).click();
  await nav.getByRole('button',{name:'Settings home',exact:true}).click();
  await page.getByRole('button',{name:'Open Beer configuration',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Beer configuration',exact:true})).toBeVisible();
  await expect(nav.locator('details.active summary')).toHaveText('Settings');
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth)).toBeTruthy();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/branded-header.json',JSON.stringify(coverage));
});
