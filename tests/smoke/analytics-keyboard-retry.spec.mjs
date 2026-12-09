import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('historical analytics tabs support keyboard navigation and recover from failed lazy requests',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let attempts=0;
  const profile={factors:null,years:[],status:'insufficient_history'};
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[
      {month:'2025-01-01',source:'csv',status:'complete',taproom_ml:10000,distribution_keg_ml:0,distribution_can_ml:0,total_ml:10000}
    ],last_successful_sync:null,invalid_receipts:0}});
    if(path.endsWith('/seasonality')){
      attempts++;
      return attempts===1?route.fulfill({status:503,json:{detail:'Seasonality temporarily unavailable'}}):
        route.fulfill({json:{profiles:{taproom:profile,distribution_keg:profile,distribution_can:profile}}});
    }
    if(path.endsWith('/backtest'))return route.fulfill({json:{profiles:{taproom:{models:null},distribution_keg:{models:null},distribution_can:{models:null}}}});
    return route.fulfill({json:{forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/#historical-overview');
  const tabs=page.getByRole('tablist',{name:'Historical sales sections'});
  const overview=tabs.getByRole('tab',{name:'Overview',exact:true});
  const seasonality=tabs.getByRole('tab',{name:'Seasonality'});
  const verification=tabs.getByRole('tab',{name:'POS Verification'});
  const accuracy=tabs.getByRole('tab',{name:'Forecast Accuracy'});
  const panel=page.locator('#analytics-panel');
  await expect(overview).toHaveAttribute('aria-selected','true');
  await overview.focus();
  await overview.press('Shift');
  await expect(overview).toHaveAttribute('aria-selected','true');
  await overview.press('ArrowRight');
  await expect(seasonality).toBeFocused();
  await expect(panel).toContainText('Seasonality temporarily unavailable');
  await panel.getByRole('button',{name:'Retry'}).click();
  await expect(panel.getByRole('heading',{name:'Historical seasonal factors'})).toBeVisible();
  expect(attempts).toBe(2);
  await seasonality.focus();
  await seasonality.press('Home');
  await expect(overview).toBeFocused();
  await overview.press('ArrowLeft');
  await expect(verification).toBeFocused();
  await verification.press('ArrowLeft');
  await expect(accuracy).toBeFocused();
  await expect(panel.getByRole('heading',{name:'Historical forecast accuracy'})).toBeVisible();
  await accuracy.press('Home');
  await expect(overview).toBeFocused();
  await overview.press('End');
  await expect(verification).toBeFocused();
  await verification.press('ArrowRight');
  await expect(overview).toBeFocused();
  await overview.press('ArrowRight');
  await expect(panel.getByRole('heading',{name:'Historical seasonal factors'})).toBeVisible();
  expect(attempts).toBe(2);
  await expect(page).toHaveURL(/#historical-seasonality$/);
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/analytics-keyboard-retry.json',JSON.stringify(coverage));
});
