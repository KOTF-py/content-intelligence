import { api } from './client';

export interface Project {
  id: string;
  name: string;
  description: string;
  org_id: string;
  created_at: string;
  domain_count: number;
}

export interface Domain {
  id: string;
  url: string;
  sitemap_url: string | null;
  crawl_delay_seconds: number | null;
  crawl_robots_policy: 'respect' | 'ignore' | 'block_all';
  crawl_max_concurrency: number;
  page_count: number;
  last_crawl: string | null;
  crawl_status: string;
}

export type ProjectMemberRole = 'viewer' | 'contributor' | 'editor' | 'admin';

export interface ProjectMember {
  id: string;
  project_id: string;
  user_id: string;
  email: string | null;
  display_name: string | null;
  role: ProjectMemberRole;
  created_by_user_id: string | null;
  updated_by_user_id: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface IngestedDocument {
  page_id: string;
  domain_id: string;
  domain_url: string;
  url: string;
  title: string | null;
  word_count: number | null;
  source_type: string;
  source_label: string | null;
  source_trust_label: string;
  retention_policy: string;
  retention_expires_at: string | null;
  legal_hold: boolean;
  created_by_user_id: string | null;
  updated_by_user_id: string | null;
  rag_added_at: string | null;
  ingest_job_id: string | null;
  document_source_id: string | null;
  source_filename: string | null;
  source_content_type: string | null;
  source_byte_size: number | null;
  source_sha256: string | null;
  source_storage_backend: string | null;
  source_created_by_user_id: string | null;
  source_created_at: string | null;
  source_updated_by_user_id: string | null;
  source_updated_at: string | null;
  source_extraction_status: string | null;
  source_extraction_method: string | null;
  source_extraction_error: string | null;
  chunk_count: number;
  last_indexed_at: string | null;
  sitemap_url: string | null;
  sitemap_lastmod: string | null;
  sitemap_changefreq: string | null;
  sitemap_priority: number | null;
  crawled_at: string | null;
  published_at: string | null;
}

export interface RagDocumentSearchSource {
  url: string;
  heading_path: string;
  score: number;
  content_snippet: string | null;
  page_id: string | null;
  source_type: string | null;
  source_label: string | null;
  source_trust_label: string | null;
  created_by_user_id: string | null;
  updated_by_user_id: string | null;
  ingest_job_id: string | null;
  document_source_id: string | null;
  source_sha256: string | null;
  source_storage_backend: string | null;
  source_created_by_user_id: string | null;
  source_created_at: string | null;
  source_updated_by_user_id: string | null;
  source_updated_at: string | null;
  source_extraction_status: string | null;
  source_extraction_method: string | null;
}

export interface RagDocumentSearchResponse {
  query: string;
  context: string;
  sources: RagDocumentSearchSource[];
  result_count: number;
}

export interface DocumentEvent {
  id: string;
  project_id: string;
  page_id: string | null;
  document_source_id: string | null;
  retry_of_document_event_id: string | null;
  actor_user_id: string | null;
  event_type: string;
  event_metadata: Record<string, unknown>;
  created_at: string | null;
}

export type DocumentRetentionApprovalStatus = 'pending' | 'approved' | 'rejected' | 'consumed';

export interface DocumentRetentionApproval {
  id: string;
  project_id: string;
  page_id: string | null;
  document_source_id: string | null;
  status: DocumentRetentionApprovalStatus;
  requested_by_user_id: string;
  reviewed_by_user_id: string | null;
  consumed_by_user_id: string | null;
  request_reason: string;
  review_note: string | null;
  approval_reference: string | null;
  retention_block_reason: string | null;
  document_title: string | null;
  document_url: string | null;
  request_metadata: Record<string, unknown>;
  created_at: string | null;
  updated_at: string | null;
  reviewed_at: string | null;
  consumed_at: string | null;
}

export interface SourceCleanupRetryResponse {
  status: 'retried';
  source_storage_deleted: boolean;
  retry_of_document_event_id: string;
  event: DocumentEvent;
}

export interface RetentionCleanupResponse {
  status: 'dry_run' | 'queued';
  task_id: string | null;
  dry_run: boolean;
  matched?: number;
  deleted?: number;
  failed?: number;
  limit?: number;
  candidates?: Array<{
    page_id: string;
    project_id: string;
    domain_id: string;
    url: string;
    title: string | null;
    source_type: string;
    retention_policy: string;
    retention_expires_at: string | null;
    document_source_id: string | null;
    storage_backend: string | null;
  }>;
  errors?: Array<{ page_id: string; error: string | null }>;
}

export interface DeleteDocumentResponse {
  page_id: string;
  deleted: boolean;
  deleted_chunks: number;
  document_source_deleted: boolean;
  source_storage_deleted: boolean;
  retention_override: boolean;
  retention_block_reason: string | null;
  deleted_by_user_id: string;
}

export interface IngestResponse {
  page_id: string;
  chunks: number;
  word_count: number;
  ingest_job_id: string | null;
  document_source_id: string | null;
  operation: string | null;
  stale_chunks_deleted: number;
  rag_added_at: string | null;
  created_by_user_id: string | null;
  updated_by_user_id: string | null;
  source_created_by_user_id: string | null;
  source_created_at: string | null;
  source_updated_by_user_id: string | null;
  source_updated_at: string | null;
  source_storage_backend: string | null;
  source_sha256: string | null;
  source_byte_size: number | null;
  source_extraction_status: string | null;
  source_extraction_method: string | null;
}

export interface CrawlRun {
  id: string;
  domain_id: string;
  ingest_job_id: string;
  task_id: string | null;
  status: string;
  initiated_by_user_id: string | null;
  retry_of_run_id: string | null;
  scheduled_url_count: number;
  processed_url_count: number;
  pending_url_count: number;
  running_url_count: number;
  skipped_url_count: number;
  failed_url_count: number;
  pages_crawled: number;
  chunks_created: number;
  last_url: string | null;
  last_error: string | null;
  queued_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  stale_at: string | null;
  updated_at: string | null;
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

function boundedInteger(value: number, min: number, max: number) {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.trunc(value)));
}

function paginationQuery(skip: number, limit: number, maxLimit: number) {
  const search = new URLSearchParams();
  search.set('skip', String(boundedInteger(skip, 0, Number.MAX_SAFE_INTEGER)));
  search.set('limit', String(boundedInteger(limit, 1, maxLimit)));
  return search.toString();
}

export const projectsApi = {
  list: () => api.get<Project[]>('/api/v1/projects'),
  get: (id: string) => api.get<Project>(`/api/v1/projects/${pathSegment(id)}`),
  create: (data: { name: string; description?: string }) => api.post<Project>('/api/v1/projects', data),
  delete: (id: string) => api.delete(`/api/v1/projects/${pathSegment(id)}`),
  listMembers: (projectId: string) =>
    api.get<ProjectMember[]>(`/api/v1/projects/${pathSegment(projectId)}/members`),
  addMember: (
    projectId: string,
    data: { user_id: string; email?: string | null; display_name?: string | null; role?: ProjectMemberRole }
  ) => api.post<ProjectMember>(`/api/v1/projects/${pathSegment(projectId)}/members`, data),
  updateMember: (
    projectId: string,
    memberId: string,
    data: { email?: string | null; display_name?: string | null; role?: ProjectMemberRole }
  ) => api.patch<ProjectMember>(
    `/api/v1/projects/${pathSegment(projectId)}/members/${pathSegment(memberId)}`,
    data
  ),
  deleteMember: (projectId: string, memberId: string) =>
    api.delete(`/api/v1/projects/${pathSegment(projectId)}/members/${pathSegment(memberId)}`),
  listDomains: (projectId: string) => api.get<Domain[]>(`/api/v1/projects/${pathSegment(projectId)}/domains`),
  addDomain: (projectId: string, data: {
    url: string;
    sitemap_url?: string;
    crawl_delay_seconds?: number | null;
    crawl_robots_policy?: Domain['crawl_robots_policy'];
    crawl_max_concurrency?: number;
  }) =>
    api.post(`/api/v1/projects/${pathSegment(projectId)}/domains`, data),
  updateDomain: (
    projectId: string,
    domainId: string,
    data: {
      sitemap_url?: string | null;
      crawl_delay_seconds?: number | null;
      crawl_robots_policy?: Domain['crawl_robots_policy'];
      crawl_max_concurrency?: number;
    }
  ) => api.patch<Domain>(
    `/api/v1/projects/${pathSegment(projectId)}/domains/${pathSegment(domainId)}`,
    data
  ),
  listDocuments: (projectId: string, skip = 0, limit = 100) =>
    api.get<{ documents: IngestedDocument[]; total: number }>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents?${paginationQuery(skip, limit, 500)}`
    ),
  searchDocuments: (projectId: string, query: string, limit = 5) => {
    const search = new URLSearchParams();
    search.set('q', query);
    search.set('limit', String(boundedInteger(limit, 1, 20)));
    return api.get<RagDocumentSearchResponse>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/search?${search.toString()}`
    );
  },
  deleteDocument: (projectId: string, pageId: string) =>
    api.delete<DeleteDocumentResponse>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}`
    ),
  deleteDocumentWithRetentionOverride: (
    projectId: string,
    pageId: string,
    data: { override_reason: string; approval_reference?: string | null }
  ) => api.delete<DeleteDocumentResponse>(
    `/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}`,
    {
      override_retention: true,
      override_reason: data.override_reason,
      approval_reference: data.approval_reference ?? null,
    }
  ),
  cleanupExpiredDocuments: (
    projectId: string,
    data: { dry_run?: boolean; limit?: number } = {}
  ) => api.post<RetentionCleanupResponse>(
    `/api/v1/ingest/${pathSegment(projectId)}/documents/retention-cleanup`,
    data
  ),
  listDocumentEvents: (projectId: string, pageId: string, skip = 0, limit = 50) =>
    api.get<{ events: DocumentEvent[]; total: number }>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}/events?${paginationQuery(skip, limit, 200)}`
    ),
  listFailedDocumentSourceCleanups: (projectId: string, skip = 0, limit = 25) =>
    api.get<{ events: DocumentEvent[]; total: number }>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/events/failed-source-cleanups?${paginationQuery(skip, limit, 100)}`
    ),
  listRetentionApprovalRequests: (
    projectId: string,
    params: { status?: DocumentRetentionApprovalStatus; page_id?: string; limit?: number } = {}
  ) => {
    const search = new URLSearchParams();
    if (params.status) search.set('status', params.status);
    if (params.page_id) search.set('page_id', params.page_id);
    if (params.limit !== undefined) search.set('limit', String(boundedInteger(params.limit, 1, 200)));
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return api.get<{ approvals: DocumentRetentionApproval[]; total: number }>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/retention-approval-requests${suffix}`
    );
  },
  createRetentionApprovalRequest: (
    projectId: string,
    pageId: string,
    data: { reason: string; approval_reference?: string | null }
  ) =>
    api.post<DocumentRetentionApproval>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}/retention-approval-requests`,
      data
    ),
  reviewRetentionApprovalRequest: (
    projectId: string,
    approvalId: string,
    data: { status: 'approved' | 'rejected'; note?: string | null }
  ) =>
    api.patch<DocumentRetentionApproval>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/retention-approval-requests/${pathSegment(approvalId)}`,
      data
    ),
  retryDocumentSourceCleanup: (projectId: string, eventId: string) =>
    api.post<SourceCleanupRetryResponse>(
      `/api/v1/ingest/${pathSegment(projectId)}/documents/events/${pathSegment(eventId)}/retry-source-cleanup`,
      {}
    ),
  downloadDocumentSource: (projectId: string, pageId: string) =>
    api.download(`/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}/source`),
  reindexDocument: (projectId: string, pageId: string) =>
    api.post<IngestResponse>(`/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}/reindex`, {}),
  updateDocumentTrust: (projectId: string, pageId: string, sourceTrustLabel: string) =>
    api.patch(`/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}/trust`, {
      source_trust_label: sourceTrustLabel,
    }),
  updateDocumentRetention: (
    projectId: string,
    pageId: string,
    data: { retention_policy?: string | null; retention_expires_at?: string | null; legal_hold?: boolean }
  ) => api.patch(`/api/v1/ingest/${pathSegment(projectId)}/documents/${pathSegment(pageId)}/retention`, data),
  listCrawlRuns: (projectId: string, limit = 10) =>
    api.get<CrawlRun[]>(
      `/api/v1/ingest/${pathSegment(projectId)}/crawl-runs?limit=${boundedInteger(limit, 1, 100)}`
    ),
  retryCrawlRun: (projectId: string, crawlRunId: string) =>
    api.post<{ task_id: string }>(`/api/v1/ingest/${pathSegment(projectId)}/crawl-runs/${pathSegment(crawlRunId)}/retry`, {}),
};
