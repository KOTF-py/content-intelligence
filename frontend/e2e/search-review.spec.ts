import { asOwner } from './owner';
import { test, expect } from '@playwright/test';
import { readFile } from 'node:fs/promises';

test('connect Google, choose a property and review synced data without files', async ({ page }) => {
  const csv =
    'Query,Page,Clicks,Impressions,Position,Start,End\nhow to migrate,https://demo.invalid/guide,3,200,7,2026-05-01,2026-05-31\nother,https://demo.invalid/other,2,100,18,2026-05-01,2026-05-31';
  const base = {
    enabled: true,
    site: 'https://demo.invalid',
    error: null,
    synced: '2026-06-05T00:00:00Z',
    next: '2099-01-01T00:00:00Z',
    syncing: false,
  };
  const links: Record<string, typeof base & { target: string; data: unknown }> = {};
  const actions: string[] = [];
  const unexpected: string[] = [];
  const path = '/api/v1/marketing/first';
  await page.route('https://accounts.google.com/**', (r) =>
    r.fulfill({
      status: 302,
      headers: {
        location:
          'http://127.0.0.1:' +
          new URL(r.request().url()).searchParams.get('local') +
          '/search?code=fixture&state=state1',
      },
    })
  );
  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const { pathname, port } = new URL(req.url());
    const fixtures: Record<string, unknown> = {
      '/api/v1/projects': [
        { id: 'first', name: 'First' },
        { id: 'second', name: 'Second' },
      ],
      '/api/v1/notifications': { notifications: [], total: 0, unread: 0 },
      '/api/v1/gaps/first': {
        gaps: [{ id: 'one', topic: 'Migration plan', sample_queries: ['how to migrate'] }],
        total: 1,
      },
      [path]: { admin: true, google: true, scheduler: true, sites: ['https://demo.invalid'], links },
      '/api/v1/marketing/second': { admin: false, google: true, scheduler: true, sites: [], links: {} },
    };
    if (req.method() === 'GET' && fixtures[pathname]) return route.fulfill({ json: fixtures[pathname] });
    if (req.method() === 'POST' && pathname.startsWith(path + '/')) {
      const [source, action] = pathname.slice(path.length + 1).split('/');
      actions.push(source + '/' + action);
      if (action === 'start')
        return route.fulfill({
          json: { state: 'state1', url: 'https://accounts.google.com/o/oauth2/v2/auth?local=' + port },
        });
      if (action === 'exchange') {
        expect(req.postDataJSON()).toEqual({ state: 'state1', code: 'fixture' });
        return route.fulfill({ json: { ticket: 'ticket', choices: { property: 'Fixture property', other: 'Other property' } } });
      }
      if (action === 'streams' && source === 'ga4') {
        if (req.postDataJSON().target === 'other') {
          return route.fulfill({ json: { sites: ['https://unrelated.invalid'] } });
        }
        expect(req.postDataJSON()).toEqual({ ticket: 'ticket', target: 'property' });
        return route.fulfill({ json: { sites: ['https://other.invalid', base.site] } });
      }
      if (action === 'connect') {
        if (source === 'ga4') expect(req.postDataJSON().site).toBe(base.site);
        if (source === 'wordpress') {
          expect(req.postDataJSON().username).toBe('reader');
          links.wordpress = {
            ...base,
            target: base.site,
            data: [{ path: '/guide', modified: '2026-02-03' }],
          };
        } else {
          expect(req.postDataJSON().target).toBe('property');
          links[source] = {
            ...base,
            target: 'property',
            data:
              source === 'gsc'
                ? csv
                : {
                    start: '2026-05-01',
                    end: '2026-05-31',
                    partial: false,
                    pages: [{ path: '/guide', sessions: 150, engaged: 75, rate: 0.02 }],
                  },
          };
        }
      } else if (action === 'disconnect') delete links[source];
      else if (action === 'pause' || action === 'resume') links[source].enabled = action === 'resume';
      else if (action === 'refresh') {
        links[source].synced = '2026-06-06T00:00:00Z';
        links[source].data = csv.replace(',3,200,', ',8,200,');
      } else unexpected.push(pathname);
      return route.fulfill({ json: { ok: true } });
    }
    unexpected.push(pathname);
    return route.abort();
  });
  await asOwner(page);
  await page.goto('/search');
  await expect(page.locator('input[type=file]')).toHaveCount(0);
  for (const name of ['Google Analytics 4', 'WordPress']) {
    await expect(page.getByRole('article', { name }).getByText('Experimental')).toBeVisible();
  }
  await expect(page.getByRole('article', { name: 'Search Console' }).getByText('Experimental')).toHaveCount(0);
  for (const name of ['Search Console', 'Google Analytics 4']) {
    await page.getByRole('button', { name: 'Connect ' + name }).click();
    await page.getByLabel(/Choose a/).selectOption('property');
    if (name === 'Google Analytics 4') {
      const stream = page.getByLabel(/GA4 web stream/);
      await expect(stream).toHaveValue(base.site);
      await page.getByLabel('Choose a GA4 property').selectOption('other');
      await expect(page.getByText(/No exact match/)).toBeVisible();
      await expect(stream).toHaveValue('');
      await expect(page.getByRole('button', {name:'Connect and sync'})).toBeDisabled();
      await page.getByLabel('Choose a GA4 property').selectOption('property');
      await expect(stream).toHaveValue(base.site);
      await stream.selectOption('https://other.invalid');
      await expect(page.getByText(/This host differs/)).toBeVisible();
      await expect(page.getByRole('button', { name: 'Connect and sync' })).toBeDisabled();
      await stream.selectOption(base.site);
    }
    await expect.poll(() => new URL(page.url()).search).toBe('');
    await page.getByRole('button', { name: 'Connect and sync' }).click();
    await expect(page.getByRole('article', { name }).getByText('Connected', { exact: true })).toBeVisible();
  }
  await page.getByRole('button', { name: 'Connect WordPress' }).click();
  await page.getByLabel('Username').fill('reader');
  await page.getByLabel('Application password', { exact: true }).fill('not-real');
  await page.getByRole('button', { name: 'Connect and sync' }).click();
  const allResults = page.getByRole('button', { name: /All results/ });
  const withGaps = page.getByRole('button', { name: /With gaps/ });
  await expect(allResults).toContainText('2');
  await withGaps.click();
  await expect(page.locator('tbody tr')).toHaveCount(1);
  await expect(page.locator('tbody')).toContainText('how to migrate');
  await allResults.click();
  const impressions = page.getByRole('button', { name: 'Impressions', exact: true });
  await impressions.click();
  await expect(page.locator('tbody tr').first()).toContainText('other');
  await impressions.click();
  await expect(page.locator('tbody tr').first()).toContainText('how to migrate');
  await page.getByRole('checkbox').check();
  await expect(page.locator('tbody tr')).toHaveCount(1);
  const selected = page.getByRole('button', { name: 'how to migrate' });
  await selected.click();
  await expect(page.getByText(/150 sessions/)).toBeVisible();
  await expect(page.getByText(/Last edited/)).toBeVisible();
  await expect(page.getByRole('link', { name: 'Migration plan' })).toHaveAttribute(
    'href',
    '/gaps?project_id=first&gap_id=one'
  );
  const started = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download review brief' }).click();
  const brief = await readFile(await (await started).path(), 'utf8');
  expect(brief).toContain('CTR 1.50%');
  expect(brief).toContain('2.00% session key event rate');
  expect(brief).toContain('Last edited 2026-02-03');
  const gsc = page.getByRole('article', { name: 'Search Console' });
  const filter = page.getByLabel('Filter by query or page');
  await filter.fill('migrate');
  await selected.click();
  await gsc.getByRole('button', { name: 'Sync now' }).click();
  await expect(page.locator('tbody')).toContainText('4.00%');
  await expect(filter).toHaveValue('migrate');
  await expect(page.getByRole('checkbox')).toBeChecked();
  await expect(selected).toHaveAttribute('aria-expanded', 'true');
  const refreshed = page.waitForEvent('download');
  await page.getByRole('button', { name: 'Download review brief' }).click();
  expect(await readFile(await (await refreshed).path(), 'utf8')).toContain('CTR 4.00%');
  await page.getByRole('button', { name: 'Hide sources' }).click();
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole('button', { name: 'Back to query' }).click();
  await expect(selected).toBeFocused();
  await selected.press('Enter');
  const review = page.getByRole('region', { name: 'Query review' });
  await expect(review).toBeFocused();
  await expect(review).toBeInViewport();
  await page.keyboard.press('Escape');
  await expect(selected).toBeFocused();
  await expect(review).toHaveCount(0);
  await expect(filter).toHaveValue('migrate');
  await expect(page.getByRole('checkbox')).toBeChecked();
  await page.getByLabel('Sort queries').click();
  await page.getByRole('button', { name: 'Position', exact: true }).click();
  await expect(page.locator('th[aria-sort="ascending"]')).toContainText('Position');
  await expect(filter).toHaveValue('migrate');
  await expect(page.getByRole('checkbox')).toBeChecked();
  const bell = page.getByRole('button', { name: 'Notifications' });
  await expect(bell).toBeInViewport();
  await bell.click();
  await expect(bell).toHaveAttribute('aria-expanded', 'true');
  await page.keyboard.press('Escape');
  await expect(bell).toBeFocused();
  await expect(bell).toHaveAttribute('aria-expanded', 'false');
  for (const width of [320, 390, 768, 1440]) {
    await page.setViewportSize({ width, height: 844 });
    const main = page.getByRole('main');
    await expect.poll(() => main.evaluate(el => el.scrollWidth - el.clientWidth)).toBe(0);
    if (width < 768) {
      const menu = page.getByRole('button', {name:'Navigation', exact:true});
      await expect(menu).toBeInViewport();
      await expect.poll(async () => {
        const [button, toggle, content] = await Promise.all([bell.boundingBox(), menu.boundingBox(), main.boundingBox()]);
        return button && toggle && content && button.y + button.height <= content.y
          && Math.abs(button.y + button.height / 2 - toggle.y - toggle.height / 2) <= 1;
      }).toBe(true);
    }
  }
  await page.getByRole('button', { name: 'Manage sources' }).click();
  await gsc.getByRole('button', { name: 'Pause sync' }).click();
  await gsc.getByRole('button', { name: 'Resume sync' }).click();
  await gsc.getByRole('button', { name: 'Disconnect' }).click();
  await gsc.getByRole('button', { name: 'Remove account' }).click();
  await expect(page.locator('tbody tr')).toHaveCount(0);
  await page.getByRole('combobox').selectOption('second');
  await expect(page.getByText(/A project admin/)).toBeVisible();
  await expect(page.getByText(/150 organic/)).toHaveCount(0);
  expect(actions.slice(-4)).toEqual(['gsc/refresh', 'gsc/pause', 'gsc/resume', 'gsc/disconnect']);
  expect(unexpected).toEqual([]);
});

test('a stale saved host is not advertised as a verified GA4 stream', async ({page}) => {
  await page.route('**/api/v1/**', r => {
    const path = new URL(r.request().url()).pathname;
    const data: Record<string,unknown> = {
      '/api/v1/projects': [{id:'first',name:'First'}],
      '/api/v1/notifications': {notifications:[],total:0,unread:0},
      '/api/v1/gaps/first': {gaps:[],total:0},
      '/api/v1/marketing/first': {
        admin:true, google:true, scheduler:true, sites:[], projectSites:['https://demo.invalid'],
        links:{ga4:{
          site:'https://www.demo.invalid',target:'123',enabled:false,streamMismatch:true,
          reconnect:true,error:'Stream mismatch',synced:null,syncing:false,next:null,data:null,
        }},
      },
    };
    return path in data && r.request().method()==='GET' ? r.fulfill({json:data[path]}) : r.abort();
  });
  await asOwner(page);
  await page.goto('/search');
  await expect(page.getByText(/The saved property has no stream/)).toContainText('Reconnect with the property for https://demo.invalid');
  const panel = page.getByRole('article',{name:'Google Analytics 4'});
  await expect(panel.getByText('No report imported')).toBeVisible();
  await expect(panel.getByRole('button',{name:'Reconnect'})).toBeVisible();
  await expect(panel.getByRole('button',{name:/Resume sync|Sync now/})).toHaveCount(0);
  await expect(page.getByText(/Saved GA4 host/)).toHaveCount(0);
});
