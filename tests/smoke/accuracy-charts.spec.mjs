import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
test('accuracy charts show aligned actuals predictions and errors',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const unavailable={models:null,series:[]};
  const profile={factors:null,years:[],status:'insufficient_history'};
  const models={recent_daily_rate:{observations:3,mae_ml:1000,bias_ml:0,wape_pct:10},historical_seasonal:{observations:3,mae_ml:500,bias_ml:500,wape_pct:null}};
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/unified')) return route.fulfill({json:{rows:[{month:'2025-01-01',source:'csv',status:'complete',taproom_ml:10000,distribution_keg_ml:0,distribution_can_ml:0,total_ml:10000}]}});
    if(path.endsWith('/seasonality')) return route.fulfill({json:{profiles:{taproom:profile,distribution_keg:profile,distribution_can:profile}}});
    if(path.endsWith('/backtest')) return route.fulfill({json:{profiles:{taproom:{models,preferred_model:'historical_seasonal',series:[{month:'2025-01-01',actual_ml:10000,recent_daily_rate_ml:9000,historical_seasonal_ml:10500}]},distribution_keg:unavailable,distribution_can:{models,preferred_model:'historical_seasonal',series:[]}}}});
    return route.fulfill({json:{as_of:'2026-12-06',forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'Historical sales');
  await page.getByRole('tab',{name:'Forecast Accuracy'}).click();
  await page.getByText('Actual versus predicted monthly sales',{exact:true}).click();
  await expect(page.getByText('Actual: 10.00 L',{exact:true})).toBeVisible();
  await expect(page.getByText('Absolute error: 0.50 L',{exact:true})).toBeVisible();
  await expect(page.getByRole('meter',{name:'2025-01-01 Recent daily rate error'})).toHaveAttribute('value','1000');
  await expect(page.getByText('Aligned prediction series unavailable.')).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/accuracy-charts.json',JSON.stringify(coverage));
});
