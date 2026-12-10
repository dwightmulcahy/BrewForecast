import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('forecast demand settings preserve channel estimates and display model-specific guidance',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let includeDistribution=true,updates=0;
  const base={stock_type:'draft',stock_ml:20000,keg_ml:19558,can_ml:355,status:'scheduled',provisional:false,
    depletion_trajectory:[],conditional_trajectory:[],historical_demand:[],brew_date:'2026-12-20'};
  const rows=[
    {...base,beer_id:1,name:'Annual IPA',supply_type:'house_brewed',forecast:{daily_ml:100,method:'annual_seasonal'},channel_forecasts:{distribution:{forecast:{daily_ml:50}}}},
    {...base,beer_id:2,name:'Purchased lager',supply_type:'purchased',forecast:{daily_ml:100,method:'weekday'},with_scheduled_supply:{stockout_date:'2027-01-01',brew_date:'2026-12-25'}},
    {...base,beer_id:3,name:'New beer',supply_type:'house_brewed',forecast:null}
  ];
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/forecast/settings')){
      expect(route.request().method()).toBe('PUT');
      expect(route.request().postDataJSON()).toEqual({include_keg_distribution:false});
      includeDistribution=false;updates++;
      return route.fulfill({json:{include_keg_distribution:false}});
    }
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-12-10',forecasts:rows,unmapped_variants:[],invalid_receipt_count:0,settings:{include_keg_distribution:includeDistribution}}});
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    return route.fulfill({json:{state:'unavailable',jobs:{}}});
  });
  await page.goto('/');
  await openView(page,'Forecasts');
  const card=name=>page.locator('.forecast-card').filter({has:page.getByRole('heading',{name,exact:true})});
  await expect(card('Annual IPA · draft')).toContainText('Annual seasonal pattern (calendar-month projection)');
  await expect(card('Purchased lager · draft')).toContainText('Weekday pattern (day-by-day stock projection)');
  await expect(card('Purchased lager · draft')).toContainText('Conditional order date: 2026-12-25');
  await expect(card('New beer · draft')).toContainText('Insufficient history');
  const aggregate=page.locator('section.editor').filter({has:page.getByRole('heading',{name:'Brewery-wide forecast',exact:true})});
  await expect(aggregate.getByRole('row').filter({has:page.getByRole('cell',{name:'New beer · draft',exact:true})})).toContainText('Insufficient history');
  const toggle=page.getByLabel('Include external keg distribution in stock demand');
  await expect(toggle).toBeChecked();
  await toggle.uncheck();
  await page.getByRole('button',{name:'Save forecast settings',exact:true}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await expect(toggle).not.toBeChecked();
  await expect(card('Annual IPA · draft')).toContainText('Distribution kegs: 0.05 L / day');
  expect(updates).toBe(1);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/forecast-demand-settings-models.json',JSON.stringify(coverage));
});
