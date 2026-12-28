import { asOwner } from './owner';
import { test, expect } from '@playwright/test';

test('owner can use dark settings and return to the same control on mobile', async ({page}) => {
  await page.route('**/api/v1/notifications**', r => r.fulfill({json: {notifications: [], unread: 0, total: 0}}));
  await page.route('**/api/v1/projects', r => r.fulfill({json: []}));
  await asOwner(page);
  await page.setViewportSize({width: 390, height: 844});
  await page.goto('/settings');
  const tabs = page.getByRole('navigation', {name:'Workspace settings'});
  await expect(tabs.getByRole('link')).toHaveCount(5);
  const theme = page.getByRole('button', {name:'Toggle dark mode'});
  await theme.click();
  await page.reload();
  await expect(theme).toHaveAttribute('aria-pressed','true');
  await expect(tabs.getByRole('link')).toHaveCount(5);
  await expect(page.getByRole('heading', {name:'Generation provider'})).toBeVisible();
  const menu = page.getByRole('button', {name:'Navigation', exact:true});
  const pages = page.getByRole('navigation', {name:'Dashboard navigation'});
  await menu.click();
  await expect(pages.getByRole('link',{name:'Settings'})).toBeInViewport();
  await expect(pages.getByRole('link',{name:'Settings'})).toHaveAttribute('aria-current','page');
  await page.keyboard.press('Escape');
  await expect(menu).toBeFocused();
  await expect(pages).toBeHidden();
  const account = page.getByRole('button', {name:'Account', exact:true});
  await account.click();
  await expect(page.getByRole('dialog')).toBeVisible();
  await expect(page.getByRole('button',{name:'Sign out',exact:true})).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(account).toBeFocused();
  const main = page.getByRole('main');
  for (const width of [320,390,768,1440]) {
    await page.setViewportSize({width, height:844});
    await expect.poll(() => main.evaluate(el => el.scrollWidth-el.clientWidth)).toBe(0);
  }
  for (const dark of [true,false]) {
    if (!dark) await theme.click();
    await expect(theme).toHaveAttribute('aria-pressed',String(dark));
    const ratios = await main.locator('h1, nav a, label span.block').evaluateAll(elements => {
      const luminance = (color:string) => {
        const [r,g,b] = color.match(/\d+/g)!.map(Number).map(n => n/255)
          .map(c => c<=0.04045 ? c/12.92 : ((c+.055)/1.055)**2.4);
        return .2126*r + .7152*g + .0722*b;
      };
      return elements.map(el => {
        let surface:Element = el;
        while (surface.parentElement && getComputedStyle(surface).backgroundColor==='rgba(0, 0, 0, 0)') surface=surface.parentElement;
        const bg=luminance(getComputedStyle(surface).backgroundColor);
        const fg=luminance(getComputedStyle(el).color);
        return [el.textContent?.slice(0,22), (Math.max(bg,fg)+.05)/(Math.min(bg,fg)+.05)] as const;
      });
    });
    expect(ratios.length).toBeGreaterThan(6);
    expect(ratios.filter(([,score]) => score<4.5)).toEqual([]);
  }
  await page.goto('/projects');
  const create = page.getByRole('button',{name:'New Project',exact:true});
  await create.click();
  await page.getByRole('button',{name:'Cancel',exact:true}).click();
  await expect(create).toBeFocused();
  await create.click();
  await page.getByLabel('Project name').press('Escape');
  await expect(create).toBeFocused();
});

test('strategy warnings wrap, distinguish missing data and keep review actions identifiable', async ({page}) => {
  const warning = 'The latest data is stale. Review the search and crawl dates before using this recommendation to plan the next campaign.';
  const run = {id:'run', task_id:'task', status:'completed', created_at:'2026-03-01T00:00:00Z',
    input_counts:{input_quality:{warning_count:1,info_count:0,warnings:[{message:warning,code:'stale',severity:'warning',field:'seo'}]}},
    sitemap_comparison_snapshot:{owned_page_count:1,competitor_page_count:0,competitor_sitemap_sources:[]},
    source_timestamps:{},llm_attempts:[],evidence_quality:{}};
  const items = ['Refresh the guide','Check the product overview'].map((title,i) => ({
    id: 'item'+i, title, strategy_run_id:'run', description:'Review the page.', category:'content',priority:i+1,
    effort_estimate:'low',impact_estimate:'high',reasoning:'Test',evidence_items:[],evidence_quality:{},
    status:'proposed',created_at:run.created_at,
  }));
  await page.route('**/api/v1/**', r=>{
    const data:Record<string,unknown> = {
      projects:[{id:'one',name:'First'}],
      notifications:{notifications:[],unread:0,total:0},
      runs:[run], recommendations:items,
    };
    const key = new URL(r.request().url()).pathname.split('/').pop()!;
    return key in data ? r.fulfill({json:data[key]}) : r.abort();
  });
  await asOwner(page);
  await page.goto('/reports?project_id=one');
  const message = page.getByRole('complementary', {name:'Report limitations'});
  await expect(message).toContainText(warning);
  await expect(page.getByText(/No competitor sources in this run/)).toBeVisible();
  await expect(page.getByText('Unverified', {exact:true})).toHaveCount(2);
  for (const item of items) {
    await expect(page.getByRole('button',{name:'Review '+item.title,exact:true})).toHaveCount(1);
  }
  for(const width of [320,390,639,640,767,768,1024,1280,1440]) {
    await page.setViewportSize({width,height:844});
    const main=page.getByRole('main');
    expect(await main.evaluate(el=>el.scrollWidth-el.clientWidth), 'Main width at '+width).toBe(0);
    expect(await message.evaluate(el=>el.clientWidth>=el.scrollWidth && el.clientHeight>=el.scrollHeight),'Warning at '+width).toBe(true);
    const labels=page.getByRole('region',{name:'Sitemap competitive analysis'}).locator('dt');
    expect(await labels.evaluateAll(els=>els.filter(el=>el.scrollWidth>el.clientWidth).map(el=>el.textContent)), 'Labels at '+width).toEqual([]);
  }
});

test('Home shows a single project, its ranked queries and links to the selected report', async ({page}) => {
  const csv = 'Query,Page,Clicks,Impressions,Position,Start,End\n' +
    'second,https://example.org/b,2,22,4,2026-03-01,2026-03-31\n' +
    'first,https://example.org/a,1,100,6,2026-03-01,2026-03-31';
  const data = (id: string) => ({
    admin:true, scheduler:true, google:true, sites:[], projectSites:[],
    links:{gsc:{target:'https://example.org', enabled:true, data: id === 'a' ? csv : csv.replace('first','other')}}
  });
  const fixtures: Record<string,unknown> = {
    '/notifications':{notifications:[],unread:0,total:0},
    '/projects':[{id:'a',name:'Test workspace',domain_count:1},{id:'b',name:'Other project',domain_count:2}],
    '/gaps/a/stats': {total:0,open:0,acknowledged:0,resolved:0},
    '/gaps/b/stats': {total:3,open:2,acknowledged:0,resolved:1},
    '/competitors/a':[], '/competitors/b':[],
    '/marketing/a':data('a'), '/marketing/b':data('b'),
    '/gaps/b':{total:0,gaps:[]},
  };
  await page.route('**/api/v1/**',r => {
    const key = new URL(r.request().url()).pathname.replace('/api/v1','');
    return key in fixtures ? r.fulfill({json:fixtures[key]}) : r.fulfill({status:404,json:{}});
  });
  await asOwner(page);
  await page.setViewportSize({width:1061,height:650});
  await page.goto('/');
  const title = page.getByRole('heading', {level:1});
  await expect(title).toHaveText('Test workspace');
  await expect(page.getByText('Content Intelligence', {exact:true})).toHaveCount(1);
  await expect(page.locator('header')).toHaveCount(0);
  await expect(page.locator('tbody tr').first()).toContainText('first');
  await expect(page.getByRole('link',{name:/Open gaps/})).toContainText('0');
  await page.getByLabel('Switch project').selectOption('b');
  await expect(title).toHaveText('Other project');
  await expect(page.locator('tbody tr').first()).toContainText('other');
  await expect(page.getByRole('link',{name:/Open gaps/})).toContainText('2');
  await expect(page.getByRole('link',{name:/Competitors 0/})).toHaveAttribute('href','/competitors?project_id=b');
  const account = page.getByRole('button',{name:'Account',exact:true});
  await page.getByRole('button',{name:'Notifications'}).click();
  await expect(page.getByText('No unread notifications')).toBeInViewport();
  await page.keyboard.press('Escape');
  await expect(account).toBeInViewport();
  await page.setViewportSize({width:320,height:680});
  await expect(page.locator('tbody tr').first()).toBeInViewport();
  await expect.poll(() => page.getByRole('main').evaluate(el => el.scrollWidth-el.clientWidth)).toBe(0);
  await page.getByRole('link',{name:'Review search queries'}).click();
  await expect(page.getByRole('combobox',{name:'Project',exact:true})).toHaveValue('b');
  await expect(page.getByRole('button',{name:'other',exact:true})).toBeVisible();
  await page.getByRole('button',{name:'Navigation',exact:true}).click();
  await page.getByRole('link',{name:'Home',exact:true}).click();
  await expect(title).toHaveText('Test workspace');
  await expect(page.getByRole('button',{name:'Navigation',exact:true})).toHaveAttribute('aria-expanded','false');
});


test('Single-project Home handles missing reports, retry, and sign out from Account', async ({page}) => {
  const name = 'LongProjectName'.repeat(7);
  let signedIn = true;
  let ready = false;
  await page.route('**/api/v1/**',r => {
    const path = new URL(r.request().url()).pathname.replace('/api/v1','');
    if (path === '/account/logout' && r.request().method() === 'POST') {
      signedIn = false;
      return r.fulfill({ json:{ ok:true } });
    }
    const fixtures: Record<string,unknown> = {
      '/account':signedIn ? {account:{email:'test@example.invalid',workspace:name,role:'owner',ai:false}} : {setup:false},
      '/notifications':{notifications:[],unread:0,total:0},
      '/projects':[{id:'test',name,domain_count:1}],
      '/gaps/test/stats':{total:0,open:0,acknowledged:0,resolved:0},
      '/competitors/test':[],
    };
    if (path === '/marketing/test' && ready) return r.fulfill({json:{links:{}}});
    return path in fixtures ? r.fulfill({json:fixtures[path]}) : r.fulfill({status:403,json:{}});
  });
  await page.setViewportSize({width:1061,height:650});
  await page.goto('/');
  await expect(page.getByText(name,{exact:true})).toHaveCount(1);
  await expect(page.getByRole('combobox')).toHaveCount(0);
  await expect(page.getByRole('main').getByRole('alert')).toContainText('Could not load search data');
  ready = true;
  await page.getByRole('button',{name:'Retry',exact:true}).click();
  await expect(page.getByRole('link',{name:'Manage sources'})).toHaveAttribute('href','/search');
  for (const width of [1061,768,767,390,320]) {
    await page.setViewportSize({width,height:650});
    await expect.poll(() => page.getByRole('main').evaluate(el => el.scrollWidth-el.clientWidth)).toBe(0);
    await expect(page.getByRole('button',{name:'Account',exact:true})).toBeInViewport();
  }
  await page.getByRole('button',{name:'Account',exact:true}).click();
  const panel = page.getByRole('dialog',{name:'My account'});
  await expect(panel.getByText(name,{exact:true})).toBeVisible();
  await panel.getByRole('button',{name:'Sign out',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Welcome back'})).toBeVisible();
  expect(signedIn).toBe(false);
});

