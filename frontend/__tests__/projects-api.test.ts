import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '@/lib/api/client';
import { projectsApi } from '@/lib/api/projects';

vi.mock('@/lib/api/client', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    download: vi.fn(),
  },
}));

describe('projectsApi URL construction', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('encodes project, member, and domain path segments', () => {
    projectsApi.updateMember('project/1', 'member/2?role=admin', { role: 'editor' });
    projectsApi.updateDomain('project/1', 'domain/2?x=1', { sitemap_url: 'https://example.com/sitemap.xml' });

    expect(api.patch).toHaveBeenNthCalledWith(
      1,
      '/api/v1/projects/project%2F1/members/member%2F2%3Frole%3Dadmin',
      { role: 'editor' }
    );
    expect(api.patch).toHaveBeenNthCalledWith(
      2,
      '/api/v1/projects/project%2F1/domains/domain%2F2%3Fx%3D1',
      { sitemap_url: 'https://example.com/sitemap.xml' }
    );
  });

  it('encodes document inventory paths and bounds pagination', () => {
    projectsApi.listDocuments('project/1?tab=docs', -10, 1000);
    projectsApi.searchDocuments('project/1?tab=docs', 'retention proof & citations', 999);
    projectsApi.listDocumentEvents('project/1', 'page/2?source=true', 5.8, 999);
    projectsApi.listFailedDocumentSourceCleanups('project/1', Number.NaN, 0);

    expect(api.get).toHaveBeenNthCalledWith(
      1,
      '/api/v1/ingest/project%2F1%3Ftab%3Ddocs/documents?skip=0&limit=500'
    );
    expect(api.get).toHaveBeenNthCalledWith(
      2,
      '/api/v1/ingest/project%2F1%3Ftab%3Ddocs/documents/search?q=retention+proof+%26+citations&limit=20'
    );
    expect(api.get).toHaveBeenNthCalledWith(
      3,
      '/api/v1/ingest/project%2F1/documents/page%2F2%3Fsource%3Dtrue/events?skip=5&limit=200'
    );
    expect(api.get).toHaveBeenNthCalledWith(
      4,
      '/api/v1/ingest/project%2F1/documents/events/failed-source-cleanups?skip=0&limit=1'
    );
  });

  it('encodes document mutation and download paths', () => {
    projectsApi.deleteDocumentWithRetentionOverride('project/1', 'page/2?legal=true', {
      override_reason: 'Legal approved',
      approval_reference: 'LEGAL-42',
    });
    projectsApi.downloadDocumentSource('project/1', 'page/2?download=true');
    projectsApi.retryDocumentSourceCleanup('project/1', 'event/3?retry=1');

    expect(api.delete).toHaveBeenCalledWith(
      '/api/v1/ingest/project%2F1/documents/page%2F2%3Flegal%3Dtrue',
      {
        override_retention: true,
        override_reason: 'Legal approved',
        approval_reference: 'LEGAL-42',
      }
    );
    expect(api.download).toHaveBeenCalledWith(
      '/api/v1/ingest/project%2F1/documents/page%2F2%3Fdownload%3Dtrue/source'
    );
    expect(api.post).toHaveBeenCalledWith(
      '/api/v1/ingest/project%2F1/documents/events/event%2F3%3Fretry%3D1/retry-source-cleanup',
      {}
    );
  });

  it('encodes retention approval and crawl-run paths', () => {
    projectsApi.listRetentionApprovalRequests('project/1', {
      status: 'pending',
      page_id: 'page/2?hold=true',
      limit: 999,
    });
    projectsApi.reviewRetentionApprovalRequest('project/1', 'approval/7?status=pending', {
      status: 'approved',
      note: 'Reviewed',
    });
    projectsApi.listCrawlRuns('project/1', 999);
    projectsApi.retryCrawlRun('project/1', 'crawl/9?failed=true');

    expect(api.get).toHaveBeenNthCalledWith(
      1,
      '/api/v1/ingest/project%2F1/documents/retention-approval-requests?status=pending&page_id=page%2F2%3Fhold%3Dtrue&limit=200'
    );
    expect(api.patch).toHaveBeenCalledWith(
      '/api/v1/ingest/project%2F1/documents/retention-approval-requests/approval%2F7%3Fstatus%3Dpending',
      { status: 'approved', note: 'Reviewed' }
    );
    expect(api.get).toHaveBeenNthCalledWith(
      2,
      '/api/v1/ingest/project%2F1/crawl-runs?limit=100'
    );
    expect(api.post).toHaveBeenCalledWith(
      '/api/v1/ingest/project%2F1/crawl-runs/crawl%2F9%3Ffailed%3Dtrue/retry',
      {}
    );
  });
});
