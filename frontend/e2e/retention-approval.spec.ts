import { asOwner } from './owner';
import { expect, test, type Page, type Route } from '@playwright/test';

const projectId = 'proj-e2e';
const pageId = 'page-protected';
const approvalId = 'approval-e2e-1';
const createdAt = '2026-06-05T10:00:00.000Z';

type JsonRecord = Record<string, unknown>;

type Approval = {
  id: string;
  project_id: string;
  page_id: string;
  document_source_id: string;
  status: 'pending' | 'approved' | 'rejected' | 'consumed';
  requested_by_user_id: string;
  reviewed_by_user_id: string | null;
  consumed_by_user_id: string | null;
  request_reason: string;
  review_note: string | null;
  approval_reference: string | null;
  retention_block_reason: string | null;
  document_title: string;
  document_url: string;
  request_metadata: JsonRecord;
  created_at: string;
  updated_at: string;
  reviewed_at: string | null;
  consumed_at: string | null;
};

function json(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  });
}

async function requestJson(route: Route) {
  const payload = route.request().postData();
  return payload ? JSON.parse(payload) as JsonRecord : {};
}

function protectedDocument() {
  return {
    page_id: pageId,
    domain_id: 'domain-e2e',
    domain_url: 'https://example.com',
    url: 'retention-memo.txt',
    title: 'Regulated Deletion Memo',
    word_count: 480,
    source_type: 'upload',
    source_label: 'retention-memo.txt',
    source_trust_label: 'uploaded_doc',
    retention_policy: 'permanent',
    retention_expires_at: null,
    legal_hold: true,
    created_by_user_id: 'requester-user',
    updated_by_user_id: 'requester-user',
    rag_added_at: createdAt,
    ingest_job_id: 'ingest-e2e',
    document_source_id: 'source-e2e',
    source_filename: 'retention-memo.txt',
    source_content_type: 'text/plain',
    source_byte_size: 4096,
    source_sha256: 'abcdef1234567890abcdef1234567890abcdef1234567890abcdef1234567890',
    source_storage_backend: 's3',
    source_created_by_user_id: 'requester-user',
    source_created_at: createdAt,
    source_extraction_status: 'completed',
    source_extraction_method: 'text_decode:utf-8',
    source_extraction_error: null,
    chunk_count: 4,
    last_indexed_at: createdAt,
    sitemap_url: null,
    sitemap_lastmod: null,
    sitemap_changefreq: null,
    sitemap_priority: null,
    crawled_at: createdAt,
    published_at: null,
  };
}

async function mockRetentionApprovalApis(page: Page) {
  const approvals: Approval[] = [];
  const unexpectedRequests: string[] = [];
  let documentDeleted = false;
  let createApprovalPayload: JsonRecord | null = null;
  let reviewApprovalPayload: JsonRecord | null = null;
  let deletePayload: JsonRecord | null = null;

  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const method = request.method();
    const url = new URL(request.url());
    const path = url.pathname;

    if (method === 'GET' && path === `/api/v1/projects/${projectId}`) {
      return json(route, {
        id: projectId,
        name: 'E2E Retention Project',
        description: 'Browser coverage for regulated retention approvals',
        org_id: 'org-e2e',
        created_at: createdAt,
        domain_count: 1,
      });
    }

    if (method === 'GET' && path === `/api/v1/projects/${projectId}/domains`) {
      return json(route, [{
        id: 'domain-e2e',
        url: 'https://example.com',
        sitemap_url: 'https://example.com/sitemap.xml',
        crawl_delay_seconds: null,
        crawl_robots_policy: 'respect',
        crawl_max_concurrency: 2,
        page_count: 1,
        last_crawl: createdAt,
        crawl_status: 'completed',
      }]);
    }

    if (method === 'GET' && path === `/api/v1/projects/${projectId}/members`) {
      return json(route, [
        {
          id: 'member-requester',
          project_id: projectId,
          user_id: 'requester-user',
          email: 'requester@example.com',
          display_name: 'Requester User',
          role: 'admin',
          created_by_user_id: 'owner-user',
          updated_by_user_id: 'owner-user',
          created_at: createdAt,
          updated_at: createdAt,
        },
        {
          id: 'member-reviewer',
          project_id: projectId,
          user_id: 'reviewer-user',
          email: 'reviewer@example.com',
          display_name: 'Reviewer User',
          role: 'admin',
          created_by_user_id: 'owner-user',
          updated_by_user_id: 'owner-user',
          created_at: createdAt,
          updated_at: createdAt,
        },
      ]);
    }

    if (method === 'GET' && path === `/api/v1/ingest/${projectId}/documents`) {
      return json(route, {
        documents: documentDeleted ? [] : [protectedDocument()],
        total: documentDeleted ? 0 : 1,
      });
    }

    if (method === 'GET' && path === `/api/v1/ingest/${projectId}/documents/retention-approval-requests`) {
      return json(route, {
        approvals,
        total: approvals.length,
      });
    }

    if (method === 'GET' && path === `/api/v1/ingest/${projectId}/documents/events/failed-source-cleanups`) {
      return json(route, {
        events: [],
        total: 0,
      });
    }

    if (method === 'POST' && path === `/api/v1/ingest/${projectId}/documents/${pageId}/retention-approval-requests`) {
      createApprovalPayload = await requestJson(route);
      const approval: Approval = {
        id: approvalId,
        project_id: projectId,
        page_id: pageId,
        document_source_id: 'source-e2e',
        status: 'pending',
        requested_by_user_id: 'requester-user',
        reviewed_by_user_id: null,
        consumed_by_user_id: null,
        request_reason: String(createApprovalPayload.reason),
        review_note: null,
        approval_reference: String(createApprovalPayload.approval_reference || ''),
        retention_block_reason: 'Document is under legal hold',
        document_title: 'Regulated Deletion Memo',
        document_url: 'retention-memo.txt',
        request_metadata: {},
        created_at: createdAt,
        updated_at: createdAt,
        reviewed_at: null,
        consumed_at: null,
      };
      approvals.splice(0, approvals.length, approval);
      return json(route, approval, 201);
    }

    if (
      method === 'PATCH' &&
      path === `/api/v1/ingest/${projectId}/documents/retention-approval-requests/${approvalId}`
    ) {
      reviewApprovalPayload = await requestJson(route);
      const approval = approvals[0];
      approval.status = reviewApprovalPayload.status as Approval['status'];
      approval.review_note = String(reviewApprovalPayload.note || '');
      approval.reviewed_by_user_id = 'reviewer-user';
      approval.reviewed_at = createdAt;
      approval.updated_at = createdAt;
      return json(route, approval);
    }

    if (method === 'DELETE' && path === `/api/v1/ingest/${projectId}/documents/${pageId}`) {
      deletePayload = await requestJson(route);
      const approval = approvals[0];
      if (approval?.status === 'approved' && deletePayload.approval_reference === approval.approval_reference) {
        approval.status = 'consumed';
        approval.consumed_by_user_id = 'requester-user';
        approval.consumed_at = createdAt;
        approval.updated_at = createdAt;
      }
      documentDeleted = true;
      return json(route, {
        page_id: pageId,
        deleted: true,
        deleted_chunks: 4,
        document_source_deleted: true,
        source_storage_deleted: true,
        retention_override: true,
        retention_block_reason: 'Document is under legal hold',
        deleted_by_user_id: 'requester-user',
      });
    }

    if (method === 'GET' && path === `/api/v1/ingest/${projectId}/crawl-runs`) {
      return json(route, []);
    }
    if (method === 'GET' && path === `/api/v1/ontology/${projectId}`) {
      return json(route, { tree: [], total_nodes: 0 });
    }
    if (method === 'GET' && path === `/api/v1/coverage/${projectId}/heatmap`) {
      return json(route, { data: [], total_topics: 0 });
    }
    if (method === 'GET' && path === `/api/v1/gaps/${projectId}`) {
      return json(route, { gaps: [], total: 0 });
    }
    if (method === 'GET' && path === `/api/v1/seo/${projectId}/opportunities`) {
      return json(route, { opportunities: [] });
    }
    if (method === 'GET' && path === `/api/v1/competitors/${projectId}`) {
      return json(route, []);
    }
    if (method === 'GET' && path === `/api/v1/strategy/${projectId}/recommendations`) {
      return json(route, []);
    }
    if (method === 'GET' && path === '/api/v1/notifications') {
      return json(route, { notifications: [], total: 0, unread: 0 });
    }

    unexpectedRequests.push(`${method} ${path}${url.search}`);
    return json(route, { detail: 'Unexpected E2E API request' }, 404);
  });

  return {
    approvals,
    unexpectedRequests,
    getCreateApprovalPayload: () => createApprovalPayload,
    getReviewApprovalPayload: () => reviewApprovalPayload,
    getDeletePayload: () => deletePayload,
  };
}

test('project scroll stops at the last section, including on narrow screens', async ({page}) => {
  await mockRetentionApprovalApis(page);
  await asOwner(page);
  await page.goto('/projects/' + projectId);
  const main = page.getByRole('main');
  const memo = page.getByText('Regulated Deletion Memo');
  await expect(memo).toBeVisible();
  const members = main.locator('section').filter({has:page.getByRole('heading', {name:'Project members'})});
  await expect(members).toBeVisible();
  expect(await page.evaluate(async () => (await document.fonts.load('500 14px Poppins')).length)).toBeGreaterThan(0);
  for (const width of [390, 768, 1061, 1280, 1440]) {
    await page.setViewportSize({width, height: 650});
    await main.evaluate(async el => {
      await document.fonts.ready;
      el.scrollTop = el.scrollHeight;
    });
    await page.mouse.move(width - 60, 560);
    await page.mouse.wheel(0, 1800);
    await expect(main).toBeInViewport();
    const bounds = await main.evaluate(el => ({
      extra: document.documentElement.scrollHeight - window.innerHeight,
      pageScroll: window.scrollY,
      remaining: Math.round(el.scrollHeight - el.clientHeight - el.scrollTop),
    }));
    expect(bounds, 'Project scroll at ' + width).toEqual({extra:0, pageScroll:0, remaining:0});
    await expect(members).toBeInViewport();
  }
});

test('regulated retention approval can be requested, peer-approved, and used for deletion', async ({ page }) => {
  const apiState = await mockRetentionApprovalApis(page);

  await asOwner(page);
  await page.goto(`/projects/${projectId}`);

  await expect(page.getByRole('heading', { name: 'Knowledge Base' })).toBeVisible();
  await expect(page.getByText('Regulated Deletion Memo')).toBeVisible();
  await expect(page.getByText('RAG by Requester User')).toBeVisible();
  await expect(page.getByText(/RAG added .*via Upload/)).toBeVisible();
  await expect(page.getByText(/Source supplied by Requester User/)).toBeVisible();
  await expect(page.getByText('Ingest job ingest-e2e')).toBeVisible();
  await expect(page.getByText('Retained source source-e2e')).toBeVisible();
  await expect(page.getByText('stored in s3 - 4.0 KB - sha256:abcdef1234')).toBeVisible();

  const delay=page.getByLabel(/Delay in seconds/).first();
  await delay.fill('61');
  expect(await delay.evaluate((el: HTMLInputElement)=>el.validity.rangeOverflow)).toBe(true);
  await delay.fill('');
  for (const width of [320,390,768,1440]) {
    await page.setViewportSize({width,height:844});
    expect(await page.getByRole('main').evaluate(el=>el.scrollWidth-el.clientWidth), 'Project width at '+width).toBe(0);
  }
  await page.getByRole('button', { name: /retention override for regulated deletion memo/i }).click();
  await page.getByLabel(/override reason/i).fill('Peer-approved deletion for litigation cleanup');
  await page.getByLabel(/approval reference/i).fill('LEGAL-E2E-42');
  await page.getByRole('button', { name: /request approval/i }).click();

  await expect.poll(apiState.getCreateApprovalPayload).toEqual({
    reason: 'Peer-approved deletion for litigation cleanup',
    approval_reference: 'LEGAL-E2E-42',
  });
  await expect(page.getByText('Retention Approvals')).toBeVisible();
  await expect(page.getByText('Pending', { exact: true })).toBeVisible();

  await page.getByLabel(/review note for regulated deletion memo/i).fill('Second admin approved in browser E2E');
  await page.getByRole('button', { name: /approve retention request approval-e2e-1/i }).click();

  await expect.poll(apiState.getReviewApprovalPayload).toEqual({
    status: 'approved',
    note: 'Second admin approved in browser E2E',
  });
  await expect(page.getByRole('button', { name: /use approved retention request approval-e2e-1/i })).toBeVisible();

  await page.getByRole('button', { name: /use approved retention request approval-e2e-1/i }).click();
  await expect(page.getByLabel(/override reason/i)).toHaveValue('Peer-approved deletion for litigation cleanup');
  await expect(page.getByLabel(/approval reference/i)).toHaveValue('LEGAL-E2E-42');

  page.once('dialog', async (dialog) => {
    expect(dialog.message()).toContain('Override retention and remove "Regulated Deletion Memo"');
    await dialog.accept();
  });
  await page.getByRole('button', { name: /^override$/i }).click();

  await expect.poll(apiState.getDeletePayload).toEqual({
    override_retention: true,
    override_reason: 'Peer-approved deletion for litigation cleanup',
    approval_reference: 'LEGAL-E2E-42',
  });
  expect(apiState.approvals[0].status).toBe('consumed');
  await expect(page.getByText('No documents indexed yet')).toBeVisible();
  expect(apiState.unexpectedRequests).toEqual([]);
});
