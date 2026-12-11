import {openView} from './navigation.mjs';
import { test, expect } from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('beer sales formats and purchased cans persist', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.goto('/');
  await openView(page,'Beers');
  const form = page.locator('form').filter({has:page.getByRole('heading',{name:'Add beer',exact:true})});
  await form.getByLabel('Name',{exact:true}).fill('Synthetic format '+Date.now());
  await form.getByLabel('Supply type',{exact:true}).selectOption('purchased');
  await form.getByLabel('Draft / kegs',{exact:true}).uncheck();
  await expect(form.getByLabel('Keg volume (mL)',{exact:true})).toBeHidden();
  await expect(form.getByLabel('Production lead (days)',{exact:true})).toBeHidden();
  await expect(form.getByLabel('Purchase lead (days)',{exact:true})).toBeVisible();
  await expect(form.getByLabel('Can volume (mL)',{exact:true})).toBeVisible();
  await form.getByLabel('Cans',{exact:true}).uncheck();
  await expect(form.getByLabel('Draft / kegs',{exact:true})).toHaveJSProperty('validationMessage','Enable at least one sales format');
  await form.getByLabel('Cans',{exact:true}).check();
  await form.getByLabel('Can volume (mL)',{exact:true}).fill('473');
  const name=await form.getByLabel('Name',{exact:true}).inputValue();
  await form.getByRole('button',{name:'Save beer'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  const details=page.locator('details').filter({has:page.locator('summary').getByText(name,{exact:true})});
  await details.locator('summary').click();
  await expect(details.getByLabel('Draft / kegs',{exact:true})).not.toBeChecked();
  await expect(details.getByLabel('Cans',{exact:true})).toBeChecked();
  await expect(details.getByLabel('Can volume (mL)',{exact:true})).toHaveValue('473');
  await form.getByLabel('Supply type',{exact:true}).selectOption('house_brewed');
  await form.getByLabel('Can inventory method',{exact:true}).selectOption('on_demand');
  await expect(form.getByLabel('Canning loss (%)',{exact:true})).toBeVisible();
  await form.getByLabel('Draft / kegs',{exact:true}).uncheck();
  await expect(form.getByLabel('Keg volume (mL)',{exact:true})).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/beer-sales-formats.json',JSON.stringify(coverage));
});


test('operator reconciles physical counts before changing existing formats', async ({page}) => {
  await page.goto('/');
  const name='Synthetic reconciliation '+Date.now();
  const created=await page.request.post('/api/beers',{headers:{'X-BrewForecast-Request':'1'},data:{name}});
  expect(created.status()).toBe(201);
  await openView(page,'Beers');
  const details=page.locator('details').filter({has:page.locator('summary').getByText(name,{exact:true})});
  await details.locator('summary').click();
  await details.getByLabel('Can inventory method',{exact:true}).selectOption('on_demand');
  await details.getByRole('button',{name:'Preview inventory reconciliation'}).click();
  await expect(details.getByText('Current calculated stock:',{exact:false})).toBeVisible();
  await details.getByLabel('Actual keg stock (mL)',{exact:true}).fill('19558');
  await details.getByLabel('Actual packaged stock (mL)',{exact:true}).fill('0');
  await details.getByLabel('Reconciliation reason',{exact:true}).fill('Verified synthetic counts');
  await details.getByLabel('Confirm physical counts',{exact:true}).check();
  await details.getByRole('button',{name:'Save beer',exact:true}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await details.locator('summary').click();
  await expect(details.getByLabel('Can inventory method',{exact:true})).toHaveValue('on_demand');
});


test('on-demand cans use one shared inventory forecast', async ({page}) => {
  await page.goto('/');
  const name='Synthetic shared pool '+Date.now();
  const created=await page.request.post('/api/beers',{headers:{'X-BrewForecast-Request':'1'},
    data:{name,can_inventory_mode:'on_demand'}});
  expect(created.status()).toBe(201);
  const beer=await created.json();
  const count=await page.request.post('/api/inventory/events',{headers:{'X-BrewForecast-Request':'1'},
    data:{event_key:'shared-'+beer.id,beer_id:beer.id,stock_type:'draft',
      occurred_at:new Date(Date.now()-60000).toISOString(),kind:'count',volume_ml:19558,note:'Synthetic shared count'}});
  expect(count.status()).toBe(201);
  await openView(page,'Forecasts');
  const card=page.locator('article.forecast-card').filter({has:page.getByRole('heading',{name:name+' · Shared keg stock',exact:true})});
  await expect(card).toHaveCount(1);
  await expect(card.getByText('19.56 L',{exact:true})).toBeVisible();
  await expect(page.getByRole('heading',{name:name+' · can',exact:true})).toHaveCount(0);
  await openView(page,'Inventory');
  await page.getByText(/^Detailed stock balances \(/).click();
  const balances=page.getByRole('table').filter({has:page.getByRole('columnheader',{name:'Sixtel equivalents',exact:true})});
  const rows=balances.getByRole('row').filter({has:page.getByRole('cell',{name,exact:true})});
  await expect(rows.filter({has:page.getByRole('cell',{name:'draft',exact:true})})).toHaveCount(1);
  await expect(rows.filter({has:page.getByRole('cell',{name:'can',exact:true})})).toHaveCount(0);
});
