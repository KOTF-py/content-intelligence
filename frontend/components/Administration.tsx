'use client';

import { useEffect, useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  adminApi,
  type AdminAuditEvent,
  type AdminProject,
  type DeploymentPosture,
  type DeploymentPostureItem,
  type DocumentStorageOrphan,
  type OrgInfo,
} from '@/lib/api/admin';
import { projectsApi } from '@/lib/api/projects';
import {
  Loader2,
  Save,
  RotateCcw,
  ChevronDown,
  ChevronRight,
  ShieldAlert,
  ShieldCheck,
  Trash2,
} from 'lucide-react';
import { toast } from 'sonner';

function readableError(error: unknown) {
  return error instanceof Error && error.message ? error.message : 'Unexpected error';
}

function AdminQueryErrorAlert({
  title,
  error,
  onRetry,
}: {
  title: string;
  error: unknown;
  onRetry: () => void;
}) {
  return (
    <div className="rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">
      <div className="flex items-start gap-2">
        <ShieldAlert className="mt-0.5 h-4 w-4 flex-shrink-0" />
        <div className="min-w-0 flex-1">
          <p className="font-medium">{title}</p>
          <p className="mt-1 break-words text-xs text-red-600">{readableError(error)}</p>
          <button
            type="button"
            onClick={onRetry}
            className="mt-2 inline-flex items-center gap-1.5 rounded-md border border-red-200 bg-white px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            Retry
          </button>
        </div>
      </div>
    </div>
  );
}

type OverrideMode = NonNullable<AdminProject['billing_mode_override']> | 'inherit';
type OverridePlan = NonNullable<AdminProject['billing_plan_override']> | 'inherit';
type EntitlementPlan = 'free' | 'pro' | 'enterprise';
type EntitlementStatus = 'active' | 'trialing' | 'canceled' | 'past_due';

function modeAllowsPlanOverride(mode: OverrideMode) {
  return mode === 'internal_contract' || mode === 'stripe';
}

function canonicalProjectPlanOverride(mode: OverrideMode, plan: AdminProject['billing_plan_override']): OverridePlan {
  return modeAllowsPlanOverride(mode) ? plan ?? 'inherit' : 'inherit';
}

function statusDotClass(status: string) {
  switch (status) {
    case 'ok':
      return 'bg-green-500';
    case 'warn':
      return 'bg-amber-500';
    case 'fail':
      return 'bg-red-500';
    default:
      return 'bg-gray-400';
  }
}

function displayAuditEventType(value: string) {
  return value
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function metadataString(value: unknown) {
  if (typeof value === 'string' && value.trim()) return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return null;
}

function auditEventSummary(event: AdminAuditEvent) {
  const metadata = event.event_metadata || {};
  const current = typeof metadata.current === 'object' && metadata.current !== null
    ? metadata.current as Record<string, unknown>
    : null;
  const previous = typeof metadata.previous === 'object' && metadata.previous !== null
    ? metadata.previous as Record<string, unknown>
    : null;
  const projectName = metadataString(metadata.project_name);
  const targetOrg = metadataString(metadata.target_org_id);
  const domainUrl = metadataString(metadata.domain_url);
  const competitorName = metadataString(metadata.competitor_name);
  const competitorUrl = metadataString(metadata.competitor_url);
  const sitemapUrl = metadataString(metadata.sitemap_url);
  const documentTitle = metadataString(metadata.title);
  const documentUrl = metadataString(metadata.url);
  const documentEventType = metadataString(metadata.document_event_type);
  const documentSourceLabel = metadataString(metadata.source_label);
  const documentOperation = metadataString(metadata.operation);
  const documentChunks = metadataString(metadata.chunks);
  const gapTopic = metadataString(metadata.gap_topic);
  const gapEventType = metadataString(metadata.gap_event_type);
  const assignedUser = metadataString(metadata.assigned_to_user_id);
  const mentionedUsers = Array.isArray(metadata.mentioned_user_ids) ? metadata.mentioned_user_ids.length : 0;
  const recommendationTitle = metadataString(metadata.recommendation_title);
  const reviewEventType = metadataString(metadata.review_event_type);
  const previousStatus = metadataString(previous?.status);
  const currentStatus = metadataString(current?.status);
  const billingMode = metadataString(current?.billing_mode_override);
  const billingPlan = metadataString(current?.billing_plan_override ?? current?.plan);
  const billingSource = metadataString(current?.billing_source);
  const billingStatus = billingMode || billingPlan || billingSource || targetOrg
    ? metadataString(current?.status)
    : null;
  const contractLabel = metadataString(current?.contract_label);
  const targetUser = metadataString(metadata.target_user_id);
  const role = metadataString(metadata.role);
  const reason = metadataString(metadata.reason);
  const stage = metadataString(metadata.stage);
  const deletedVectors = metadataString(metadata.deleted_vectors);
  const sourceCleanup = typeof metadata.source_cleanup === 'object' && metadata.source_cleanup !== null
    ? metadata.source_cleanup as Record<string, unknown>
    : null;
  const sourceDeleted = metadataString(sourceCleanup?.deleted);
  const sourceMatched = metadataString(sourceCleanup?.matched);
  const sourceSummary = sourceDeleted && sourceMatched ? `${sourceDeleted}/${sourceMatched} sources` : null;

  return [
    projectName,
    targetOrg ? `org ${targetOrg}` : null,
    domainUrl ? `domain ${domainUrl}` : null,
    competitorName ? `competitor ${competitorName}` : competitorUrl ? `competitor ${competitorUrl}` : null,
    sitemapUrl ? `sitemap ${sitemapUrl}` : null,
    documentTitle ? `document ${documentTitle}` : documentUrl ? `document ${documentUrl}` : null,
    documentEventType ? `ingest ${documentEventType.replaceAll('_', ' ')}` : null,
    documentSourceLabel ? `source ${documentSourceLabel}` : null,
    documentOperation ? `operation ${documentOperation}` : null,
    documentChunks ? `${documentChunks} chunks` : null,
    gapTopic ? `gap ${gapTopic}` : null,
    gapEventType ? `gap event ${gapEventType.replaceAll('_', ' ')}` : null,
    assignedUser ? `assigned ${assignedUser}` : null,
    mentionedUsers ? `${mentionedUsers} mention${mentionedUsers === 1 ? '' : 's'}` : null,
    recommendationTitle ? `recommendation ${recommendationTitle}` : null,
    reviewEventType ? `review ${reviewEventType.replaceAll('_', ' ')}` : null,
    previousStatus && currentStatus ? `status ${previousStatus} to ${currentStatus}` : null,
    billingMode ? `billing ${billingMode}` : null,
    billingPlan ? `plan ${billingPlan}` : null,
    billingStatus ? `status ${billingStatus}` : null,
    contractLabel,
    targetUser ? `user ${targetUser}` : null,
    role ? `role ${role}` : null,
    stage ? `stage ${stage}` : null,
    reason,
    deletedVectors ? `${deletedVectors} vectors` : null,
    sourceSummary,
  ].filter(Boolean).join(' - ');
}

function PostureItemRow({ item }: { item: DeploymentPostureItem }) {
  return (
    <div className="flex items-start justify-between gap-3 border-t border-sage-100 py-2 first:border-t-0">
      <div className="min-w-0">
        <p className="text-sm font-medium text-csip-text">{item.label}</p>
        {item.detail && <p className="mt-1 text-xs text-gray-500">{item.detail}</p>}
      </div>
      <div className="flex max-w-[45%] items-center gap-2 text-right">
        <span className={`h-2 w-2 shrink-0 rounded-full ${statusDotClass(item.status)}`} />
        <span className="max-w-40 break-words text-sm text-gray-600">{item.value}</span>
      </div>
    </div>
  );
}

function AuditEventsPanel({
  events,
  total,
  loading,
  isError,
  error,
  onRetry,
}: {
  events: AdminAuditEvent[];
  total: number;
  loading: boolean;
  isError: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  return (
    <div className="ci-panel settings-form">
      <div className="settings-heading mb-4">
        <h2>{process.env.NEXT_PUBLIC_CSIP_AUTH === 'local' ? 'Audit log' : 'Audit Events'}</h2>
        {!loading && !isError && events.length > 0 && (
          <span className="settings-note">Latest {events.length} of {total.toLocaleString()}</span>
        )}
      </div>
      {loading ? (
        <Loader2 className="h-5 w-5 animate-spin text-sage-500" />
      ) : isError ? (
        <AdminQueryErrorAlert
          title="Unable to load audit events"
          error={error}
          onRetry={onRetry}
        />
      ) : events.length ? (
        <ol className="settings-audit">
          {events.map((event) => (
            <li key={event.id}>
              <div className="settings-heading">
                <h3>{displayAuditEventType(event.event_type)}</h3>
                {event.created_at && <time className="settings-note" dateTime={event.created_at}>
                  {new Date(event.created_at).toLocaleString()}
                </time>}
              </div>
              <p className="settings-note">{auditEventSummary(event)}</p>
              <details className="mt-1 text-xs">
                <summary>Project and actor IDs</summary>
                <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
                  <dt>Project</dt><dd>{event.project_id ?? 'None'}</dd>
                  <dt>Actor</dt><dd>{event.actor_user_id ?? 'Unknown'}</dd>
                </dl>
              </details>
            </li>
          ))}
        </ol>
      ) : (
        <p className="text-sm text-gray-500">No audit events recorded.</p>
      )}
    </div>
  );
}

export function SystemPosture() {
  const {
    data: posture,
    isLoading: loadingPosture,
    isError: isPostureError,
    error: postureError,
    refetch: refetchPosture,
  } = useQuery({
    queryKey: ['admin-deployment-posture'],
    queryFn: adminApi.getDeploymentPosture,
  });

  return (
      <DeploymentPosturePanel
        posture={posture}
        loading={loadingPosture}
        isError={isPostureError}
        error={postureError}
        onRetry={() => {
          void refetchPosture();
        }}
      />
  );
}

function DeploymentPosturePanel({
  posture,
  loading,
  isError,
  error,
  onRetry,
}: {
  posture: DeploymentPosture | undefined;
  loading: boolean;
  isError: boolean;
  error: unknown;
  onRetry: () => void;
}) {
  const actionableFindings = posture?.findings.filter((finding) => finding.level !== 'pass') ?? [];

  return (
    <div className="ci-panel settings-form">
      <div className="settings-heading mb-3">
        <h2>{process.env.NEXT_PUBLIC_CSIP_AUTH === 'local' ? 'Deployment checks' : 'Deployment Posture'}</h2>
        {posture && !isError && (
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span className="capitalize">{posture.profile.replaceAll('-', ' ')}</span>
            <span className={posture.ok ? 'settings-active' : 'text-[var(--ci-danger)]'}>
              {posture.ok ? 'Ready' : 'Needs attention'}
            </span>
            <span className="text-xs text-gray-500">
              {posture.summary.fail ?? 0} failed · {posture.summary.warn ?? 0} warnings
            </span>
          </div>
        )}
      </div>
      {loading ? (
        <Loader2 className="h-5 w-5 animate-spin text-sage-500" />
      ) : isError ? (
        <AdminQueryErrorAlert
          title="Unable to load deployment posture"
          error={error}
          onRetry={onRetry}
        />
      ) : posture ? (
        <>
          {actionableFindings.length ? (
            <ul className="space-y-3">
              {actionableFindings.map((finding) => (
                <li key={finding.code} className="flex flex-wrap items-baseline gap-2 border-t pt-3">
                  <span className={'text-xs font-medium ' + (finding.level === 'fail' ? 'text-[var(--ci-danger)]' : 'text-amber-700')}>
                    {finding.level === 'fail' ? 'Failed' : 'Warning'}
                  </span>
                  <div className="min-w-0 flex-1 basis-52">
                    <p className="font-medium">{finding.message}</p>
                    {finding.detail && <p className="settings-note">{finding.detail}</p>}
                  </div>
                </li>
              ))}
            </ul>
          ) : <p className="settings-note">No deployment preflight findings.</p>}
          {posture.sections.map((section) => (
            <details className="settings-detail" key={section.key}>
              <summary>{section.label}</summary>
              {section.items.map(item => <PostureItemRow key={item.key} item={item} />)}
            </details>
          ))}
        </>
      ) : (
        <p className="text-sm text-gray-500">Deployment posture could not be loaded.</p>
      )}
    </div>
  );
}

function ProjectBillingRow({ project }: { project: AdminProject }) {
  const queryClient = useQueryClient();
  const initialMode = project.billing_mode_override ?? 'inherit';
  const [mode, setMode] = useState<OverrideMode>(initialMode);
  const [plan, setPlan] = useState<OverridePlan>(
    canonicalProjectPlanOverride(initialMode, project.billing_plan_override)
  );
  const [notes, setNotes] = useState(project.billing_override_notes ?? '');
  const [expanded, setExpanded] = useState(false);
  const [integrityRequested, setIntegrityRequested] = useState(false);
  const planOverrideEnabled = modeAllowsPlanOverride(mode);
  const selectedPlan = planOverrideEnabled ? plan : 'inherit';
  const stripeOverrideAvailable = project.configured_billing_mode === 'stripe';
  const stripeOverrideUnavailable = mode === 'stripe' && !stripeOverrideAvailable;

  const { data: usageDetail, isLoading: loadingUsageDetail } = useQuery({
    queryKey: ['admin-project-usage', project.id],
    queryFn: () => adminApi.getProjectUsage(project.id),
    enabled: expanded,
  });

  const integrityQuery = useQuery({
    queryKey: ['admin-project-document-integrity', project.id],
    queryFn: () => adminApi.getProjectDocumentIntegrity(project.id),
    enabled: integrityRequested,
  });

  useEffect(() => {
    const nextMode = project.billing_mode_override ?? 'inherit';
    setMode(nextMode);
    setPlan(canonicalProjectPlanOverride(nextMode, project.billing_plan_override));
    setNotes(project.billing_override_notes ?? '');
  }, [project]);

  const mutation = useMutation({
    mutationFn: () => adminApi.updateProjectBillingOverride(project.id, {
      billing_mode_override: mode === 'inherit' ? null : mode,
      billing_plan_override: planOverrideEnabled && selectedPlan !== 'inherit' ? selectedPlan : null,
      notes: notes.trim() || null,
    }),
    onSuccess: () => {
      toast.success('Project billing override saved');
      queryClient.invalidateQueries({ queryKey: ['admin-projects'] });
      queryClient.invalidateQueries({ queryKey: ['admin-usage'] });
    },
    onError: () => toast.error('Failed to save project billing override'),
  });

  const clearMutation = useMutation({
    mutationFn: () => adminApi.updateProjectBillingOverride(project.id, {
      billing_mode_override: null,
      billing_plan_override: null,
      notes: null,
    }),
    onSuccess: () => {
      toast.success('Project billing override cleared');
      queryClient.invalidateQueries({ queryKey: ['admin-projects'] });
      queryClient.invalidateQueries({ queryKey: ['admin-usage'] });
    },
    onError: () => toast.error('Failed to clear project billing override'),
  });

  const repairMutation = useMutation({
    mutationFn: (pageId: string) => projectsApi.reindexDocument(project.id, pageId),
    onSuccess: () => {
      toast.success('Document reindexed');
      integrityQuery.refetch();
      queryClient.invalidateQueries({ queryKey: ['documents', project.id] });
      queryClient.invalidateQueries({ queryKey: ['document-events', project.id] });
    },
    onError: () => toast.error('Failed to reindex document'),
  });

  const orphanCleanupMutation = useMutation({
    mutationFn: (object: DocumentStorageOrphan) => adminApi.deleteProjectDocumentStorageOrphan(project.id, object),
    onSuccess: () => {
      toast.success('Storage orphan deleted');
      integrityQuery.refetch();
      queryClient.invalidateQueries({ queryKey: ['admin-audit-events'] });
    },
    onError: () => toast.error('Failed to delete storage orphan'),
  });

  const temporaryOrphanCleanupMutation = useMutation({
    mutationFn: () => adminApi.cleanupProjectDocumentStorageTemporaryOrphans(project.id),
    onSuccess: (result) => {
      toast.success(`Temporary files cleaned: ${result.deleted.toLocaleString()}`);
      integrityQuery.refetch();
      queryClient.invalidateQueries({ queryKey: ['admin-audit-events'] });
    },
    onError: () => toast.error('Failed to clean temporary files'),
  });

  return (
    <>
    <tr className="border-b border-sage-100 align-top">
      <td data-label="Project" className="py-3 pr-4">
        <p className="font-medium text-csip-text">{project.name}</p>
        <p className="font-mono text-[11px] text-gray-500">{project.id}</p>
        <p className="font-mono text-[11px] text-gray-500">{project.org_id}</p>
      </td>
      <td data-label="Effective billing" className="py-3 pr-4">
        <p className="capitalize">{project.plan}</p>
        <p className="text-xs text-gray-500 capitalize">{project.billing_mode.replace('_', ' ')}</p>
        <p className="text-xs text-gray-500 capitalize">{project.billing_scope} scoped</p>
      </td>
      <td data-label="Usage" className="py-3 pr-4">
        <div className="flex items-start gap-2">
          <button
            type="button"
            onClick={() => setExpanded((value) => !value)}
            className="mt-0.5 inline-flex h-6 w-6 items-center justify-center rounded-md text-gray-500 hover:bg-sage-50 hover:text-sage-700"
            aria-label={`Toggle usage details for ${project.name}`}
            title="Usage details"
          >
            {expanded ? <ChevronDown className="h-4 w-4" /> : <ChevronRight className="h-4 w-4" />}
          </button>
          <div>
            <p>{project.usage.api_calls_today.toLocaleString()} API</p>
            <p className="text-xs text-gray-500">{project.usage.pages_this_month.toLocaleString()} pages</p>
          </div>
        </div>
      </td>
      <td data-label="Mode override" className="py-3 pr-4">
        <select
          value={mode}
          onChange={(event) => {
            const nextMode = event.target.value as OverrideMode;
            setMode(nextMode);
            if (!modeAllowsPlanOverride(nextMode)) {
              setPlan('inherit');
            }
          }}
          className="w-40 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm"
          aria-label={`Billing mode override for ${project.name}`}
        >
          <option value="inherit">Inherit</option>
          <option value="disabled">Disabled</option>
          <option value="internal_contract">Internal contract</option>
          <option value="stripe" disabled={!stripeOverrideAvailable}>
            Stripe{stripeOverrideAvailable ? '' : ' (SaaS only)'}
          </option>
        </select>
        {stripeOverrideUnavailable && (
          <p className="mt-1 max-w-40 text-[11px] text-amber-700">
            Stripe override requires global SaaS billing mode.
          </p>
        )}
      </td>
      <td data-label="Plan override" className="py-3 pr-4">
        <select
          value={selectedPlan}
          onChange={(event) => setPlan(event.target.value as OverridePlan)}
          disabled={!planOverrideEnabled}
          className="w-32 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm disabled:bg-gray-50 disabled:text-gray-400"
          aria-label={`Billing plan override for ${project.name}`}
        >
          <option value="inherit">Inherit</option>
          <option value="free">Free</option>
          <option value="pro">Pro</option>
          <option value="enterprise">Enterprise</option>
        </select>
      </td>
      <td data-label="Notes" className="py-3 pr-4">
        <input
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
          className="w-52 rounded-lg border border-gray-200 px-3 py-2 text-sm"
          placeholder="Contract reference"
          aria-label={`Billing override notes for ${project.name}`}
        />
        {project.billing_override_updated_at && (
          <p className="mt-1 text-[11px] text-gray-500">
            Updated {new Date(project.billing_override_updated_at).toLocaleDateString()}
          </p>
        )}
      </td>
      <td data-label="Actions" className="py-3">
        <div className="flex gap-2">
          <button
            onClick={() => mutation.mutate()}
            disabled={mutation.isPending || clearMutation.isPending || stripeOverrideUnavailable}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-sage-600 text-white disabled:opacity-50"
            aria-label={`Save billing override for ${project.name}`}
            title="Save"
          >
            {mutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
          </button>
          <button
            onClick={() => clearMutation.mutate()}
            disabled={mutation.isPending || clearMutation.isPending}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-gray-200 text-gray-600 disabled:opacity-50"
            aria-label={`Clear billing override for ${project.name}`}
            title="Clear"
          >
            {clearMutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <RotateCcw className="h-4 w-4" />}
          </button>
          <button
            type="button"
            onClick={() => {
              setExpanded(true);
              if (integrityRequested) {
                integrityQuery.refetch();
              } else {
                setIntegrityRequested(true);
              }
            }}
            disabled={integrityQuery.isFetching}
            className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-gray-200 text-gray-600 disabled:opacity-50"
            aria-label={`Run document integrity check for ${project.name}`}
            title="Document integrity"
          >
            {integrityQuery.isFetching ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : integrityQuery.data?.healthy === false ? (
              <ShieldAlert className="h-4 w-4 text-amber-600" />
            ) : (
              <ShieldCheck className="h-4 w-4" />
            )}
          </button>
        </div>
      </td>
    </tr>
    {expanded && (
      <tr className="border-b border-sage-100 bg-sage-50/40">
        <td colSpan={7} className="px-4 py-3">
          {loadingUsageDetail ? (
            <Loader2 className="h-4 w-4 animate-spin text-sage-500" />
          ) : usageDetail?.usage.length ? (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-gray-500">
                    <th className="pb-2 pr-4 font-medium">Period</th>
                    <th className="pb-2 pr-4 font-medium">Metric</th>
                    <th className="pb-2 pr-4 font-medium">Count</th>
                    <th className="pb-2 font-medium">Updated</th>
                  </tr>
                </thead>
                <tbody>
                  {usageDetail.usage.map((record) => (
                    <tr key={`${record.metric}-${record.period}`} className="border-t border-sage-100">
                      <td className="py-2 pr-4 font-mono text-gray-600">{record.period}</td>
                      <td className="py-2 pr-4">{record.metric.replaceAll('_', ' ')}</td>
                      <td className="py-2 pr-4 font-medium text-csip-text">{record.count.toLocaleString()}</td>
                      <td className="py-2 text-gray-500">
                        {record.updated_at ? new Date(record.updated_at).toLocaleString() : '-'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-xs text-gray-500">No project usage recorded.</p>
          )}
          {integrityRequested && (
            <div className="mt-4 border-t border-sage-100 pt-3">
              {integrityQuery.isLoading ? (
                <Loader2 className="h-4 w-4 animate-spin text-sage-500" />
              ) : integrityQuery.data ? (
                <div className="space-y-3">
                  <div className="flex flex-wrap items-center gap-2 text-xs">
                    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-1 ${
                      integrityQuery.data.healthy ? 'bg-green-100 text-green-700' : 'bg-amber-100 text-amber-700'
                    }`}>
                      {integrityQuery.data.healthy ? <ShieldCheck className="h-3.5 w-3.5" /> : <ShieldAlert className="h-3.5 w-3.5" />}
                      {integrityQuery.data.healthy ? 'Sources verified' : 'Source issues found'}
                    </span>
                    <span className="text-gray-500">
                      {integrityQuery.data.summary.checked.toLocaleString()} checked,
                      {' '}{(integrityQuery.data.summary.failed_retained_sources ?? integrityQuery.data.summary.failed).toLocaleString()} affected sources
                      {integrityQuery.data.summary.failed !== (integrityQuery.data.summary.failed_retained_sources ?? integrityQuery.data.summary.failed)
                        ? `, ${integrityQuery.data.summary.failed.toLocaleString()} failed checks`
                        : ''}
                      {(integrityQuery.data.summary.vector_missing ?? 0) > 0
                        ? `, ${integrityQuery.data.summary.vector_missing.toLocaleString()} missing vectors`
                        : ''}
                      {(integrityQuery.data.summary.vector_stale ?? 0) > 0
                        ? `, ${integrityQuery.data.summary.vector_stale.toLocaleString()} stale vectors`
                        : ''}
                      {(integrityQuery.data.summary.orphaned_storage_objects ?? 0) > 0
                        ? `, ${integrityQuery.data.summary.orphaned_storage_objects.toLocaleString()} orphaned`
                        : ''}
                      {(integrityQuery.data.summary.orphaned_temporary_files ?? 0) > 0
                        ? ` (${integrityQuery.data.summary.orphaned_temporary_files.toLocaleString()} temp)`
                        : ''}
                      {(integrityQuery.data.summary.failed_source_cleanup_events ?? 0) > 0
                        ? `, ${integrityQuery.data.summary.failed_source_cleanup_events.toLocaleString()} cleanup retries pending`
                        : ''}
                    </span>
                    {integrityQuery.data.orphan_scan_error && (
                      <span className="text-amber-700">{integrityQuery.data.orphan_scan_error}</span>
                    )}
                    {integrityQuery.data.vector_scan_error && (
                      <span className="text-amber-700">{integrityQuery.data.vector_scan_error}</span>
                    )}
                    {(integrityQuery.data.sources_truncated || integrityQuery.data.orphaned_storage_objects_truncated) && (
                      <span className="text-amber-700">
                        Returned rows capped at {integrityQuery.data.limit.toLocaleString()}; scan still covered{' '}
                        {integrityQuery.data.summary.checked.toLocaleString()} retained sources.
                      </span>
                    )}
                    {(integrityQuery.data.summary.orphaned_temporary_files ?? 0) > 0 && (
                      <button
                        type="button"
                        onClick={() => temporaryOrphanCleanupMutation.mutate()}
                        disabled={temporaryOrphanCleanupMutation.isPending}
                        className="inline-flex items-center gap-1 rounded-md border border-amber-200 px-2 py-1 font-medium text-amber-700 disabled:opacity-50"
                        aria-label={`Clean stale temporary storage files for ${project.name}`}
                        title="Clean stale temporary files"
                      >
                        {temporaryOrphanCleanupMutation.isPending ? (
                          <Loader2 className="h-3.5 w-3.5 animate-spin" />
                        ) : (
                          <Trash2 className="h-3.5 w-3.5" />
                        )}
                        Clean temp
                      </button>
                    )}
                  </div>
                  {integrityQuery.data.sources_truncated && (
                    <p className="text-xs text-amber-700">
                      Source issue rows are truncated. Use the integrity smoke test or API report with a higher limit to inspect the full set.
                    </p>
                  )}
                  {integrityQuery.data.sources.length ? (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="text-left text-gray-500">
                            <th className="pb-2 pr-4 font-medium">Status</th>
                            <th className="pb-2 pr-4 font-medium">Source</th>
                            <th className="pb-2 pr-4 font-medium">Backend</th>
                            <th className="pb-2 pr-4 font-medium">Vectors</th>
                            <th className="pb-2 pr-4 font-medium">Repair</th>
                            <th className="pb-2 font-medium">Error</th>
                          </tr>
                        </thead>
                        <tbody>
                          {integrityQuery.data.sources.map((source) => (
                            <tr key={source.document_source_id} className="border-t border-sage-100">
                              <td className="py-2 pr-4 capitalize">{source.status}</td>
                              <td className="py-2 pr-4">
                                <p className="font-medium text-csip-text">{source.filename ?? source.source_label ?? source.document_source_id}</p>
                                <p className="font-mono text-[11px] text-gray-500">{source.document_source_id}</p>
                                {source.created_by_user_id && (
                                  <p className="text-[11px] text-gray-500">Source supplied by {source.created_by_user_id}</p>
                                )}
                                {source.source_created_at && (
                                  <p className="text-[11px] text-gray-500">Source added {new Date(source.source_created_at).toLocaleString()}</p>
                                )}
                                {source.updated_by_user_id && (
                                  source.updated_by_user_id !== source.created_by_user_id ||
                                  source.source_updated_at !== source.source_created_at
                                ) && (
                                  <p className="text-[11px] text-gray-500">
                                    Source refreshed by {source.updated_by_user_id}
                                    {source.source_updated_at ? ` - ${new Date(source.source_updated_at).toLocaleString()}` : ''}
                                  </p>
                                )}
                              </td>
                              <td className="py-2 pr-4">
                                <p>{source.storage_backend}</p>
                                {source.storage_key && <p className="font-mono text-[11px] text-gray-500">{source.storage_key}</p>}
                              </td>
                              <td className="py-2 pr-4">
                                <p className="capitalize">{(source.vector_status ?? 'not_checked').replaceAll('_', ' ')}</p>
                                <p className="text-[11px] text-gray-500">{(source.vector_chunk_count ?? 0).toLocaleString()} chunks</p>
                                {source.vector_last_indexed_at && (
                                  <p className="text-[11px] text-gray-500">indexed {new Date(source.vector_last_indexed_at).toLocaleString()}</p>
                                )}
                              </td>
                              <td className="py-2 pr-4">
                                {source.repairable ? (
                                  <>
                                    <button
                                      type="button"
                                      onClick={() => source.page_id && repairMutation.mutate(source.page_id)}
                                      disabled={!source.page_id || repairMutation.isPending}
                                      className="inline-flex items-center gap-1 rounded-md border border-sage-200 px-2 py-1 text-[11px] font-medium text-sage-700 disabled:opacity-50"
                                      aria-label={`Reindex ${source.filename ?? source.source_label ?? source.document_source_id}`}
                                      title="Reindex"
                                    >
                                      {repairMutation.isPending && repairMutation.variables === source.page_id ? (
                                        <Loader2 className="h-3 w-3 animate-spin" />
                                      ) : (
                                        <RotateCcw className="h-3 w-3" />
                                      )}
                                      Reindex
                                    </button>
                                    {source.repair_endpoint && (
                                      <p className="font-mono text-[11px] text-gray-500">{source.repair_endpoint}</p>
                                    )}
                                  </>
                                ) : (
                                  <span className="text-gray-400">-</span>
                                )}
                              </td>
                              <td className="py-2 text-gray-600">{source.error ?? '-'}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <p className="text-xs text-gray-500">No retained source failures found.</p>
                  )}
                  {integrityQuery.data.orphaned_storage_objects_truncated && (
                    <p className="text-xs text-amber-700">
                      Storage orphan rows are truncated. Inspect the full admin report before deciding cleanup is complete.
                    </p>
                  )}
                  {integrityQuery.data.orphaned_storage_objects.length ? (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs">
                        <thead>
                          <tr className="text-left text-gray-500">
                            <th className="pb-2 pr-4 font-medium">Storage Orphan</th>
                            <th className="pb-2 pr-4 font-medium">Status</th>
                            <th className="pb-2 pr-4 font-medium">Backend</th>
                            <th className="pb-2 pr-4 font-medium">Size</th>
                            <th className="pb-2 font-medium">Cleanup</th>
                          </tr>
                        </thead>
                        <tbody>
                          {integrityQuery.data.orphaned_storage_objects.map((object) => (
                            <tr key={object.storage_key} className="border-t border-sage-100">
                              <td className="py-2 pr-4 font-mono text-[11px] text-gray-600">{object.storage_key}</td>
                              <td className="py-2 pr-4 capitalize">{object.status.replaceAll('_', ' ')}</td>
                              <td className="py-2 pr-4">
                                <p>{object.storage_backend}</p>
                                {object.storage_bucket && <p className="font-mono text-[11px] text-gray-500">{object.storage_bucket}</p>}
                              </td>
                              <td className="py-2 pr-4 text-gray-600">{object.byte_size == null ? '-' : object.byte_size.toLocaleString()}</td>
                              <td className="py-2">
                                {object.status === 'orphaned_temporary_file' ? (
                                  <span className="text-gray-400">-</span>
                                ) : (
                                  <button
                                    type="button"
                                    onClick={() => orphanCleanupMutation.mutate(object)}
                                    disabled={orphanCleanupMutation.isPending}
                                    className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-red-200 text-red-600 disabled:opacity-50"
                                    aria-label={`Delete storage orphan ${object.storage_key}`}
                                    title="Delete orphan"
                                  >
                                    {orphanCleanupMutation.isPending
                                      && orphanCleanupMutation.variables?.storage_key === object.storage_key ? (
                                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                    ) : (
                                      <Trash2 className="h-3.5 w-3.5" />
                                    )}
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  ) : null}
                </div>
              ) : (
                <p className="text-xs text-gray-500">Document integrity check could not be loaded.</p>
              )}
            </div>
          )}
        </td>
      </tr>
    )}
    </>
  );
}

function OrganizationEntitlementRow({ org }: { org: OrgInfo }) {
  const queryClient = useQueryClient();
  const [plan, setPlan] = useState<EntitlementPlan>((org.subscription?.plan as EntitlementPlan) ?? 'enterprise');
  const [status, setStatus] = useState<EntitlementStatus>((org.subscription?.status as EntitlementStatus) ?? 'active');
  const [contractLabel, setContractLabel] = useState(org.subscription?.contract_label ?? '');
  const [notes, setNotes] = useState(org.subscription?.notes ?? '');

  useEffect(() => {
    setPlan((org.subscription?.plan as EntitlementPlan) ?? 'enterprise');
    setStatus((org.subscription?.status as EntitlementStatus) ?? 'active');
    setContractLabel(org.subscription?.contract_label ?? '');
    setNotes(org.subscription?.notes ?? '');
  }, [org]);

  const mutation = useMutation({
    mutationFn: () => adminApi.updateEntitlement(org.org_id, {
      plan,
      status,
      contract_label: contractLabel.trim() || null,
      notes: notes.trim() || null,
    }),
    onSuccess: () => {
      toast.success('Organization entitlement saved');
      queryClient.invalidateQueries({ queryKey: ['admin-orgs'] });
      queryClient.invalidateQueries({ queryKey: ['admin-overview'] });
      queryClient.invalidateQueries({ queryKey: ['admin-projects'] });
    },
    onError: () => toast.error('Failed to save organization entitlement'),
  });

  return (
    <tr className="border-b border-sage-100 align-top">
      <td data-label="Organization" className="py-3 pr-4">
        <p className="font-mono text-xs text-csip-text">{org.org_id}</p>
        <p className="text-xs text-gray-500">{org.project_count} project{org.project_count === 1 ? '' : 's'}</p>
        <p className="text-xs text-gray-500">
          {org.first_project ? `Since ${new Date(org.first_project).toLocaleDateString()}` : 'No projects yet'}
        </p>
      </td>
      <td data-label="Current entitlement" className="py-3 pr-4">
        <p className="capitalize">{org.subscription?.plan ?? 'none'}</p>
        <p className="text-xs text-gray-500 capitalize">{org.subscription?.billing_source?.replace('_', ' ') ?? 'no entitlement'}</p>
        <span className={`mt-1 inline-flex px-2 py-0.5 rounded-full text-xs ${
          org.subscription?.status === 'active' ? 'bg-green-100 text-green-700'
            : org.subscription?.status === 'past_due' ? 'bg-amber-100 text-amber-700'
            : 'bg-gray-100 text-gray-600'
        }`}>
          {org.subscription?.status ?? 'none'}
        </span>
      </td>
      <td data-label="Plan" className="py-3 pr-4">
        <select
          value={plan}
          onChange={(event) => setPlan(event.target.value as EntitlementPlan)}
          className="w-32 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm"
          aria-label={`Entitlement plan for ${org.org_id}`}
        >
          <option value="free">Free</option>
          <option value="pro">Pro</option>
          <option value="enterprise">Enterprise</option>
        </select>
      </td>
      <td data-label="Status" className="py-3 pr-4">
        <select
          value={status}
          onChange={(event) => setStatus(event.target.value as EntitlementStatus)}
          className="w-32 rounded-lg border border-gray-200 bg-white px-3 py-2 text-sm"
          aria-label={`Entitlement status for ${org.org_id}`}
        >
          <option value="active">Active</option>
          <option value="trialing">Trialing</option>
          <option value="past_due">Past due</option>
          <option value="canceled">Canceled</option>
        </select>
      </td>
      <td data-label="Contract" className="py-3 pr-4">
        <input
          value={contractLabel}
          onChange={(event) => setContractLabel(event.target.value)}
          className="w-44 rounded-lg border border-gray-200 px-3 py-2 text-sm"
          placeholder="Contract label"
          aria-label={`Contract label for ${org.org_id}`}
        />
      </td>
      <td data-label="Notes" className="py-3 pr-4">
        <input
          value={notes}
          onChange={(event) => setNotes(event.target.value)}
          className="w-52 rounded-lg border border-gray-200 px-3 py-2 text-sm"
          placeholder="Entitlement notes"
          aria-label={`Entitlement notes for ${org.org_id}`}
        />
      </td>
      <td data-label="Actions" className="py-3">
        <button
          onClick={() => mutation.mutate()}
          disabled={mutation.isPending}
          className="inline-flex h-9 w-9 items-center justify-center rounded-lg bg-sage-600 text-white disabled:opacity-50"
          aria-label={`Save entitlement for ${org.org_id}`}
          title="Save entitlement"
        >
          {mutation.isPending ? <Loader2 className="h-4 w-4 animate-spin" /> : <Save className="h-4 w-4" />}
        </button>
      </td>
    </tr>
  );
}

export default function AdminPage() {
  const {
    data: overview,
    isLoading: loadingOverview,
    isError: isOverviewError,
    error: overviewError,
    refetch: refetchOverview,
  } = useQuery({
    queryKey: ['admin-overview'],
    queryFn: adminApi.getOverview,
  });

  const {
    data: orgsData,
    isLoading: loadingOrgs,
    isError: isOrgsError,
    error: orgsError,
    refetch: refetchOrgs,
  } = useQuery({
    queryKey: ['admin-orgs'],
    queryFn: adminApi.getOrganizations,
  });

  const {
    data: projectsData,
    isLoading: loadingProjects,
    isError: isProjectsError,
    error: projectsError,
    refetch: refetchProjects,
  } = useQuery({
    queryKey: ['admin-projects'],
    queryFn: () => adminApi.getProjects(),
  });

  const {
    data: usage,
    isError: isUsageError,
    error: usageError,
    refetch: refetchUsage,
  } = useQuery({
    queryKey: ['admin-usage'],
    queryFn: adminApi.getUsage,
  });

  const {
    data: auditEventsData,
    isLoading: loadingAuditEvents,
    isError: isAuditEventsError,
    error: auditEventsError,
    refetch: refetchAuditEvents,
  } = useQuery({
    queryKey: ['admin-audit-events'],
    queryFn: () => adminApi.getAuditEvents({ limit: 10 }),
  });

  if (loadingOverview) {
    return (
      <div className="flex justify-center py-20">
        <Loader2 className="w-8 h-8 animate-spin text-sage-500" />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {process.env.NEXT_PUBLIC_CSIP_AUTH !== 'local' && <h1 className="text-2xl font-bold text-csip-text">Admin Dashboard</h1>}

      {isOverviewError && (
        <AdminQueryErrorAlert
          title="Unable to load admin overview"
          error={overviewError}
          onRetry={() => {
            void refetchOverview();
          }}
        />
      )}
      {isUsageError && (
        <AdminQueryErrorAlert
          title="Unable to load platform usage"
          error={usageError}
          onRetry={() => {
            void refetchUsage();
          }}
        />
      )}

      <dl className="ci-panel settings-form settings-stats">
        <div><dt className="settings-note">Organizations</dt><dd>{isOverviewError ? 'Unknown' : overview?.total_organizations ?? 'Unknown'}</dd></div>
        <div><dt className="settings-note">Projects</dt><dd>{isOverviewError ? 'Unknown' : overview?.total_projects ?? 'Unknown'}</dd></div>
        <div><dt className="settings-note">Metered API calls today</dt><dd>{isUsageError ? 'Unknown' : !usage ? '…' : usage.metrics?.api_calls_per_day ?? 0}</dd></div>
      </dl>

      {process.env.NEXT_PUBLIC_CSIP_AUTH !== 'local' && <SystemPosture />}

      <AuditEventsPanel
        events={auditEventsData?.events ?? []}
        total={auditEventsData?.total ?? 0}
        loading={loadingAuditEvents}
        isError={isAuditEventsError}
        error={auditEventsError}
        onRetry={() => {
          void refetchAuditEvents();
        }}
      />

      <details className="ci-panel settings-task" open={process.env.NEXT_PUBLIC_CSIP_AUTH !== 'local'}>
        <summary>Advanced billing and entitlement controls</summary>
        <p className="mb-3 px-5 text-sm">Overrides apply only to installations with managed billing.</p>
        {overview?.plan_breakdown && Object.keys(overview.plan_breakdown).length > 0 && (
          <dl className="flex flex-wrap gap-4 px-5 pb-4 text-sm">
            {Object.entries(overview.plan_breakdown).map(([plan, count]) => (
              <div key={plan} className="flex gap-2">
                <dt className="capitalize">{plan}</dt>
                <dd className="font-medium">{count}</dd>
              </div>
            ))}
          </dl>
        )}
      {/* Project Billing */}
      <div className="bg-white rounded-xl border border-sage-200 p-6">
        <h2 className="text-lg font-semibold mb-4">Project Billing Overrides</h2>
        {loadingProjects ? (
          <Loader2 className="w-5 h-5 animate-spin text-sage-500" />
        ) : isProjectsError ? (
          <AdminQueryErrorAlert
            title="Unable to load project billing overrides"
            error={projectsError}
            onRetry={() => {
              void refetchProjects();
            }}
          />
        ) : (
          <div className="overflow-x-auto" role="region" aria-label="Billing controls" tabIndex={0}>
            <table className="billing-grid w-full text-sm">
              <thead>
                <tr className="border-b border-sage-200 text-left">
                  <th className="py-2 pr-4 font-medium text-gray-500">Project</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Effective Billing</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Usage</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Mode Override</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Plan Override</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Notes</th>
                  <th className="py-2 font-medium text-gray-500">Actions</th>
                </tr>
              </thead>
              <tbody>
                {projectsData?.projects.map((project) => (
                  <ProjectBillingRow key={project.id} project={project} />
                ))}
              </tbody>
            </table>
            {projectsData?.projects.length === 0 && (
              <p className="py-4 text-sm text-gray-500">No projects found.</p>
            )}
          </div>
        )}
      </div>

      {/* Organizations Table */}
      <div className="bg-white rounded-xl border border-sage-200 p-6">
        <h2 className="text-lg font-semibold mb-4">Organization Entitlements</h2>
        {loadingOrgs ? (
          <Loader2 className="w-5 h-5 animate-spin text-sage-500" />
        ) : isOrgsError ? (
          <AdminQueryErrorAlert
            title="Unable to load organization entitlements"
            error={orgsError}
            onRetry={() => {
              void refetchOrgs();
            }}
          />
        ) : (
          <div className="overflow-x-auto" role="region" aria-label="Billing controls" tabIndex={0}>
            <table className="billing-grid w-full text-sm">
              <thead>
                <tr className="border-b border-sage-200 text-left">
                  <th className="py-2 pr-4 font-medium text-gray-500">Organization</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Current Entitlement</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Plan</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Status</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Contract</th>
                  <th className="py-2 pr-4 font-medium text-gray-500">Notes</th>
                  <th className="py-2 font-medium text-gray-500">Actions</th>
                </tr>
              </thead>
              <tbody>
                {orgsData?.organizations.map((org) => (
                  orgsData.can_edit_entitlements ? <OrganizationEntitlementRow key={org.org_id} org={org} /> : (
                    <tr key={org.org_id}>
                      <td data-label="Organization" className="py-3 pr-4">{org.org_id}</td>
                      <td data-label="Current entitlement">{org.subscription?.plan || 'None'}</td>
                      <td colSpan={5}>Read only. Editing requires internal contract billing.</td>
                    </tr>
                  )
                ))}
              </tbody>
            </table>
            {orgsData?.organizations.length === 0 && (
              <p className="py-4 text-sm text-gray-500">No organizations found.</p>
            )}
          </div>
        )}
      </div>
      </details>
    </div>
  );
}
