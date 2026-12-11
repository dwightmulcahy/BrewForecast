import {openView} from './navigation.mjs';
import { test, expect } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';

test('exclude non-beer without selecting beer or volume', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  let mapping = null;
  await page.route('**/api/**', async route => {
    const path = new URL(route.request().url()).pathname;
    if (path === '/api/pos/mappings/food') {
      expect(route.request().method()).toBe('PUT');
      expect(route.request().postDataJSON()).toEqual({channel:'ignored'});
      mapping = {channel:'ignored',beer_id:null,serving_ml:0};
      return route.fulfill({json:mapping});
    }
    if (path === '/api/pos/variants') return route.fulfill({json:[{variant_id:'food',item_name:'French fries',variant:{},mapping}]});
    if (path === '/api/beers') return route.fulfill({json:[]});
    if (path === '/api/forecasts') return route.fulfill({json:{as_of:'2026-12-05',stale_sales:false,unmapped_variants:mapping?[]:['food'],invalid_receipt_count:0,forecasts:[]}});
    return route.fulfill({json:{}});
  });
  await page.goto('/');
  await openView(page,'Forecasts');
  await expect(page.getByText('1 unmapped POS variants.')).toBeVisible();
  await openView(page,'POS mappings');
  await page.getByRole('button',{name:'Not a beer',exact:true}).click();
  await expect(page.getByText('Not a beer · Excluded from forecasts')).toBeAttached();
  await openView(page,'Forecasts');
  await expect(page.getByRole('heading',{name:'Demand forecasts'})).toBeVisible();
  await expect(page.getByText('1 unmapped POS variants.')).toHaveCount(0);
  const coverage = await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/non-beer.json', JSON.stringify(coverage));
});
