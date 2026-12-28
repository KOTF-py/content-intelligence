import { asOwner } from './owner';
import { test, expect } from '@playwright/test';

test('coverage waits for the worker and keeps the selected project', async ({ page }) => {
  let phase = 'PENDING';
  let reads = 0;
  let jobs = 0;
  const unexpected: string[] = [];
  await page.route('**/api/**', async (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname.replace('/api/v1/', '');
    if (path === 'projects') return route.fulfill({ json: [{ id: 'one', name: 'One' }, { id: 'two', name: 'Two' }] });
    if (path === 'notifications') return route.fulfill({ json: { notifications: [], total: 0, unread: 0 } });
    if (/^coverage\/(one|two)\/heatmap$/.test(path)) {
      const name = path.split('/')[1] + ' topic';
      return route.fulfill({ json: { total_topics: 1, data: [{ id: 'a', name, depth: 0, parent_id: null, coverage_score: phase === 'SUCCESS' ? 0.8 : 0, content_count: 1 }] } });
    }
    if (path === 'coverage/two/analyze' && req.method() === 'POST') {
      return route.fulfill({ json: { task_id: 'job' + ++jobs, topics_analyzed: 0, results: [] } });
    }
    if (path === 'tasks/job' + jobs) {
      reads++;
      return route.fulfill({ json: { task_id: 'job' + jobs, status: phase, result: { topics_scored: 1 } } });
    }
    unexpected.push(path);
    await route.abort();
  });
  await asOwner(page);
  await page.goto('/coverage?project_id=two');
  const select = page.getByLabel('Project', { exact: true });
  await expect(select).toHaveValue('two');
  await select.selectOption('one');
  await expect(page.getByText('one topic', { exact: true })).toBeVisible();
  await select.selectOption('two');
  await expect(page.getByText('two topic', { exact: true })).toBeVisible();
  for (const width of [320,390,768,1440]) {
    await page.setViewportSize({width,height:844});
    expect(await page.getByRole('main').evaluate(el=>el.scrollWidth-el.clientWidth), 'Coverage width at '+width).toBe(0);
  }
  const button = page.getByRole('button', { name: 'Analyze' });
  await button.click();
  await expect.poll(() => reads).toBeGreaterThan(0);
  await expect(button).toBeDisabled();
  await expect(page.getByText('Topics scored: 1')).toHaveCount(0);
  phase = 'SUCCESS';
  await expect(page.getByText('Topics scored: 1')).toBeVisible();
  await expect(page.getByText('80%', { exact: true })).toBeVisible();
  phase = 'REVOKED';
  await button.click();
  await expect(page.getByText(/Task failed or was cancelled/)).toBeVisible();
  await expect(button).toBeEnabled();
  expect(jobs).toBe(2);
  expect(unexpected).toEqual([]);
});
