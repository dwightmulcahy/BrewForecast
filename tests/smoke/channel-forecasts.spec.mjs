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
