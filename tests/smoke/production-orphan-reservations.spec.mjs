import {openView} from './navigation.mjs';
import {test,expect} from '@playwright/test';
import {mkdir,writeFile} from 'node:fs/promises';

test('production renders absent equipment and orphan reservations and schedules a new batch',async ({page})=>{
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.clock.setFixedTime(new Date('2026-12-10T18:00:00Z'));
  let equipment=[],batches=[],creates=0;
  const beers=[{id:1,name:'Test IPA',active:true}];
  await page.route('**/api/**',route=>{
    const path=new URL(route.request().url()).pathname;
    if(path.endsWith('/equipment'))return route.fulfill({json:equipment});
    if(path.endsWith('/beers'))return route.fulfill({json:beers});
    if(path.endsWith('/batches')){
      if(route.request().method()==='POST'){
        const body=route.request().postDataJSON();
        expect(body).toMatchObject({beer_id:1,brewhouse_id:1,fermenter_id:2,brite_id:3,brew_date:'2026-12-11',transfer_date:'2026-12-26',ready_date:'2027-01-01',draft_ml:700000,can_ml:0});
        expect(body.batch_key).toMatch(/^[0-9a-f]{32}$/);
        creates++;
        batches.push({...body,id:3,status:'planned'});
        return route.fulfill({json:batches.at(-1)});
      }
      return route.fulfill({json:batches});
    }
    return route.fulfill({json:{as_of:'2026-12-10',forecasts:[],unmapped_variants:[]}});
  });
  await page.goto('/');
  await openView(page,'Production');
  await expect(page.getByText('No fermenters or brite tanks configured.',{exact:true})).toBeVisible();
  equipment=[{id:1,name:'Test brewhouse',kind:'brewhouse',capacity_ml:700000,active:true},{id:2,name:'Test fermenter',kind:'fermenter',capacity_ml:700000,active:true},{id:3,name:'Test brite',kind:'brite',capacity_ml:700000,active:true}];
  batches=[
    {id:1,batch_key:'orphan-current',beer_id:99,status:'fermenting',brewhouse_id:99,fermenter_id:2,brite_id:99,brew_date:'2026-12-09',transfer_date:'2026-12-15',ready_date:'2026-12-20',draft_ml:700000,can_ml:0},
    {id:2,batch_key:'orphan-future',beer_id:98,status:'planned',brewhouse_id:99,fermenter_id:2,brite_id:99,brew_date:'2026-12-21',transfer_date:'2026-12-28',ready_date:'2027-01-02',draft_ml:700000,can_ml:0}
  ];
  await page.getByRole('button',{name:'Refresh',exact:true}).click();
  const vessel=page.locator('.vessel-card').filter({has:page.getByRole('heading',{name:'Test fermenter',exact:true})});
  await expect(vessel).toContainText('Reported stage: Unknown beer · fermenting');
  await expect(vessel).toContainText('Next reservation: 2026-12-21 · Unknown beer');
  await expect(vessel).toContainText('Reserved: Unknown beer through 2026-12-15');
  await expect(page.locator('.batch-card').filter({has:page.getByRole('heading',{name:'Unknown beer · Batch 1',exact:true})})).toContainText('Brite: Not assigned');
  await page.getByText(/^Detailed equipment reservations/).click();
  const table=page.getByRole('table').filter({has:page.getByRole('columnheader',{name:'Reservation overlap',exact:true})});
  await expect(table.getByRole('cell',{name:'brite',exact:true})).toHaveCount(2);
  const form=page.locator('form').filter({has:page.getByRole('heading',{name:'Schedule a batch',exact:true})});
  await form.getByLabel('Brew date',{exact:true}).fill('2026-12-11');
  await form.getByLabel('Transfer date',{exact:true}).fill('2026-12-26');
  await form.getByLabel('Ready date',{exact:true}).fill('2027-01-01');
  await form.getByRole('button',{name:'Save batch',exact:true}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  expect(creates).toBe(1);
  await expect(page.getByRole('heading',{name:'Test IPA · Batch 3',exact:true})).toBeVisible();
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/production-orphan-reservations.json',JSON.stringify(coverage));
});
