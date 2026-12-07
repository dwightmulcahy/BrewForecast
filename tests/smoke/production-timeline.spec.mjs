import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('equipment schedule shows inclusive reservations, overlap and historical plans',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  const equipment=[{id:1,name:'Test brewhouse',kind:'brewhouse',active:true},{id:2,name:'Test fermenter',kind:'fermenter',active:true},{id:3,name:'Test brite',kind:'brite',active:true},{id:4,name:'Spare fermenter',kind:'fermenter',active:false}];
  const batch={beer_id:1,brew_date:'2026-12-06',transfer_date:'2026-12-10',ready_date:'2026-12-12',brewhouse_id:1,fermenter_id:2,brite_id:3,draft_ml:1000,can_ml:0};
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/equipment')) return route.fulfill({json:equipment});
    if(path.endsWith('/batches')) return route.fulfill({json:[{...batch,id:1,status:'planned'},{...batch,id:2,status:'fermenting'},{...batch,id:3,status:'completed'}]});
    if(path.endsWith('/beers')) return route.fulfill({json:[{id:1,name:'Test IPA',active:true}]});
    return route.fulfill({json:{forecasts:[],unmapped_variants:[],as_of:'2026-12-06'}});
  });
  await page.goto('/');
  await openView(page,'Production');
  const vessels=page.locator('.vessel-card');
  await expect(vessels).toHaveCount(3);
  const fermenter=vessels.filter({has:page.getByRole('heading',{name:'Test fermenter',exact:true})});
  await expect(fermenter.getByText('Reservation conflict',{exact:true})).toBeVisible();
  await expect(fermenter.getByText('Reported stage: Test IPA · fermenting',{exact:true})).toBeVisible();
  await expect(vessels.filter({has:page.getByRole('heading',{name:'Spare fermenter',exact:true})}).getByText('Inactive',{exact:true})).toBeVisible();
  await page.getByLabel('Schedule start').fill('2026-12-06');
  await page.getByLabel('Schedule days').selectOption('14');
  await expect(page.getByText('Schedule window: 2026-12-06 to 2026-12-19')).toBeVisible();
  await expect(page.locator('.schedule-bar')).toHaveCount(9);
  await expect(page.locator('.schedule-conflict')).toHaveCount(6);
  await expect(page.locator('.schedule-inactive')).toHaveCount(3);
  await expect(page.getByText('No scheduled reservations in this period.')).toBeVisible();
  await expect(page.getByRole('columnheader',{name:'Scheduled through'})).toBeVisible();
  await page.getByLabel('Schedule start').fill('2027-01-01');
  await expect(page.locator('.schedule-bar')).toHaveCount(0);
  await page.getByLabel('Schedule start').fill('');
  await expect(page.getByText('Choose a valid start date.')).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/production-timeline.json',JSON.stringify(coverage));
});
