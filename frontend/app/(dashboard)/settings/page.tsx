'use client';

import './settings.css';
import { WorkspaceSettings } from '@/components/WorkspaceSettings';
import { useQuery } from '@tanstack/react-query';
import { AlertTriangle, CheckCircle, Key, RefreshCw } from 'lucide-react';
import { systemApi, type ReadinessCheck } from '@/lib/api/system';
import { TaskRegistryPanel } from '@/components/tasks/TaskRegistryPanel';

const STATUS_CARD_ORDER = [
  'database',
  'pgvector',
  'vector_embedding_dimension',
  'migrations',
  'projects_table',
  'domains_table',
  'pages_table',
  'vector_chunks_table',
  'content_gaps_table',
  'seo_data_table',
  'topic_nodes_table',
  'competitor_domains_table',
  'competitor_pages_table',
  'project_members_table',
  'gap_comments_table',
  'subscriptions_table',
  'usage_records_table',
  'project_billing_override_columns',
  'usage_records_project_scope_columns',
  'page_sitemap_provenance_columns',
  'competitor_sitemap_provenance_columns',
  'document_source_provenance_columns',
  'document_event_audit_columns',
  'gap_collaboration_columns',
  'gap_comment_metadata_columns',
  'strategy_run_audit_columns',
  'strategy_recommendation_evidence_columns',
  'strategy_gap_link_columns',
  'task_runs_table',
  'document_sources_table',
  'document_events_table',
  'document_retention_approvals_table',
  'crawl_runs_table',
  'crawl_run_urls_table',
  'strategy_runs_table',
  'strategy_recommendations_table',
  'strategy_recommendation_gap_links_table',
  'notifications_table',
  'strategy_review_events_table',
  'audit_events_table',
  'document_storage',
  'redis',
  'rate_limit',
];

const STATUS_CARD_LABELS: Record<string, string> = {
  database: 'Database',
  readiness_endpoint: 'Readiness endpoint',
  pgvector: 'pgvector',
  vector_embedding_dimension: 'Embedding dimension',
  migrations: 'Migrations',
  projects_table: 'Projects',
  domains_table: 'Domains',
  pages_table: 'Pages',
  vector_chunks_table: 'Vector table',
  content_gaps_table: 'Content gaps',
  seo_data_table: 'SEO data',
  topic_nodes_table: 'Topic ontology',
  competitor_domains_table: 'Competitors',
  competitor_pages_table: 'Competitor pages',
  project_members_table: 'Project members',
  gap_comments_table: 'Gap comments',
  subscriptions_table: 'Subscriptions',
  usage_records_table: 'Usage records',
  project_billing_override_columns: 'Billing overrides',
  usage_records_project_scope_columns: 'Project usage',
  page_sitemap_provenance_columns: 'Page sitemap fields',
  competitor_sitemap_provenance_columns: 'Competitor sitemap fields',
  document_source_provenance_columns: 'Source provenance fields',
  document_event_audit_columns: 'Document audit fields',
  gap_collaboration_columns: 'Gap assignment fields',
  gap_comment_metadata_columns: 'Gap comment metadata',
  strategy_run_audit_columns: 'Strategy run audit',
  strategy_recommendation_evidence_columns: 'Strategy evidence fields',
  strategy_gap_link_columns: 'Strategy link fields',
  task_runs_table: 'Task registry',
  document_sources_table: 'Document sources',
  document_events_table: 'Document events',
  document_retention_approvals_table: 'Retention approvals',
  crawl_runs_table: 'Crawl runs',
  crawl_run_urls_table: 'Crawl URLs',
  strategy_runs_table: 'Strategy runs',
  strategy_recommendations_table: 'Recommendations',
  strategy_recommendation_gap_links_table: 'Strategy gap links',
  notifications_table: 'Notifications',
  strategy_review_events_table: 'Strategy reviews',
  audit_events_table: 'Audit events',
  document_storage: 'Document storage',
  redis: 'Redis',
  rate_limit: 'Rate limits',
};

function displayCheckLabel(key: string) {
  return STATUS_CARD_LABELS[key] || key
    .split('_')
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(' ');
}

function statusCards(checks: Record<string, ReadinessCheck>) {
  const ordered = STATUS_CARD_ORDER.map((key) => ({ key, label: displayCheckLabel(key) }));
  const additional = Object.keys(checks)
    .filter((key) => !STATUS_CARD_ORDER.includes(key))
    .sort()
    .map((key) => ({ key, label: displayCheckLabel(key) }));
  return [...ordered, ...additional];
}

function checkValueSummary(value: unknown) {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const record = value as Record<string, unknown>;
  if ('current' in record || 'expected' in record) {
    return `current ${record.current ?? 'unknown'} / expected ${record.expected ?? 'unknown'}`;
  }
  if (typeof record.backend === 'string' && record.backend) {
    return `backend ${record.backend}`;
  }
  if (typeof record.storage === 'string' && record.storage) {
    return `storage ${record.storage}`;
  }
  return null;
}

function StatusRow({ label, check }: { label: string; check: ReadinessCheck }) {
  const valueSummary = checkValueSummary(check.value);
  const Icon = check.ok ? CheckCircle : AlertTriangle;
  return (
    <div className="settings-check flex items-start gap-2 border-t py-3 text-sm">
      <Icon aria-hidden className={'mt-0.5 shrink-0 ' + (check.ok ? 'text-[var(--ci-accent)]' : 'text-[var(--ci-danger)]')} size={16} />
      <div className="min-w-0 flex-1">
        <p className="font-medium">{label}</p>
        {valueSummary && <p className="settings-note">{valueSummary}</p>}
        {check.detail && <p className="settings-note">{check.detail}</p>}
      </div>
      <span className="max-w-[40%] text-right text-xs">{check.status || 'Unknown'}</span>
    </div>
  );
}

function RuntimeConfigField({
  label,
  value,
}: {
  label: string;
  value: string;
}) {
  return (
    <div className="min-w-0">
      <label className="mb-1 block text-sm font-medium text-csip-text">{label}</label>
      <p className="break-words text-sm leading-5 text-gray-500">{value}</p>
    </div>
  );
}

export default function SettingsPage() {
  if (process.env.NEXT_PUBLIC_CSIP_AUTH === 'local') {
    return <WorkspaceSettings system={<SystemSettings local />} />;
  }
  return <SystemSettings />;
}

function SystemSettings({ local = false }: { local?: boolean }) {
  const { data: readiness, isLoading, isFetching, refetch } = useQuery({
    queryKey: ['system-readiness'],
    queryFn: systemApi.readiness,
    refetchInterval: 30_000,
    retry: 1,
  });
  const checks = readiness?.checks ?? {};
  const cards = statusCards(checks);
  const issues = cards.filter(card => checks[card.key] && !checks[card.key].ok);
  const healthy = cards.filter(card => checks[card.key]?.ok);
  const missing = cards.filter(card => !checks[card.key]);
  const overallReady = readiness?.status === 'ok';

  return (
    <div>
      {!local && <div className="mb-8">
        <h1 className="text-2xl font-bold text-csip-text">Settings</h1>
        <p className="text-gray-500 mt-1">Review runtime configuration and service readiness</p>
      </div>}

      <div className="space-y-6">
        {!local && <div className="bg-white rounded-xl p-6 shadow-sm border border-sage-100">
          <div className="flex items-center gap-3 mb-4">
            <Key className="w-5 h-5 text-sage-700" />
            <h2 className="font-semibold text-csip-text">Runtime Configuration</h2>
          </div>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            <RuntimeConfigField
              label="DataForSEO Login"
              value="CSIP_DATAFORSEO_LOGIN"
            />
            <RuntimeConfigField
              label="DataForSEO Password"
              value="CSIP_DATAFORSEO_PASSWORD"
            />
            <RuntimeConfigField
              label="OpenAI GPT API Key"
              value="CSIP_OPENAI_API_KEY enables AI generation on self-hosted installs"
            />
            <RuntimeConfigField
              label="Primary GPT model"
              value="CSIP_DEFAULT_LLM defaults to gpt-4o-mini"
            />
            <RuntimeConfigField
              label="LLM request timeout"
              value="CSIP_LLM_REQUEST_TIMEOUT_SECONDS defaults to 90 seconds"
            />
            <RuntimeConfigField
              label="Anthropic fallback key"
              value="CSIP_ANTHROPIC_API_KEY is only used when a fallback or drill gate is enabled"
            />
            <RuntimeConfigField
              label="Anthropic fallback gate"
              value="CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM=false by default"
            />
            <RuntimeConfigField
              label="Anthropic-only drill gate"
              value="CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false by default"
            />
          </div>
          <p className="text-xs text-gray-500 mt-4">
            Secrets stay backend-only. Production uses GPT by default; Anthropic is unavailable unless an explicit fallback or drill flag is enabled.
          </p>
        </div>}

        <section className="ci-panel settings-form">
          <div className="settings-heading">
            <h2>Service status</h2>
            <button type="button" onClick={() => refetch()} disabled={isFetching}
              className="ci-secondary" aria-label="Refresh system status">
              <RefreshCw size={15} aria-hidden className={isFetching ? 'animate-spin' : ''} /> Refresh
            </button>
          </div>
          <p role="status" className="settings-note">
            {isLoading ? 'Checking services…' : !readiness ? 'Service status unavailable.'
              : overallReady ? 'The service is ready.' : 'The service is not ready.'}
            {Boolean(readiness?.http_status) && <span> Readiness endpoint returned HTTP {readiness?.http_status}.</span>}
          </p>
          {issues.length > 0 && <div className="mt-4">
            {issues.map(card => <StatusRow key={card.key} label={card.label} check={checks[card.key]} />)}
          </div>}
          {healthy.length > 0 && <details className="settings-detail">
            <summary>Healthy checks ({healthy.length})</summary>
            <div className="grid gap-x-6 lg:grid-cols-2">
              {healthy.map(card => <StatusRow key={card.key} label={card.label} check={checks[card.key]} />)}
            </div>
          </details>}
          {missing.length > 0 && <details className="settings-detail">
            <summary>{isLoading ? 'Pending' : 'Unreported'} checks ({missing.length})</summary>
            <ul className="grid gap-2 text-sm sm:grid-cols-2 lg:grid-cols-3">
              {missing.map(card => <li key={card.key}>{card.label}</li>)}
            </ul>
          </details>}
        </section>

        <details className="ci-panel settings-task" open={!local}>
          <summary>Background jobs and recovery</summary>
          <TaskRegistryPanel />
        </details>
      </div>
    </div>
  );
}
