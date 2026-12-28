import { beforeEach, describe, expect, it, vi } from 'vitest';
import { adminApi } from '@/lib/api/admin';
import { competitorsApi } from '@/lib/api/competitors';
import { coverageApi } from '@/lib/api/coverage';
import { notificationsApi } from '@/lib/api/notifications';
import { seoApi } from '@/lib/api/seo';
import { strategyApi } from '@/lib/api/strategy';
import { tasksApi } from '@/lib/api/tasks';
import { api } from '@/lib/api/client';

vi.mock('@/lib/api/client', () => ({
  api: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
    download: vi.fn(),
  },
}));

describe('enterprise API URL construction', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('encodes competitor and sitemap-analysis paths', () => {
    competitorsApi.update('project/1', 'competitor/2?tab=sitemap', {
      sitemap_url: 'https://competitor.example/sitemap.xml',
    });
    competitorsApi.analyze('project/1', 'competitor/2?tab=sitemap');
    competitorsApi.comparison('project/1');

    expect(api.patch).toHaveBeenCalledWith(
      '/api/v1/competitors/project%2F1/competitor%2F2%3Ftab%3Dsitemap',
      { sitemap_url: 'https://competitor.example/sitemap.xml' }
    );
    expect(api.post).toHaveBeenCalledWith(
      '/api/v1/competitors/project%2F1/competitor%2F2%3Ftab%3Dsitemap/analyze'
    );
    expect(api.get).toHaveBeenCalledWith('/api/v1/competitors/project%2F1/comparison');
  });

  it('encodes strategy, review activity, and report paths with bounded pagination', () => {
    strategyApi.runs('project/1', 999);
    strategyApi.list('project/1', {
      strategyRunId: 'run/1',
      recommendationId: 'rec/2?view=activity',
    });
    strategyApi.events('project/1', 'rec/2?view=activity', -5, 500);
    strategyApi.updateStatus('project/1', 'rec/2?view=activity', 'in_progress', 'Owner accepted');
    strategyApi.fullReport('project/1');
    strategyApi.exportCsv('project/1');

    expect(api.get).toHaveBeenNthCalledWith(1, '/api/v1/strategy/project%2F1/runs?limit=100');
    expect(api.get).toHaveBeenNthCalledWith(
      2,
      '/api/v1/strategy/project%2F1/recommendations?strategy_run_id=run%2F1&recommendation_id=rec%2F2%3Fview%3Dactivity'
    );
    expect(api.get).toHaveBeenNthCalledWith(
      3,
      '/api/v1/strategy/project%2F1/recommendations/rec%2F2%3Fview%3Dactivity/events?skip=0&limit=200'
    );
    expect(api.patch).toHaveBeenCalledWith(
      '/api/v1/strategy/project%2F1/recommendations/rec%2F2%3Fview%3Dactivity?status=in_progress&note=Owner+accepted'
    );
    expect(api.get).toHaveBeenNthCalledWith(4, '/api/v1/reports/project%2F1/full');
    expect(api.download).toHaveBeenCalledWith('/api/v1/reports/project%2F1/csv');
  });

  it('encodes admin project and org paths while bounding ops limits', () => {
    adminApi.getAuditEvents({
      orgId: 'org/1',
      projectId: 'project/1',
      eventType: 'document_storage_orphan_delete',
      actorUserId: 'user/1',
      skip: -1,
      limit: 999,
    });
    adminApi.getProjectDocumentIntegrity('project/1', 999, true, true);
    adminApi.cleanupProjectDocumentStorageTemporaryOrphans('project/1', {
      minAgeSeconds: 1,
      limit: 999,
    });
    adminApi.updateEntitlement('org/1', { plan: 'enterprise' });
    adminApi.updateProjectBillingOverride('project/1', { billing_mode_override: 'disabled' });

    expect(api.get).toHaveBeenNthCalledWith(
      1,
      '/api/v1/admin/audit-events?org_id_filter=org%2F1&project_id=project%2F1&event_type=document_storage_orphan_delete&actor_user_id=user%2F1&skip=0&limit=200'
    );
    expect(api.get).toHaveBeenNthCalledWith(
      2,
      '/api/v1/admin/projects/project%2F1/documents/integrity?limit=500&include_ok=true&include_orphans=true'
    );
    expect(api.post).toHaveBeenCalledWith(
      '/api/v1/admin/projects/project%2F1/documents/storage-temporary-orphans/cleanup',
      { min_age_seconds: 60, limit: 200 }
    );
    expect(api.patch).toHaveBeenNthCalledWith(
      1,
      '/api/v1/admin/organizations/org%2F1/entitlement',
      { plan: 'enterprise' }
    );
    expect(api.patch).toHaveBeenNthCalledWith(
      2,
      '/api/v1/admin/projects/project%2F1/billing-override',
      { billing_mode_override: 'disabled' }
    );
  });

  it('encodes coverage, ontology, and SEO project paths', () => {
    coverageApi.analyze('project/1');
    coverageApi.getOntology('project/1?tree=true');
    seoApi.enrich('project/1');
    seoApi.opportunities('project/1?source=seo');

    expect(api.post).toHaveBeenNthCalledWith(1, '/api/v1/coverage/project%2F1/analyze');
    expect(api.get).toHaveBeenNthCalledWith(1, '/api/v1/ontology/project%2F1%3Ftree%3Dtrue');
    expect(api.post).toHaveBeenNthCalledWith(2, '/api/v1/seo/project%2F1/enrich');
    expect(api.get).toHaveBeenNthCalledWith(2, '/api/v1/seo/project%2F1%3Fsource%3Dseo/opportunities');
  });

  it('encodes task and notification paths with bounded list/reconcile limits', () => {
    tasksApi.list({ project_id: 'project/1', status: 'FAILURE', skip: -1, limit: 999 });
    tasksApi.getStatus('task/1?source=poll');
    tasksApi.retry('task/1?source=poll');
    tasksApi.reconcileStale({ project_id: 'project/1', include_pending: true, limit: 999 });
    notificationsApi.list({ project_id: 'project/1', include_read: true, skip: -5, limit: 999 });
    notificationsApi.markRead('notification/1?read=true');
    notificationsApi.markAllRead('project/1');

    expect(api.get).toHaveBeenNthCalledWith(
      1,
      '/api/v1/tasks?project_id=project%2F1&status=FAILURE&skip=0&limit=100'
    );
    expect(api.get).toHaveBeenNthCalledWith(2, '/api/v1/tasks/task%2F1%3Fsource%3Dpoll');
    expect(api.post).toHaveBeenNthCalledWith(1, '/api/v1/tasks/task%2F1%3Fsource%3Dpoll/retry', {});
    expect(api.post).toHaveBeenNthCalledWith(
      2,
      '/api/v1/tasks/reconcile-stale?project_id=project%2F1&include_pending=true&limit=500',
      {}
    );
    expect(api.get).toHaveBeenNthCalledWith(
      3,
      '/api/v1/notifications?project_id=project%2F1&include_read=true&skip=0&limit=100'
    );
    expect(api.patch).toHaveBeenCalledWith('/api/v1/notifications/notification%2F1%3Fread%3Dtrue/read', {});
    expect(api.post).toHaveBeenNthCalledWith(
      3,
      '/api/v1/notifications/mark-all-read?project_id=project%2F1',
      {}
    );
  });
});
