import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
test('channel demand is visible without separate stock balances',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.route('**/api/forecasts',route=>route.fulfill({json:{as_of:'2025-05-01',unmapped_variants:[],forecasts:[{name:'Test IPA',stock_type:'draft',status:'missing_count',stock_ml:null,forecast:null,channel_forecasts:{draft:{forecast:{daily_ml:1000}},distribution:{forecast:null,status:'insufficient_history'},can:{forecast:null,status:'no_observed_sales'}}}]}}));
  await page.goto('/');
  await openView(page,'Forecasts');
  await expect(page.getByText('Taproom draft: 1.00 L / day')).toBeVisible();
  await expect(page.getByText('Distribution kegs: insufficient history')).toBeVisible();
  await expect(page.getByText('Packaged cans: no observed sales')).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/channel-forecasts.json',JSON.stringify(coverage));
});

test('distribution demand setting saves and reloads',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let enabled=true;
  await page.route('**/api/forecasts',route=>route.fulfill({json:{settings:{include_keg_distribution:enabled},as_of:'2025-05-01',unmapped_variants:[],forecasts:[]}}));
  await page.route('**/api/forecast/settings',route=>{
    expect(route.request().method()).toBe('PUT');
    enabled=route.request().postDataJSON().include_keg_distribution;
    return route.fulfill({json:{include_keg_distribution:enabled}});
  });
  await page.goto('/');
  await openView(page,'Forecasts');
  const toggle=page.getByRole('checkbox',{name:'Include external keg distribution in stock demand'});
  await expect(toggle).toBeChecked();
  await toggle.uncheck();
  await page.getByRole('button',{name:'Save forecast settings'}).click();
  await expect(page.getByRole('status')).toHaveText('Saved.');
  await expect(toggle).not.toBeChecked();
  await page.reload();
  await openView(page,'Forecasts');
  await expect(toggle).not.toBeChecked();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/distribution-setting.json',JSON.stringify(coverage));
});

test('daily depletion displays conditional arrivals and first stockout',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const point={date:'2026-12-06',opening_ml:2000,arrival_ml:0,demand_ml:2000,closing_ml:0,stockout:true};
  await page.route('**/api/forecasts',route=>route.fulfill({json:{as_of:'2026-12-06',unmapped_variants:[],forecasts:[{
    name:'Test IPA',stock_type:'draft',status:'brew_now',stock_ml:2000,forecast:{daily_ml:2000},
    stockout_date:'2026-12-06',depletion_trajectory:[point],conditional_trajectory:[{...point,arrival_ml:4000,closing_ml:4000,stockout:false}]
  }]}}));
  await page.goto('/');
  await openView(page,'Forecasts');
  const card=page.locator('article.forecast-card');
  await expect(card.getByText('First stockout: 2026-12-06',{exact:false})).toBeVisible();
  await expect(card.getByText('Conditional arrival: 2026-12-06 · 4.00 L',{exact:true})).toBeVisible();
  await card.getByText('Chart data table',{exact:true}).click();
  const baseline=card.locator('section').filter({has:page.getByRole('heading',{name:'Without scheduled supply',exact:true})}).filter({has:page.getByRole('table')}).last();
  await expect(baseline.getByRole('cell',{name:'0.00',exact:true})).toBeVisible();
  const conditional=card.locator('section').filter({has:page.getByRole('heading',{name:'With scheduled supply',exact:true})}).filter({has:page.getByRole('table')}).last();
  await expect(conditional.getByRole('cell',{name:'4.00',exact:true})).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/depletion-trajectory.json',JSON.stringify(coverage));
});
