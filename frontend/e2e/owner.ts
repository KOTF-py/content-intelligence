import type { Page } from '@playwright/test';

// Register last so only account reads bypass the per-test API fixtures.
export async function asOwner(page: Page) {
  await page.route('**/api/v1/account', route =>
    route.request().method() === 'GET'
      ? route.fulfill({ json: { account: {
          email: 'test@example.invalid', workspace: 'Test workspace', role: 'owner',
          ai: false, generation: 'off', cloud: false, local_embeddings: true,
        } } })
      : route.fallback()
  );
}
