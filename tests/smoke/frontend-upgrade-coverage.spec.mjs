import {test, expect} from '@playwright/test';
import {mkdir, writeFile} from 'node:fs/promises';

test('upgrade notice and shared release dialog fallback paths', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  // Serve a minimal isolated host for the actual shipped shared script.
  // This avoids races with the dashboard's initialization and release dialogs.
  await page.route('**/coverage-release-host', route=>route.fulfill({
    contentType:'text/html',
    body:'<!doctype html><html><head><script src="/whats-new.js" data-css="/whats-new.css" defer></script></head><body><span role="button" tabindex="0" data-whats-new>Release notes</span></body></html>'
  }));
  await page.addInitScript(()=>localStorage.setItem('whatsNew.seenVersion','1.0.0'));
  await page.route('**/changelog.json',route=>route.fulfill({json:{
    current:'1.2.0',repository:'dwightmulcahy/BrewForecast',releases:[
      {version:'1.2.0',date:'2026-12-04',sections:[{title:'Features',items:[{text:'Forecast (#21)'}]}]},
      {version:'1.1.0',internal:2},
      {version:'1.0.0',sections:[{title:'Old',items:[{text:'Already seen'}]}]}
    ]
  }}));
  await page.goto('/coverage-release-host');
  const dlg=page.locator('#wn-dlg');
  await expect(dlg).toBeVisible();
  await expect(dlg).toContainText("What's new since v1.0.0");
  await expect(dlg).toContainText('Also v1.1.0');
  await expect(dlg).not.toContainText('Already seen');
  await expect(page.locator('#wn-style')).toHaveAttribute('rel','stylesheet');
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.getByRole('button',{name:'Release notes'}).focus();
  await page.keyboard.press('Enter');
  await expect(dlg).toBeVisible();
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.evaluate(()=>window.WhatsNew.open());
  await expect(dlg).toBeVisible();
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.unroute('**/changelog.json');
  await page.route('**/changelog.json',route=>route.abort());
  await page.reload();
  await page.getByRole('button',{name:'Release notes'}).click();
  await expect(dlg).toContainText("Release notes aren't included");
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/upgrade.json',JSON.stringify(coverage));
});

test('upgrade comparison, internal releases and keyboard fallback', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  // Explicitly wait for the script's fetch and automatic upgrade dialog.
  await page.route('**/coverage-upgrade',route=>route.fulfill({contentType:'text/html',body:
    '<!doctype html><html><head><script src="/whats-new.js" data-key="coverage.upgrade"></script></head><body><span tabindex="0" role="button" data-whats-new>Notes</span></body></html>'}));
  await page.addInitScript(()=>localStorage.setItem('coverage.upgrade','v1.0.0'));
  await page.route('**/changelog.json',route=>route.fulfill({json:{current:'1.2.0',releases:[
    {version:'1.2.0',sections:[{title:'Features',items:[{text:'New feature'}]}]},
    {version:'1.1.0',internal:2},
    {version:'1.0.0',sections:[{title:'Old',items:[{text:'Old feature'}]}]}
  ]}}));
  await page.goto('/coverage-upgrade');
  const dlg=page.locator('#wn-dlg');
  await expect(dlg).toContainText("What's new since v1.0.0");
  await expect(dlg).toContainText('Also v1.1.0');
  await expect(dlg).not.toContainText('Old feature');
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.getByRole('button',{name:'Notes'}).focus();
  await page.keyboard.press('Space');
  await expect(dlg).toBeVisible();
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.evaluate(()=>window.WhatsNew.open());
  await expect(dlg).toBeVisible();
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.unroute('**/changelog.json');
  await page.route('**/changelog.json',route=>route.fulfill({json:{current:'1.2.0',releases:[]}}));
  await page.reload();
  await page.getByRole('button',{name:'Notes'}).click();
  await expect(dlg).toContainText('No release notes yet.');
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/upgrade-comparison.json',JSON.stringify(coverage));
});

test('capture release notes event handlers in a single navigation', async ({page}) => {
  await page.coverage.startJSCoverage({resetOnNavigation:false});
  await page.route('**/coverage-event-host',route=>route.fulfill({contentType:'text/html',body:
    '<!doctype html><html><head><script src="/whats-new.js" data-key="coverage.events" defer></script></head><body><span tabindex="0" role="button" data-whats-new>Notes</span></body></html>'}));
  await page.addInitScript(()=>localStorage.setItem('coverage.events','1.0.0'));
  await page.route('**/changelog.json',route=>route.fulfill({json:{current:'2.0.0',releases:[
    {version:'2.0.0',sections:[{title:'New',items:[{text:'New feature'}]}]},
    {version:'1.1.0',internal:2}
  ]}}));
  await page.goto('/coverage-event-host');
  const dlg=page.locator('#wn-dlg');
  await expect(dlg).toContainText("What's new since v1.0.0");
  await expect(dlg).toContainText('Also v1.1.0');
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.getByRole('button',{name:'Notes'}).focus();
  await page.keyboard.press('Enter');
  await expect(dlg).toBeVisible();
  await dlg.getByRole('button',{name:'Got it'}).click();
  await page.evaluate(()=>window.WhatsNew.open());
  await expect(dlg).toBeVisible();
  await dlg.getByRole('button',{name:'Got it'}).click();
  // Stop before navigation: Chromium can discard prior script execution data.
  const coverage=await page.coverage.stopJSCoverage();
  await mkdir('frontend-coverage',{recursive:true});
  await writeFile('frontend-coverage/upgrade-events.json',JSON.stringify(coverage));
});
