import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('forecast charts use selectable physical pools and real projection dates',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const points=Array.from({length:180},(_,i)=>({date:new Date(Date.UTC(2026,0,1+i)).toISOString().slice(0,10),
    opening_ml:40000-i*100,closing_ml:39900-i*100,arrival_ml:0,demand_ml:100}));
  const draft={beer_id:1,name:'Synthetic shared',stock_type:'draft',shared_keg_inventory:true,
    supply_type:'house_brewed',stock_ml:40000,keg_ml:19558,can_ml:355,status:'ok',
    forecast:{daily_ml:100,method:'rolling'},reorder_ml:3000,brew_date:'2026-04-01',
    depletion_trajectory:points,conditional_trajectory:points.map((p,i)=>({...p,arrival_ml:i===1?1000:0,closing_ml:p.closing_ml+(i>=1?1000:0)})),
    historical_demand:[{date:'2025-12-28',volume_ml:100},{date:'2025-12-30',volume_ml:200}],provisional:false};
  const cans={...draft,beer_id:2,name:'Synthetic purchased',stock_type:'can',shared_keg_inventory:false,supply_type:'purchased',stock_ml:10000,depletion_trajectory:points.map(p=>({...p,opening_ml:p.opening_ml-30000,closing_ml:Math.max(0,p.closing_ml-30000)})).slice(0,100)};
  const unknown={...draft,beer_id:3,name:'Synthetic unknown',stock_ml:null,forecast:null,depletion_trajectory:[],conditional_trajectory:[],historical_demand:[],provisional:true,status:'insufficient_history'};
  await page.route('**/api/forecasts',route=>route.fulfill({json:{as_of:'2026-01-01',forecasts:[draft,cans,unknown],unmapped_variants:[],invalid_receipt_count:0}}));
  await page.goto('/');
  await openView(page,'Forecasts');
  const overview=page.locator('section.editor').filter({has:page.getByRole('heading',{name:'Brewery-wide forecast',exact:true})});
  await expect(overview.getByText('Incomplete aggregate coverage:',{exact:false})).toBeVisible();
  await overview.getByLabel('Synthetic unknown · draft',{exact:true}).uncheck();
  await expect(overview.getByText('Counted physical volume: 50.00 L',{exact:true})).toBeVisible();
  await expect(overview.getByText('3. Combined selected pools (dashed)',{exact:true})).toBeVisible();
  await overview.getByLabel('Brewery projection horizon').selectOption('180');
  await expect(overview.locator('svg').getByText('Day 180')).toBeVisible();
  const card=page.locator('article.forecast-card').filter({has:page.getByRole('heading',{name:'Synthetic shared · Shared keg stock',exact:true})});
  await card.getByLabel('Projection horizon').selectOption('30');
  await card.getByLabel('Projection units').selectOption('keg');
  await expect(card.locator('svg').first().getByText('Day 30')).toBeVisible();
  await expect(card.getByText('Conditional arrival: 2026-01-02 · 1.00 L')).toBeVisible();
  await card.getByText('Chart data table',{exact:true}).first().click();
  await expect(card.getByRole('columnheader',{name:'keg',exact:true}).first()).toBeVisible();
  await card.getByText('Observed historical demand',{exact:true}).click();
  await expect(card.getByText('1. Observed demand',{exact:true})).toBeVisible();
  const purchased=page.locator('article.forecast-card').filter({has:page.getByRole('heading',{name:'Synthetic purchased · can',exact:true})});
  await purchased.getByLabel('Projection units').selectOption('can');
  await expect(purchased.getByText('Order by',{exact:true})).toBeVisible();
  await overview.getByLabel('Synthetic shared · draft',{exact:true}).uncheck();
  await overview.getByLabel('Synthetic purchased · can',{exact:true}).uncheck();
  await expect(overview.getByText('No comparable projections available.')).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/forecast-charts.json',JSON.stringify(coverage));
});
