import React from 'react';
import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import SettingsPage from '@/app/(dashboard)/settings/page';

const mockReadiness = vi.fn();

vi.mock('@/lib/api/system', () => ({
  systemApi: {
    readiness: () => mockReadiness(),
  },
}));

vi.mock('@/components/tasks/TaskRegistryPanel', () => ({
  TaskRegistryPanel: () => <div>Task registry panel</div>,
}));

function Wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({
    defaultOptions: {
      queries: { retry: false, gcTime: 0 },
      mutations: { retry: false },
    },
  });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe('SettingsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockReadiness.mockResolvedValue({
      status: 'unready',
      service: 'csip',
      http_status: 503,
      checks: {
        database: { ok: true, status: 'connected', critical: true },
        pgvector: { ok: true, status: 'installed', critical: true },
        vector_embedding_dimension: {
          ok: false,
          status: 'mismatch',
          critical: true,
          detail: 'vector_chunks.embedding is vector(1536) but CSIP_EMBEDDING_DIMENSION=1024',
          value: { current: 1536, expected: 1024, column_type: 'vector(1536)' },
        },
        projects_table: { ok: true, status: 'present', critical: true },
        domains_table: { ok: true, status: 'present', critical: true },
        pages_table: { ok: true, status: 'present', critical: true },
        content_gaps_table: { ok: true, status: 'present', critical: true },
        seo_data_table: { ok: true, status: 'present', critical: true },
        topic_nodes_table: { ok: true, status: 'present', critical: true },
        competitor_domains_table: { ok: true, status: 'present', critical: true },
        competitor_pages_table: { ok: true, status: 'present', critical: true },
        project_members_table: { ok: true, status: 'present', critical: true },
        gap_comments_table: { ok: true, status: 'present', critical: true },
        subscriptions_table: { ok: true, status: 'present', critical: true },
        usage_records_table: { ok: true, status: 'present', critical: true },
        project_billing_override_columns: { ok: true, status: 'present', critical: true },
        usage_records_project_scope_columns: { ok: true, status: 'present', critical: true },
        page_sitemap_provenance_columns: { ok: true, status: 'present', critical: true },
        competitor_sitemap_provenance_columns: { ok: true, status: 'present', critical: true },
        document_source_provenance_columns: { ok: true, status: 'present', critical: true },
        document_event_audit_columns: { ok: true, status: 'present', critical: true },
        gap_collaboration_columns: { ok: true, status: 'present', critical: true },
        gap_comment_metadata_columns: { ok: true, status: 'present', critical: true },
        strategy_run_audit_columns: { ok: true, status: 'present', critical: true },
        strategy_recommendation_evidence_columns: { ok: true, status: 'present', critical: true },
        strategy_gap_link_columns: { ok: true, status: 'present', critical: true },
        document_sources_table: { ok: true, status: 'present', critical: true },
        document_events_table: { ok: true, status: 'present', critical: true },
        document_retention_approvals_table: { ok: true, status: 'present', critical: true },
        crawl_runs_table: { ok: true, status: 'present', critical: true },
        crawl_run_urls_table: { ok: true, status: 'present', critical: true },
        strategy_runs_table: { ok: true, status: 'present', critical: true },
        strategy_recommendations_table: { ok: true, status: 'present', critical: true },
        strategy_recommendation_gap_links_table: { ok: true, status: 'present', critical: true },
        notifications_table: { ok: true, status: 'present', critical: true },
        strategy_review_events_table: { ok: true, status: 'present', critical: true },
        audit_events_table: { ok: true, status: 'present', critical: true },
        custom_future_check: {
          ok: false,
          status: 'failed',
          critical: true,
          detail: 'New backend readiness check needs attention',
        },
      },
    });
  });

  it('renders enterprise readiness checks and future backend checks', async () => {
    render(<SettingsPage />, { wrapper: Wrapper });

    expect(screen.getByText('Review runtime configuration and service readiness')).toBeInTheDocument();
    expect(screen.getByText('Runtime Configuration')).toBeInTheDocument();
    expect(screen.getByText('OpenAI GPT API Key')).toBeInTheDocument();
    expect(screen.getByText('CSIP_OPENAI_API_KEY enables AI generation on self-hosted installs')).toBeInTheDocument();
    expect(screen.getByText('Primary GPT model')).toBeInTheDocument();
    expect(screen.getByText('CSIP_DEFAULT_LLM defaults to gpt-4o-mini')).toBeInTheDocument();
    expect(screen.getByText('LLM request timeout')).toBeInTheDocument();
    expect(screen.getByText('CSIP_LLM_REQUEST_TIMEOUT_SECONDS defaults to 90 seconds')).toBeInTheDocument();
    expect(screen.getByText('Anthropic fallback key')).toBeInTheDocument();
    expect(screen.getByText('CSIP_ANTHROPIC_API_KEY is only used when a fallback or drill gate is enabled')).toBeInTheDocument();
    expect(screen.getByText('Anthropic fallback gate')).toBeInTheDocument();
    expect(screen.getByText('CSIP_ALLOW_ANTHROPIC_FALLBACK_LLM=false by default')).toBeInTheDocument();
    expect(screen.getByText('Anthropic-only drill gate')).toBeInTheDocument();
    expect(screen.getByText('CSIP_ALLOW_ANTHROPIC_ONLY_LLM=false by default')).toBeInTheDocument();
    expect(screen.getByText('Secrets stay backend-only. Production uses GPT by default; Anthropic is unavailable unless an explicit fallback or drill flag is enabled.')).toBeInTheDocument();
    expect(screen.getByText('Embedding dimension')).toBeInTheDocument();
    expect(await screen.findByText('current 1536 / expected 1024')).toBeInTheDocument();
    expect(screen.getByText('vector_chunks.embedding is vector(1536) but CSIP_EMBEDDING_DIMENSION=1024')).toBeInTheDocument();
    expect(screen.getByText('Projects')).toBeInTheDocument();
    expect(screen.getByText('Domains')).toBeInTheDocument();
    expect(screen.getByText('Pages')).toBeInTheDocument();
    expect(screen.getByText('Content gaps')).toBeInTheDocument();
    expect(screen.getByText('SEO data')).toBeInTheDocument();
    expect(screen.getByText('Topic ontology')).toBeInTheDocument();
    expect(screen.getByText('Competitors')).toBeInTheDocument();
    expect(screen.getByText('Competitor pages')).toBeInTheDocument();
    expect(screen.getByText('Project members')).toBeInTheDocument();
    expect(screen.getByText('Gap comments')).toBeInTheDocument();
    expect(screen.getByText('Subscriptions')).toBeInTheDocument();
    expect(screen.getByText('Usage records')).toBeInTheDocument();
    expect(screen.getByText('Billing overrides')).toBeInTheDocument();
    expect(screen.getByText('Project usage')).toBeInTheDocument();
    expect(screen.getByText('Page sitemap fields')).toBeInTheDocument();
    expect(screen.getByText('Competitor sitemap fields')).toBeInTheDocument();
    expect(screen.getByText('Source provenance fields')).toBeInTheDocument();
    expect(screen.getByText('Document audit fields')).toBeInTheDocument();
    expect(screen.getByText('Gap assignment fields')).toBeInTheDocument();
    expect(screen.getByText('Gap comment metadata')).toBeInTheDocument();
    expect(screen.getByText('Strategy run audit')).toBeInTheDocument();
    expect(screen.getByText('Strategy evidence fields')).toBeInTheDocument();
    expect(screen.getByText('Strategy link fields')).toBeInTheDocument();
    expect(screen.getByText('Document sources')).toBeInTheDocument();
    expect(screen.getByText('Document events')).toBeInTheDocument();
    expect(screen.getByText('Retention approvals')).toBeInTheDocument();
    expect(screen.getByText('Crawl runs')).toBeInTheDocument();
    expect(screen.getByText('Crawl URLs')).toBeInTheDocument();
    expect(screen.getByText('Strategy runs')).toBeInTheDocument();
    expect(screen.getByText('Recommendations')).toBeInTheDocument();
    expect(screen.getByText('Strategy gap links')).toBeInTheDocument();
    expect(screen.getByText('Strategy reviews')).toBeInTheDocument();
    expect(screen.getByText('Notifications')).toBeInTheDocument();
    expect(screen.getByText('Audit events')).toBeInTheDocument();
    expect(screen.getByText('Custom Future Check')).toBeInTheDocument();
    expect(screen.getByText('New backend readiness check needs attention')).toBeInTheDocument();
    expect(screen.getByText('Readiness endpoint returned HTTP 503.')).toBeInTheDocument();
  });
});
