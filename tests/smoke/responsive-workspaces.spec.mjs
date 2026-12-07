import {test,expect} from '@playwright/test';
import {openView} from './navigation.mjs';
import {mkdir,writeFile} from 'node:fs/promises';

test('primary workspaces fit phone, tablet and desktop in both themes',async({page})=>{
  test.setTimeout(120000);
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.goto('/');
  const nav=page.getByRole('navigation',{name:'Brewery operations'});
  const views=[['Overview','Brewery overview'],['Inventory','Inventory'],['Forecasts','Demand forecasts'],['Production','Production scheduling'],['Historical sales',null],['Settings home','Brewery settings']];
  for(const [width,height] of [[320,568],[390,844],[768,1024],[1024,768],[1440,900]]){
    await page.setViewportSize({width,height});
    for(const theme of ['light','dark']){
      await page.getByLabel('Color theme').selectOption(theme);
      for(const [view,heading] of views){
        if(view==='Settings home'){
          await nav.getByText('Settings',{exact:true}).click();
          await nav.getByRole('button',{name:view,exact:true}).click();
        }else await openView(page,view);
        if(heading) await expect(page.getByRole('heading',{name:heading,exact:true})).toBeVisible();
        else await expect(page.getByRole('tablist')).toBeVisible();
        const size=await page.evaluate(()=>({viewport:innerWidth,document:document.documentElement.scrollWidth}));
        expect(size.document,`${view} at ${width}px (${theme})`).toBeLessThanOrEqual(size.viewport);
      }
    }
  }
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/responsive-workspaces.json',JSON.stringify(coverage));
});
