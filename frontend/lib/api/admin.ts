import { api } from './client';

export interface AdminOverview {
  total_organizations: number;
  total_projects: number;
  plan_breakdown: Record<string, number>;
}

export type DeploymentPostureStatus = 'ok' | 'warn' | 'fail' | 'info' | string;

export interface DeploymentPostureFinding {
  level: 'fail' | 'warn' | 'pass' | string;
  code: string;
  message: string;
  detail: string | null;
}

export interface DeploymentPostureItem {
  key: string;
  label: string;
  value: string;
  status: DeploymentPostureStatus;
  detail: string | null;
}

export interface DeploymentPostureSection {
  key: string;
  label: string;
  items: DeploymentPostureItem[];
}

export interface DeploymentPosture {
  profile: string;
  ok: boolean;
  summary: Record<string, number>;
  sections: DeploymentPostureSection[];
  findings: DeploymentPostureFinding[];
}

export interface OrgInfo {
  org_id: string;
  project_count: number;
  first_project: string | null;
  subscription: {
    plan: string;
    status: string;
    billing_source: string;
    contract_label: string | null;
    notes: string | null;
  } | null;
}

export interface OrganizationEntitlement {
  org_id: string;
  plan: 'free' | 'pro' | 'enterprise';
  status: 'active' | 'trialing' | 'canceled' | 'past_due';
  billing_source: 'internal_contract' | 'stripe' | string;
  contract_label: string | null;
  notes: string | null;
}

export interface PlatformUsage {
  period_month: string;
  period_day: string;
  metrics: Record<string, number>;
}

export interface ProjectUsageDetail {
  project_id: string;
  project_name: string;
  org_id: string;
  limit: number;
  usage: Array<{
    metric: string;
    period: string;
    count: number;
    updated_at: string | null;
  }>;
  totals_by_metric: Record<string, number>;
}

export interface DocumentIntegritySource {
  document_source_id: string;
  page_id: string | null;
  filename: string | null;
  source_label: string | null;
  created_by_user_id: string | null;
  source_created_at: string | null;
  updated_by_user_id: string | null;
  source_updated_at: string | null;
  vector_chunk_count: number;
  vector_last_indexed_at: string | null;
  vector_status: 'ok' | 'missing' | 'missing_page' | 'not_checked' | 'not_indexable' | 'stale' | string;
  storage_backend: string;
  storage_bucket: string | null;
  storage_key: string | null;
  expected_byte_size: number;
  actual_byte_size: number | null;
  expected_sha256: string;
  actual_sha256: string | null;
  status: 'ok' | 'missing' | 'corrupt' | 'error' | string;
  error: string | null;
  repairable: boolean;
  repair_action: 'reindex' | string | null;
  repair_endpoint: string | null;
}

export interface DocumentStorageOrphan {
  storage_backend: string;
  storage_key: string;
  storage_bucket: string | null;
  byte_size: number | null;
  last_modified: string | null;
  status: 'orphaned' | 'orphaned_temporary_file' | string;
}

export interface ProjectDocumentIntegrity {
  project_id: string;
  project_name: string;
  org_id: string;
  limit: number;
  include_ok: boolean;
  include_orphans: boolean;
  healthy: boolean;
  summary: {
    checked: number;
    ok: number;
    missing: number;
    corrupt: number;
    error: number;
    failed: number;
    failed_retained_sources: number;
    vector_missing: number;
    vector_stale: number;
    orphaned_storage_objects: number;
    orphaned_temporary_files: number;
    failed_source_cleanup_events: number;
  };
  vector_scan_error: string | null;
  orphan_scan_error: string | null;
  sources_truncated: boolean;
  orphaned_storage_objects_truncated: boolean;
  orphaned_storage_objects: DocumentStorageOrphan[];
  sources: DocumentIntegritySource[];
}

export interface DocumentStorageOrphanDeleteResult {
  project_id: string;
  org_id: string;
  storage_backend: string;
  storage_key: string;
  storage_bucket: string | null;
  source_storage_deleted: boolean;
  audit_event_id: string | null;
}

export interface DocumentStorageTemporaryCleanupResult {
  project_id: string;
  org_id: string;
  storage_backend: string;
  min_age_seconds: number;
  limit: number;
  scanned: number;
  eligible: number;
  deleted: number;
  already_missing: number;
  skipped_recent: number;
  skipped_referenced: number;
  failed: number;
  deleted_keys: string[];
  already_missing_keys: string[];
  skipped_recent_keys: string[];
  skipped_referenced_keys: string[];
  errors: Array<{ storage_key: string; error: string }>;
  audit_event_id: string | null;
}

export interface ProjectBillingOverride {
  project_id: string;
  org_id: string;
  billing_mode_override: 'disabled' | 'stripe' | 'internal_contract' | null;
  billing_plan_override: 'free' | 'pro' | 'enterprise' | null;
  notes: string | null;
  updated_by_user_id: string | null;
  updated_at: string | null;
}

export interface AdminAuditEvent {
  id: string;
  org_id: string;
  project_id: string | null;
  actor_user_id: string | null;
  event_type: string;
  event_metadata: Record<string, unknown>;
  created_at: string | null;
}

export interface AdminProject {
  id: string;
  name: string;
  org_id: string;
  created_at: string | null;
  billing_mode: 'disabled' | 'stripe' | 'internal_contract';
  configured_billing_mode: 'disabled' | 'stripe' | 'internal_contract';
  billing_scope: 'organization' | 'project';
  payment_gateway_enabled: boolean;
  plan: 'free' | 'pro' | 'enterprise' | string;
  billing_mode_override: 'disabled' | 'stripe' | 'internal_contract' | null;
  billing_plan_override: 'free' | 'pro' | 'enterprise' | null;
  billing_override_notes: string | null;
  billing_override_updated_by_user_id: string | null;
  billing_override_updated_at: string | null;
  usage: {
    api_calls_today: number;
    pages_this_month: number;
  };
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

function boundedInteger(value: number, min: number, max: number) {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.trunc(value)));
}

export const adminApi = {
  getOverview: () => api.get<AdminOverview>('/api/v1/admin/overview'),
  getDeploymentPosture: () => api.get<DeploymentPosture>('/api/v1/admin/deployment-posture'),
  getOrganizations: () => api.get<{ organizations: OrgInfo[]; can_edit_entitlements: boolean }>('/api/v1/admin/organizations'),
  getProjects: (orgId?: string) =>
    api.get<{ projects: AdminProject[] }>(
      orgId ? `/api/v1/admin/projects?org_id_filter=${encodeURIComponent(orgId)}` : '/api/v1/admin/projects'
    ),
  getUsage: () => api.get<PlatformUsage>('/api/v1/admin/usage'),
  getAuditEvents: (params: {
    orgId?: string;
    projectId?: string;
    eventType?: string;
    actorUserId?: string;
    skip?: number;
    limit?: number;
  } = {}) => {
    const search = new URLSearchParams();
    if (params.orgId) search.set('org_id_filter', params.orgId);
    if (params.projectId) search.set('project_id', params.projectId);
    if (params.eventType) search.set('event_type', params.eventType);
    if (params.actorUserId) search.set('actor_user_id', params.actorUserId);
    if (params.skip !== undefined) search.set('skip', String(boundedInteger(params.skip, 0, Number.MAX_SAFE_INTEGER)));
    if (params.limit !== undefined) search.set('limit', String(boundedInteger(params.limit, 1, 200)));
    const query = search.toString();
    return api.get<{ events: AdminAuditEvent[]; total: number }>(
      query ? `/api/v1/admin/audit-events?${query}` : '/api/v1/admin/audit-events'
    );
  },
  getProjectUsage: (projectId: string, limit = 24) =>
    api.get<ProjectUsageDetail>(
      `/api/v1/admin/projects/${pathSegment(projectId)}/usage?limit=${boundedInteger(limit, 1, 100)}`
    ),
  getProjectDocumentIntegrity: (projectId: string, limit = 100, includeOk = false, includeOrphans = true) => {
    const search = new URLSearchParams({
      limit: String(boundedInteger(limit, 1, 500)),
      include_ok: includeOk ? 'true' : 'false',
      include_orphans: includeOrphans ? 'true' : 'false',
    });
    return api.get<ProjectDocumentIntegrity>(
      `/api/v1/admin/projects/${pathSegment(projectId)}/documents/integrity?${search.toString()}`
    );
  },
  deleteProjectDocumentStorageOrphan: (projectId: string, object: DocumentStorageOrphan) =>
    api.post<DocumentStorageOrphanDeleteResult>(
      `/api/v1/admin/projects/${pathSegment(projectId)}/documents/storage-orphans/delete`,
      {
        storage_backend: object.storage_backend,
        storage_bucket: object.storage_bucket,
        storage_key: object.storage_key,
      }
    ),
  cleanupProjectDocumentStorageTemporaryOrphans: (
    projectId: string,
    options: { minAgeSeconds?: number; limit?: number } = {}
  ) =>
    api.post<DocumentStorageTemporaryCleanupResult>(
      `/api/v1/admin/projects/${pathSegment(projectId)}/documents/storage-temporary-orphans/cleanup`,
      {
        min_age_seconds: boundedInteger(options.minAgeSeconds ?? 3600, 60, 604800),
        limit: boundedInteger(options.limit ?? 50, 1, 200),
      }
    ),
  updateEntitlement: (
    orgId: string,
    data: {
      plan: 'free' | 'pro' | 'enterprise';
      status?: 'active' | 'trialing' | 'canceled' | 'past_due';
      contract_label?: string | null;
      notes?: string | null;
    }
  ) => api.patch<OrganizationEntitlement>(`/api/v1/admin/organizations/${pathSegment(orgId)}/entitlement`, data),
  updateProjectBillingOverride: (
    projectId: string,
    data: {
      billing_mode_override?: 'disabled' | 'stripe' | 'internal_contract' | null;
      billing_plan_override?: 'free' | 'pro' | 'enterprise' | null;
      notes?: string | null;
    }
  ) => api.patch<ProjectBillingOverride>(`/api/v1/admin/projects/${pathSegment(projectId)}/billing-override`, data),
};
