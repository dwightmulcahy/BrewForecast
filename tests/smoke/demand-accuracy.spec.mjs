import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';
import {openView} from './navigation.mjs';

test('per-pool accuracy loads on demand and explains uncertainty',async({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const base={stock_type:'draft',stock_ml:12000,status:'scheduled',forecast:null,provisional:false};
  const forecasts=[{...base,beer_id:1,name:'IPA',configured_safety_stock:{safety_stock_ml:1000,reorder_point_ml:3000}},{...base,beer_id:2,name:'Lager'}];
  let calls=0;
  const known={evaluation_windows:12,preferred_model:'recent_daily_rate',
    models:{recent_daily_rate:{mae_ml:100,rmse_ml:200,wape_pct:10,bias_ml:0},weighted:{mae_ml:200,rmse_ml:300,wape_pct:null,bias_ml:100}},
    uncertainty:{scenarios:{p10_ml:900,p50_ml:1000,p90_ml:1500},coverage_windows:2,observed_interval_coverage_pct:50,stock_pressure_pct:20},
    windows:[{origin:'2026-10-01',end_exclusive:'2026-10-31',actual_ml:1000,predictions_ml:{recent_daily_rate:900,weighted:1200}}]};
  const unknown={evaluation_windows:0,models:null,uncertainty:{scenarios:null},windows:[]};
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/forecasts'))return route.fulfill({json:{as_of:'2026-12-19',forecasts,unmapped_variants:[]}});
    if(path.endsWith('/forecast/backtests')){
      calls++;
      if(calls===1)return route.fulfill({status:503,json:{detail:'Backtests unavailable'}});
      if(calls===3)return route.fulfill({json:{forecasts:[]}});
      return route.fulfill({json:{as_of:'2026-12-19',stale_sales:true,forecasts:[
        {beer_id:1,stock_type:'draft',provisional:false,horizons:{30:known,7:unknown}},
        {beer_id:2,stock_type:'draft',provisional:true,horizons:{30:unknown,7:unknown}},
        {beer_id:3,stock_type:'can',provisional:false,horizons:{30:unknown,7:unknown}}]}});
    }
    if(path.endsWith('/inventory'))return route.fulfill({json:{stocks:[]}});
    if(path.endsWith('/batches'))return route.fulfill({json:[]});
    if(path.endsWith('/unified'))return route.fulfill({json:{rows:[]}});
    return route.fulfill({json:{state:'unavailable',jobs:{}}});
  });
  await page.goto('/');
  await openView(page,'Forecasts');
  await expect(page.getByText('Configured safety stock (advisory): 1.00 L',{exact:true})).toBeVisible();
  expect(calls).toBe(0);
  await page.getByText('Per-beer forecast accuracy',{exact:true}).click();
  const load=page.getByRole('button',{name:'Load / refresh demand accuracy'});
  await load.click();
  await expect(page.getByText('Backtests unavailable',{exact:true})).toBeVisible();
  await load.click();
  await expect(page.getByText('Qualified baseline demand scenarios',{exact:true})).toBeVisible();
  await expect(page.getByText('Observed interval coverage: 50.0% across 2 held-out windows.',{exact:true})).toBeVisible();
  await expect(page.getByText('Empirical stock pressure without incoming supply: 20.0%. Not a calibrated stockout probability.',{exact:true})).toBeVisible();
  await expect(page.getByText('As of 2026-12-19 · POS data stale',{exact:true})).toBeVisible();
  await page.getByText('Historical window drilldown (1)',{exact:true}).click();
  await expect(page.getByRole('cell',{name:'2026-10-01',exact:true})).toBeVisible();
  await page.getByLabel('Accuracy horizon').selectOption('7');
  await expect(page.getByText('Insufficient comparable residual history for demand scenarios.',{exact:true})).toBeVisible();
  await page.getByLabel('Accuracy horizon').selectOption('30');
  await page.getByLabel('Accuracy beer / pool').selectOption('1');
  await expect(page.getByText('Data provisional: sales or mappings incomplete.',{exact:true})).toBeVisible();
  await page.getByLabel('Accuracy beer / pool').selectOption('2');
  await expect(page.getByText('Insufficient comparable history for model evaluation.',{exact:true})).toBeVisible();
  await load.click();
  await expect(page.getByText('No eligible beer pools.',{exact:true})).toBeVisible();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/demand-accuracy.json',JSON.stringify(await page.coverage.stopJSCoverage()));
});
