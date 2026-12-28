import { test, expect } from '@playwright/test';

test('private sign-in shows Scabera and a business licensing contact on desktop and mobile', async ({page}) => {
  await page.route('**/api/v1/account', r => r.fulfill({ json: { setup: false } }));
  await page.goto('/');
  const brand = page.getByRole('heading', { name: /Content Intelligence/ });
  await expect(brand).toBeVisible();
  await expect(page.getByText('Scabera', {exact: true})).toBeVisible();
  await expect(page.getByRole('link',{ name:'Business licensing and setup' })).toHaveAttribute('href', /^mailto:reda@scabera\.com\?/);
  const mark = page.locator('img[src="/scabera.png"]');
  await expect.poll(() => mark.evaluate(el => (el as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
  for (const width of [1440, 768, 390, 320]) {
    await page.setViewportSize({width, height: width > 390 ? 900 : 844});
    await expect(page.getByRole('button',{name:'Sign in'})).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    if (process.env.BRAND_SHOTS) {
      await page.screenshot({path: process.env.BRAND_SHOTS + '/sign-in-' + width + '.png', animations:'disabled'});
    }
  }
  await page.getByRole('button', {name:'Have an invitation code?'}).click();
  await expect(page.getByLabel('Invitation code')).toBeVisible();
  await expect(page.getByRole('button', {name:'Forgot password?'})).toHaveCount(0);
  await page.getByRole('button', {name:'Return to sign in'}).click();
  await expect(page.getByRole('button', {name:'Sign in'})).toBeVisible();
});

test('password help keeps the email and never submits or requests a reset online', async ({page, context}) => {
  const writes: string[] = [];
  page.on('request', request => {
    if (request.url().includes('/api/') && request.method() !== 'GET') writes.push(request.method());
  });
  await page.route('**/api/v1/account', r => r.fulfill({ json: { setup: false } }));
  await context.grantPermissions(['clipboard-write', 'clipboard-read']);
  await page.goto('/');
  const email = page.getByLabel('Email', {exact:true});
  const password = page.getByLabel('Password', {exact:true});
  const help = page.getByRole('button', {name:'Forgot password?'});
  const dialog = page.getByRole('dialog', {name:'Reset your password'});
  await email.fill('owner@example.com');
  await password.fill('discarded');
  for (const width of [1440, 390, 320]) {
    await page.setViewportSize({width, height:width === 320 ? 568 : 900});
    await help.click();
    await expect(dialog).toBeVisible();
    await expect(dialog.getByText('reset-password.cmd', {exact:true})).toBeVisible();
    await expect(dialog.getByText('python start.py --recover-owner')).toBeVisible();
    await expect(dialog.getByText('Team member', {exact:true})).toBeVisible();
    expect(await dialog.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
    if (process.env.BRAND_SHOTS) {
      await page.screenshot({path: process.env.BRAND_SHOTS + '/help-' + width + '.png', animations:'disabled'});
    }
    if (width === 1440) {
      await dialog.getByRole('button', {name:'Copy', exact:true}).click();
      await expect(dialog.getByRole('button', {name:'Copied'})).toBeVisible();
      expect(await page.evaluate(() => navigator.clipboard.readText())).toBe('python start.py --recover-owner');
      await page.keyboard.press('Escape');
    } else {
      await dialog.getByRole('button', {name:width === 390 ? 'Close' : 'Back to sign in'}).click();
    }
    await expect(dialog).toHaveCount(0);
    await expect(help).toBeFocused();
    await expect(email).toHaveValue('owner@example.com');
    await expect(password).toHaveValue('');
  }
  await page.addInitScript(() => Object.defineProperty(navigator, 'clipboard', {value:undefined}));
  await page.reload();
  await help.click();
  await dialog.getByRole('button', {name:'Copy'}).click();
  await expect(dialog.getByRole('status')).toContainText('copy it manually');
  expect(writes).toEqual([]);
});

test('first-time setup does not offer a reset before an owner exists', async ({page}) => {
  await page.route('**/api/v1/account', r => r.fulfill({ json: { setup: true } }));
  await page.goto('/');
  await expect(page.getByLabel('Setup code')).toBeVisible();
  await expect(page.getByRole('button', {name:'Forgot password?'})).toHaveCount(0);
});
