import { test, expect } from '@playwright/test';

test('health endpoint', async ({ request }) => {
  const res = await request.get('/health');
  expect(res.ok()).toBeTruthy();
  expect(await res.json()).toEqual({ status: 'ok' });
});

test('home page loads without console errors', async ({ page }) => {
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
  await page.goto('/');
  await expect(page.locator('#title')).toBeVisible();
  await expect(page.locator('body')).toHaveAttribute('data-ready', 'true');
  expect(errors).toEqual([]);
});

test('version label opens What\'s new', async ({ page, request }) => {
  const info = await (await request.get('/build.json')).json();
  const label = info.version === 'dev' ? `dev${info.commit ? ' ' + info.commit : ''}` : `v${info.version}`;
  expect((await request.get('/changelog.json')).ok()).toBeTruthy();
  await page.goto('/');
  const button = page.getByRole('button', { name: /what's new/ });
  await expect(button).toHaveText(label);
  await button.click();
  const dlg = page.locator('#wn-dlg');
  await expect(dlg).toBeVisible();
  await expect(dlg).toContainText("What's new");
  await dlg.getByRole('button', { name: 'Got it' }).click();
  await expect(dlg).toBeHidden();
});

test('About opens the build info dialog', async ({ page, request, context }) => {
  const res = await request.get('/build.json');
  expect(res.ok()).toBeTruthy();
  const info = await res.json();
  const label = info.version === 'dev' ? `dev${info.commit ? ' ' + info.commit : ''}` : `v${info.version}`;
  await page.goto('/');
  await expect(page.getByRole('button', { name: /what's new/ })).toHaveText(label);
  await page.getByRole('button', { name: /show build details/ }).click();
  const dlg = page.getByRole('dialog');
  await expect(dlg).toBeVisible();
  await expect(dlg.locator('.about-kv')).toContainText(info.version === 'dev' ? 'dev (local build)' : `v${info.version}`);
  await expect(dlg.locator('.about-kv')).toContainText('Server up since');
  if (info.repository) await expect(dlg.getByRole('link', { name: 'Report a problem' })).toHaveAttribute('href', `${info.repository}/issues/new`);
  await context.grantPermissions(['clipboard-read', 'clipboard-write']);
  await dlg.getByRole('button', { name: 'Copy details' }).click();
  await expect(dlg.getByRole('status')).toHaveText('Copied.');
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('Version: ');
  await dlg.getByRole('button', { name: 'Close' }).click();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});

test('about endpoint reports when the server started', async ({ request }) => {
  const res = await request.get('/api/about');
  expect(res.ok()).toBeTruthy();
  expect(Date.parse((await res.json()).started_at)).toBeLessThanOrEqual(Date.now());
});

test('operations dashboard supports beer setup and physical stock counts', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', {name:'Demand forecasts'})).toBeVisible();
  await page.getByRole('button',{name:'Beers',exact:true}).click();
  const editor = page.locator('form').first();
  const name = 'Smoke IPA ' + Date.now();
  await editor.getByLabel('Name',{exact:true}).fill(name);
  await editor.getByRole('button',{name:'Save beer'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await expect(page.getByText(name,{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Inventory',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Record inventory event'})).toBeVisible();
  const inventoryForm=page.locator('form').first();
  await inventoryForm.getByLabel('Beer',{exact:true}).selectOption({label:name});
  await inventoryForm.getByLabel('Quantity',{exact:true}).fill('1');
  await inventoryForm.getByLabel('Reason / reference').fill('Smoke test opening count');
  await page.getByRole('button',{name:'Record event'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await expect(page.getByRole('row').filter({has:page.getByRole('cell',{name,exact:true})}).filter({has:page.getByRole('cell',{name:'draft',exact:true})}).getByRole('cell',{name:'1.00',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'POS mappings',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Loyverse product mappings'})).toBeVisible();
});

test('purchased beer configuration persists', async ({page}) => {
  await page.goto('/');
  await page.getByRole('button',{name:'Beers',exact:true}).click();
  const editor = page.locator('form').first();
  const name = 'Synthetic purchased ' + Date.now();
  await editor.getByLabel('Name',{exact:true}).fill(name);
  await editor.getByLabel('Supply type').selectOption('purchased');
  await editor.getByLabel('Supplier',{exact:true}).fill('Synthetic supplier');
  await editor.getByLabel('Purchase lead (days)').fill('4');
  await editor.getByRole('button',{name:'Save beer'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await page.reload();
  await page.getByRole('button',{name:'Beers',exact:true}).click();
  const details = page.locator('details').filter({hasText:name});
  await details.locator('summary').click();
  await expect(details.getByLabel('Supply type')).toHaveValue('purchased');
  await expect(details.getByLabel('Supplier',{exact:true})).toHaveValue('Synthetic supplier');
  await expect(details.getByLabel('Purchase lead (days)')).toHaveValue('4');
});

test('inventory shows POS catalog names and links to product mapping', async ({page}) => {
  await page.route('**/api/inventory', async route => {
    const response = await route.fetch();
    const data = await response.json();
    data.unmapped_variants = ['synthetic-variant-uuid'];
    data.unmapped_products = [{variant_id:'synthetic-variant-uuid',display_name:'Synthetic Ale · Draft'}];
    await route.fulfill({response,body:JSON.stringify(data)});
  });
  await page.goto('/');
  await page.getByRole('button',{name:'Inventory',exact:true}).click();
  await expect(page.getByText('Synthetic Ale · Draft',{exact:false})).toBeVisible();
  await expect(page.getByText('Unmapped products',{exact:false})).toBeVisible();
  await page.getByRole('button',{name:'Map Synthetic Ale · Draft'}).click();
  await expect(page.getByRole('heading',{name:'Loyverse product mappings'})).toBeVisible();
});

test('inventory event unit picker previews sixtels, barrels and effective-dated cans', async ({page}) => {
  await page.goto('/');
  await page.getByRole('button',{name:'Inventory',exact:true}).click();
  const entry=page.locator('form').first();
  await entry.getByLabel('Quantity',{exact:true}).fill('0.5');
  await expect(page.getByText('Equivalent inventory volume: 9,779 mL (stored internally)')).toBeVisible();
  await entry.getByLabel('Unit',{exact:true}).selectOption('bbl');
  await expect(page.getByText('Equivalent inventory volume: 58,674 mL (stored internally)')).toBeVisible();
  await entry.getByLabel('Stock type',{exact:true}).selectOption('can');
  await expect(entry.getByLabel('Unit',{exact:true})).toHaveValue('can');
  await entry.getByLabel('Quantity',{exact:true}).fill('12');
  await entry.getByLabel('Local date/time').fill('2026-09-02T12:00');
  await expect(page.getByText('Equivalent inventory volume: 4,260 mL (stored internally)')).toBeVisible();
  await entry.getByLabel('Local date/time').fill('2026-07-02T12:00');
  await expect(page.getByText('Equivalent inventory volume: 5,676 mL (stored internally)')).toBeVisible();
});

test('manual inventory events can be edited, soft deleted and restored', async ({page}) => {
  await page.goto('/');
  await page.getByRole('button',{name:'Beers',exact:true}).click();
  const name='Synthetic audit ale '+Date.now();
  const beerEditor=page.locator('form').first();
  await beerEditor.getByLabel('Name',{exact:true}).fill(name);
  await beerEditor.getByRole('button',{name:'Save beer'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Inventory',exact:true}).click();
  await page.getByLabel('Beer',{exact:true}).first().selectOption({label:name});
  await page.getByLabel('Quantity',{exact:true}).first().fill('2');
  await page.getByLabel('Reason / reference').first().fill('Synthetic baseline');
  await page.getByRole('button',{name:'Record event'}).click();
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  let row=page.locator('table').last().getByRole('row').filter({hasText:name});
  const editButton=row.getByRole('button',{name:/Edit inventory event #/});
  const identity=(await editButton.getAttribute('aria-label')).match(/#(\d+)/)[1];
  await editButton.click();
  const detail=page.locator('details.editor').filter({hasText:'Edit event #'+identity});
  await expect(detail).toHaveAttribute('open','');
  await detail.getByLabel('Quantity',{exact:true}).fill('1');
  await detail.getByLabel('Unit',{exact:true}).selectOption('sixtel');
  await Promise.all([
    page.waitForEvent('dialog').then(dialog=>dialog.accept()),
    detail.getByRole('button',{name:'Save changes'}).click(),
  ]);
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  row=page.locator('table').last().getByRole('row').filter({hasText:name});
  await expect(row).toContainText('19.56 L');
  await Promise.all([
    page.waitForEvent('dialog').then(dialog=>dialog.accept()),
    row.getByRole('button',{name:/Delete inventory event #/}).click(),
  ]);
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  row=page.locator('table').last().getByRole('row').filter({hasText:name});
  await expect(row).toContainText('(deleted)');
  await Promise.all([
    page.waitForEvent('dialog').then(dialog=>dialog.accept()),
    row.getByRole('button',{name:/Restore inventory event #/}).click(),
  ]);
  await expect(page.getByText('Saved.',{exact:true})).toBeVisible();
  row=page.locator('table').last().getByRole('row').filter({hasText:name});
  await expect(row).not.toContainText('(deleted)');
  await expect(row).toContainText('19.56 L');
});
