import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
test('channel demand is visible without separate stock balances',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.route('**/api/forecasts',route=>route.fulfill({json:{as_of:'2025-05-01',unmapped_variants:[],forecasts:[{name:'Test IPA',stock_type:'draft',status:'missing_count',stock_ml:null,forecast:null,channel_forecasts:{draft:{forecast:{daily_ml:1000}},distribution:{forecast:null,status:'insufficient_history'},can:{forecast:null,status:'no_observed_sales'}}}]}}));
  await page.goto('/');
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
  const toggle=page.getByRole('checkbox',{name:'Include external keg distribution in stock demand'});
  await expect(toggle).toBeChecked();
  await toggle.uncheck();
  await page.getByRole('button',{name:'Save forecast settings'}).click();
  await expect(page.getByRole('status')).toHaveText('Saved.');
  await expect(toggle).not.toBeChecked();
  await page.reload();
  await expect(toggle).not.toBeChecked();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/distribution-setting.json',JSON.stringify(coverage));
});
