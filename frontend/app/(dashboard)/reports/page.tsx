'use client';
import { usePipelineStep } from '@/lib/hooks/usePipelineStep';
import { useContext } from 'react';
import { GenerationEnabled, generationHint } from '@/lib/generation';

import { Suspense, useEffect, useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { projectsApi } from '@/lib/api/projects';
import {
  strategyApi,
  type StrategyEvidenceItem,
  type StrategyRecommendationEvent,
  type StrategyRun,
  type StrategyRunComparisonItem,
} from '@/lib/api/strategy';
import {
  ListPlus, Loader2, Download,
  Clock, TrendingUp, AlertTriangle,
  CheckCircle, XCircle, CircleDot, MessageSquare, Send, GitCompareArrows,
  PlusCircle, MinusCircle, ChevronLeft, ChevronRight, ShieldCheck, BarChart3,
} from 'lucide-react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { toast } from 'sonner';

const STATUS_CONFIG: Record<string, { bg: string; text: string; icon: React.ElementType; label: string }> = {
  proposed: { bg: 'bg-gray-100', text: 'text-gray-600', icon: CircleDot, label: 'Proposed' },
  accepted: { bg: 'bg-blue-50', text: 'text-blue-700', icon: CheckCircle, label: 'Accepted' },
  in_progress: { bg: 'bg-amber-100', text: 'text-amber-700', icon: Clock, label: 'In Progress' },
  completed: { bg: 'bg-green-100', text: 'text-green-700', icon: CheckCircle, label: 'Completed' },
  dismissed: { bg: 'bg-red-50', text: 'text-red-600', icon: XCircle, label: 'Dismissed' },
};

const REVIEW_ACTIVITY_PAGE_SIZE = 25;

type SnapshotRecord = Record<string, unknown>;
type SitemapInsight = {
  key: string;
  label: string;
  sourceId: string | null;
  owned: number;
  competitors: number;
  delta: number;
  detail?: string;
  examples?: Array<{ title: string; url: string }>;
};
type SitemapSource = {
  key: string;
  label: string;
  sourceId: string | null;
  url: string | null;
  sitemapUrl: string | null;
  pageCount: number;
  indexedPageCount: number;
  pagesWithMetadata: number;
  pagesWithLastmod: number;
  metadataCoverage: number;
  latestLastmod: string | null;
};

const EFFORT_LABEL: Record<string, string> = { low: 'Low effort', medium: 'Medium effort', high: 'High effort' };

function queryParam(value: string | null) {
  return value?.trim() || '';
}

function readableError(error: unknown) {
  return error instanceof Error && error.message ? error.message : 'Unexpected error';
}

function QueryErrorAlert({
  title,
  error,
  onRetry,
  retryLabel = 'Retry',
}: {
  title: string;
  error: unknown;
  onRetry?: () => void;
  retryLabel?: string;
}) {
  return (
    <div className="rounded-lg border border-red-100 bg-red-50 px-4 py-3 text-sm text-red-700" role="alert">
      <div className="flex items-start gap-2">
        <AlertTriangle className="mt-0.5 h-4 w-4 flex-shrink-0" />
        <div className="min-w-0 flex-1">
          <p className="font-medium">{title}</p>
          <p className="mt-1 break-words text-xs text-red-600">{readableError(error)}</p>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="mt-2 inline-flex items-center rounded-md border border-red-200 bg-white px-2.5 py-1 text-xs font-medium text-red-700 hover:bg-red-50"
            >
              {retryLabel}
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export default function ReportsPage() {
  return (
    <Suspense fallback={<div className="text-center py-12"><Loader2 className="w-8 h-8 animate-spin text-gray-500 mx-auto" /></div>}>
      <ReportsPageContent />
    </Suspense>
  );
}

function formatDate(value: string | null) {
  if (!value) return 'Not recorded';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return 'Not recorded';
  return date.toLocaleString();
}

function displayUser(userId: string | null) {
  if (!userId) return 'Unknown';
  if (userId === 'anonymous') return 'Local anonymous user';
  if (userId === 'api') return 'API automation';
  return userId;
}

function statusLabel(value: unknown) {
  if (typeof value !== 'string') return null;
  return STATUS_CONFIG[value]?.label || value.replace(/_/g, ' ');
}

function reviewEventSummary(event: StrategyRecommendationEvent) {
  if (event.event_type === 'status_change') {
    const from = statusLabel(event.event_metadata.from);
    const to = statusLabel(event.event_metadata.to);
    return from && to ? `${from} -> ${to}` : 'Status changed';
  }
  return event.body || event.event_type.replace(/_/g, ' ');
}

function compactRunLabel(run: { id: string; completed_at: string | null; queued_at: string | null; status: string }) {
  const dateLabel = formatDate(run.completed_at || run.queued_at);
  const shortId = run.id.slice(0, 8);
  return `${dateLabel === 'Not recorded' ? shortId : dateLabel} - ${run.status}`;
}

function snapshotNumber(snapshot: Record<string, unknown>, key: string) {
  const value = snapshot[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

function snapshotArrayCount(snapshot: Record<string, unknown>, key: string) {
  const value = snapshot[key];
  return Array.isArray(value) ? value.length : 0;
}

function asRecord(value: unknown): SnapshotRecord | null {
  return value && typeof value === 'object' && !Array.isArray(value) ? value as SnapshotRecord : null;
}

function recordArray(snapshot: SnapshotRecord, key: string): SnapshotRecord[] {
  const value = snapshot[key];
  return Array.isArray(value) ? value.map(asRecord).filter((item): item is SnapshotRecord => Boolean(item)) : [];
}

function numberValue(value: unknown) {
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

function stringValue(value: unknown) {
  return typeof value === 'string' && value.trim() ? value.trim() : null;
}

function segmentLabel(value: unknown) {
  const raw = stringValue(value) || 'unknown';
  return raw.replace(/[_-]/g, ' ');
}

function titleCase(value: string) {
  return value.replace(/\b\w/g, (letter) => letter.toUpperCase());
}

function formatCount(value: number) {
  return value.toLocaleString();
}

function deltaLabel(delta: number) {
  if (Math.abs(delta) < 0.005) return 'even';
  return delta > 0 ? `competitors +${formatCount(delta)}` : `owner +${formatCount(Math.abs(delta))}`;
}

function sitemapDeltaInsights(snapshot: SnapshotRecord, key: string): SitemapInsight[] {
  return recordArray(snapshot, key)
    .map((row) => {
      const owned = numberValue(row.owned);
      const competitors = numberValue(row.competitors);
      const delta = numberValue(row.delta);
      const label = titleCase(segmentLabel(row.segment));
      return {
        key: stringValue(row.source_id) || `${key}:${label}`,
        label,
        sourceId: stringValue(row.source_id),
        owned,
        competitors,
        delta,
      };
    })
    .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta));
}

function sitemapTopicInsights(snapshot: SnapshotRecord): SitemapInsight[] {
  return recordArray(snapshot, 'topic_coverage_gaps')
    .map((row) => {
      const examples = recordArray(row, 'competitor_examples')
        .map((example) => {
          const url = stringValue(example.url);
          if (!url) return null;
          return {
            url,
            title: stringValue(example.title) || url,
          };
        })
        .filter((item): item is { title: string; url: string } => Boolean(item));
      return {
        key: stringValue(row.source_id) || `topic:${stringValue(row.topic) || 'unknown'}`,
        label: stringValue(row.topic) || 'Unknown topic',
        sourceId: stringValue(row.source_id),
        owned: numberValue(row.owned),
        competitors: numberValue(row.competitors),
        delta: numberValue(row.delta),
        examples,
      };
    })
    .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta));
}

function sitemapQueryIntentInsights(snapshot: SnapshotRecord): SitemapInsight[] {
  const queryIntentCoverage = asRecord(snapshot.query_intent_coverage) || {};
  return recordArray(queryIntentCoverage, 'gaps')
    .map((row) => {
      const keywords = recordArray(row, 'top_keywords')
        .map((keyword) => stringValue(keyword.keyword))
        .filter((keyword): keyword is string => Boolean(keyword))
        .slice(0, 3);
      const queryVolume = numberValue(row.query_volume);
      const owned = numberValue(row.owned_sitemap_pages);
      const competitors = numberValue(row.competitor_sitemap_pages);
      const delta = numberValue(row.competitor_minus_owned_pages);
      return {
        key: stringValue(row.source_id) || `query-intent:${stringValue(row.intent) || 'unknown'}`,
        label: titleCase(segmentLabel(row.intent)),
        sourceId: stringValue(row.source_id),
        owned,
        competitors,
        delta,
        detail: [
          queryVolume > 0 ? `${formatCount(queryVolume)} searches` : null,
          keywords.length ? `keywords: ${keywords.join(', ')}` : null,
        ].filter(Boolean).join(' / '),
      };
    })
    .sort((a, b) => Math.abs(b.delta) - Math.abs(a.delta));
}

function sitemapSourceRows(snapshot: SnapshotRecord, key: string): SitemapSource[] {
  return recordArray(snapshot, key)
    .map((row) => {
      const label = stringValue(row.label) || stringValue(row.url) || 'Sitemap source';
      const pageCount = numberValue(row.page_count);
      const indexedPageCount = numberValue(row.indexed_page_count) || pageCount;
      const pagesWithMetadata = numberValue(row.pages_with_sitemap_metadata);
      const rawCoverage = numberValue(row.metadata_coverage);
      const metadataCoverage = rawCoverage > 0 || indexedPageCount === 0
        ? rawCoverage
        : pagesWithMetadata / indexedPageCount;
      return {
        key: stringValue(row.source_id) || `${key}:${label}`,
        label,
        sourceId: stringValue(row.source_id),
        url: stringValue(row.url),
        sitemapUrl: stringValue(row.sitemap_url),
        pageCount,
        indexedPageCount,
        pagesWithMetadata,
        pagesWithLastmod: numberValue(row.pages_with_sitemap_lastmod),
        metadataCoverage,
        latestLastmod: stringValue(row.latest_sitemap_lastmod),
      };
    })
    .sort((a, b) => (
      b.pagesWithMetadata - a.pagesWithMetadata ||
      b.pagesWithLastmod - a.pagesWithLastmod ||
      b.pageCount - a.pageCount
    ));
}

function sitemapSnapshotSummary(run: StrategyRun | undefined) {
  const snapshot = run?.sitemap_comparison_snapshot || {};
  const ownedPages = snapshotNumber(snapshot, 'owned_page_count');
  const competitorPages = snapshotNumber(snapshot, 'competitor_page_count');
  const topicGaps = snapshotArrayCount(snapshot, 'topic_coverage_gaps');
  const intentGaps = snapshotArrayCount(snapshot, 'intent_gaps');
  const queryIntentCoverage = snapshot.query_intent_coverage;
  const queryIntentGaps = (
    queryIntentCoverage &&
    typeof queryIntentCoverage === 'object' &&
    Array.isArray((queryIntentCoverage as { gaps?: unknown }).gaps)
  )
    ? (queryIntentCoverage as { gaps: unknown[] }).gaps.length
    : 0;

  if (ownedPages === 0 && competitorPages === 0 && topicGaps === 0 && intentGaps === 0 && queryIntentGaps === 0) {
    return null;
  }

  if (!competitorPages) return `${ownedPages} owned pages / no competitor pages to compare`;
  return `${ownedPages} owned pages / ${competitorPages} competitor pages / ${topicGaps} topic gaps / ${intentGaps + queryIntentGaps} intent gaps`;
}

function hasSitemapAnalysis(snapshot: SnapshotRecord) {
  return (
    snapshotNumber(snapshot, 'owned_page_count') > 0 ||
    snapshotNumber(snapshot, 'competitor_page_count') > 0 ||
    sitemapDeltaInsights(snapshot, 'url_type_gaps').length > 0 ||
    sitemapTopicInsights(snapshot).length > 0 ||
    sitemapDeltaInsights(snapshot, 'intent_gaps').length > 0 ||
    sitemapQueryIntentInsights(snapshot).length > 0 ||
    sitemapDeltaInsights(snapshot, 'freshness_comparison').length > 0 ||
    sitemapSourceRows(snapshot, 'owned_sitemap_sources').length > 0 ||
    sitemapSourceRows(snapshot, 'competitor_sitemap_sources').length > 0
  );
}

function SitemapInsightList({
  title,
  items,
  emptyLabel,
}: {
  title: string;
  items: SitemapInsight[];
  emptyLabel: string;
}) {
  return (
    <div className="min-w-0">
      <h4 className="text-xs font-semibold uppercase text-gray-500">{title}</h4>
      {items.length === 0 ? (
        <p className="mt-2 text-xs text-gray-400">{emptyLabel}</p>
      ) : (
        <div className="mt-2 divide-y divide-sage-100 border-y border-sage-100">
          {items.slice(0, 3).map((item) => (
            <div key={item.key} className="py-2">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-xs font-medium text-csip-text">{item.label}</p>
                  {item.sourceId && (
                    <p className="truncate text-xs text-gray-400">{item.sourceId}</p>
                  )}
                </div>
                <span className="shrink-0 text-xs font-semibold text-sage-700">{deltaLabel(item.delta)}</span>
              </div>
              <p className="mt-1 text-xs text-gray-500">
                {formatCount(item.owned)} owned / {formatCount(item.competitors)} competitor pages
                {item.detail ? ` / ${item.detail}` : ''}
              </p>
              {item.examples?.length ? (
                <div className="mt-1 flex flex-wrap gap-1">
                  {item.examples.slice(0, 2).map((example) => (
                    <a
                      key={example.url}
                      href={example.url}
                      target="_blank"
                      rel="noreferrer"
                      className="max-w-full truncate rounded-full border border-sage-200 px-2 py-0.5 text-xs font-medium text-sage-700 hover:bg-sage-50"
                    >
                      {example.title}
                    </a>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      )}
      {items.length > 3 && <p className="mt-1 text-xs text-gray-400">+{items.length - 3} more</p>}
    </div>
  );
}

function SitemapSourceLedger({
  title,
  sources,
  emptyLabel,
}: {
  title: string;
  sources: SitemapSource[];
  emptyLabel: string;
}) {
  return (
    <div className="min-w-0 rounded-lg border border-sage-100 bg-sage-50/40 p-3">
      <h4 className="text-xs font-semibold uppercase text-gray-500">{title}</h4>
      {sources.length === 0 ? (
        <p className="mt-2 text-xs text-gray-400">{emptyLabel}</p>
      ) : (
        <div className="mt-2 space-y-3">
          {sources.slice(0, 3).map((source) => (
            <div key={source.key} className="min-w-0">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  {source.url ? (
                    <a
                      href={source.url}
                      target="_blank"
                      rel="noreferrer"
                      className="block truncate text-xs font-medium text-csip-text hover:text-sage-700"
                    >
                      {source.label}
                    </a>
                  ) : (
                    <p className="truncate text-xs font-medium text-csip-text">{source.label}</p>
                  )}
                  {source.sourceId && <p className="truncate text-xs text-gray-400">{source.sourceId}</p>}
                </div>
                <span className="shrink-0 text-xs font-semibold text-sage-700">
                  {Math.round(source.metadataCoverage * 100)}% metadata
                </span>
              </div>
              <p className="mt-1 text-xs text-gray-500">
                {formatCount(source.pageCount)} pages / {formatCount(source.pagesWithMetadata)} with metadata /{' '}
                {formatCount(source.pagesWithLastmod)} with lastmod
              </p>
              {source.sitemapUrl ? (
                <a
                  href={source.sitemapUrl}
                  target="_blank"
                  rel="noreferrer"
                  className="mt-1 block truncate text-xs font-medium text-sage-700 hover:text-sage-800"
                >
                  {source.sitemapUrl}
                </a>
              ) : (
                <p className="mt-1 text-xs text-gray-400">No sitemap URL recorded</p>
              )}
              {source.latestLastmod && (
                <p className="mt-1 text-xs text-gray-400">Latest lastmod {formatDate(source.latestLastmod)}</p>
              )}
            </div>
          ))}
          {sources.length > 3 && <p className="text-xs text-gray-400">+{sources.length - 3} more sources</p>}
        </div>
      )}
    </div>
  );
}

function SitemapAnalysisPanel({ run, projectId }: { run: StrategyRun | undefined; projectId: string }) {
  const snapshot = run?.sitemap_comparison_snapshot || {};
  if (!hasSitemapAnalysis(snapshot)) return null;

  const ownedPages = snapshotNumber(snapshot, 'owned_page_count');
  const competitorPages = snapshotNumber(snapshot, 'competitor_page_count');
  const ownedSources = sitemapSourceRows(snapshot, 'owned_sitemap_sources');
  const competitorSources = sitemapSourceRows(snapshot, 'competitor_sitemap_sources');
  const urlTypeGaps = sitemapDeltaInsights(snapshot, 'url_type_gaps');
  const topicGaps = sitemapTopicInsights(snapshot);
  const intentGaps = sitemapDeltaInsights(snapshot, 'intent_gaps');
  const queryIntentGaps = sitemapQueryIntentInsights(snapshot);
  const freshnessRows = sitemapDeltaInsights(snapshot, 'freshness_comparison');

  return (
    <section className="ci-panel p-4 sm:p-5" aria-label="Sitemap competitive analysis">
      <div className="flex min-w-0 flex-col gap-3 [overflow-wrap:anywhere]">
        <div>
          <h2>Sitemap Competitive Analysis</h2>
        </div>
        <dl className="grid grid-cols-2 gap-3 rounded-lg bg-sage-50 p-3 text-sm lg:grid-cols-4">
          <div>
            <dt className="text-gray-400">Owned</dt>
            <dd className="font-semibold text-csip-text">{formatCount(ownedPages)} {ownedPages === 1 ? 'page' : 'pages'}</dd>
          </div>
          <div>
            <dt className="text-gray-400">Competitors</dt>
            <dd className="font-semibold text-csip-text">{formatCount(competitorPages)} pages</dd>
          </div>
          <div>
            <dt className="text-gray-400">Topic gaps</dt>
            <dd className="font-semibold text-csip-text">{competitorPages ? formatCount(topicGaps.length) : 'Unverified'}</dd>
          </div>
          <div>
            <dt className="text-gray-400">Intent gaps</dt>
            <dd className="font-semibold text-csip-text">{competitorPages ? formatCount(intentGaps.length + queryIntentGaps.length) : 'Unverified'}</dd>
          </div>
        </dl>
      </div>

      {!competitorSources.length && !competitorPages && (
        <p className="mt-3 text-sm text-amber-900">No competitor sources in this run. Competitive gaps are unverified. <Link className="underline" href={`/competitors?project_id=${encodeURIComponent(projectId)}`}>Add competitor</Link></p>
      )}
      {(ownedSources.length > 0 || competitorSources.length > 0) && (
      <div className="mt-4 grid gap-3 lg:grid-cols-2">
        <SitemapSourceLedger title="Owned Sitemap Sources" sources={ownedSources} emptyLabel="No owned sitemap sources recorded" />
        <SitemapSourceLedger title="Competitor Sitemap Sources" sources={competitorSources} emptyLabel="No competitor sitemap sources recorded" />
      </div>
      )}

      <div className="mt-4 grid gap-4 lg:grid-cols-3">
        {urlTypeGaps.length > 0 && <SitemapInsightList title="URL Type Gaps" items={urlTypeGaps} emptyLabel="No URL-type gaps recorded" />}
        {topicGaps.length > 0 && <SitemapInsightList title="Topic Coverage Gaps" items={topicGaps} emptyLabel="No topic gaps recorded" />}
        {intentGaps.length > 0 && <SitemapInsightList title="Sitemap Intent Gaps" items={intentGaps} emptyLabel="No sitemap intent gaps recorded" />}
        {queryIntentGaps.length > 0 && <SitemapInsightList title="Query Intent Demand" items={queryIntentGaps} emptyLabel="No SEO intent demand gaps recorded" />}
        {freshnessRows.length > 0 && <SitemapInsightList title="Freshness Comparison" items={freshnessRows} emptyLabel="No sitemap freshness data recorded" />}
      </div>
    </section>
  );
}

function llmAttemptSummary(run: StrategyRun | undefined) {
  const attempts = Array.isArray(run?.llm_attempts) ? run.llm_attempts : [];
  if (attempts.length === 0) return null;

  return attempts
    .slice(0, 4)
    .map((attempt) => {
      const provider = typeof attempt.provider === 'string' ? attempt.provider : 'provider';
      const model = typeof attempt.model === 'string' && attempt.model ? ` ${attempt.model}` : '';
      const status = typeof attempt.status === 'string' ? attempt.status.replace(/_/g, ' ') : 'recorded';
      const reason = typeof attempt.reason === 'string' && attempt.reason ? ` (${attempt.reason.replace(/_/g, ' ')})` : '';
      return `${provider}${model}: ${status}${reason}`;
    })
	    .join(' -> ');
}

function auditNumber(audit: Record<string, unknown>, key: string) {
  const value = audit[key];
  return typeof value === 'number' && Number.isFinite(value) ? value : 0;
}

const SITEMAP_SIGNAL_LABELS: Array<[string, string]> = [
  ['sitemap_url_type_gap_segments', 'URL type'],
  ['sitemap_intent_gap_segments', 'sitemap intent'],
  ['sitemap_depth_gap_segments', 'depth'],
  ['sitemap_topic_gap_segments', 'topic'],
  ['query_intent_coverage_gaps', 'query intent'],
];

function inputQualitySitemapSignalSummary(run: StrategyRun | undefined) {
  const inputCounts = run?.input_counts || {};
  const audit = asRecord(inputCounts.input_quality);
  const counts = asRecord(audit?.sitemap_signal_counts);
  if (!counts) return null;

  const activeSignals = SITEMAP_SIGNAL_LABELS
    .map(([field, label]) => ({ field, label, count: numberValue(counts[field]) }))
    .filter((item) => item.count > 0);
  const total = activeSignals.reduce((sum, item) => sum + item.count, 0);
  if (total === 0) return '0 sitemap gap signals';

  const labels = activeSignals
    .map((item) => `${item.label} ${formatCount(item.count)}`);
  return `${formatCount(total)} sitemap gap signals (${labels.join(', ')})`;
}

function evidenceQualitySummary(run: StrategyRun | undefined) {
  const inputCounts = run?.input_counts || {};
  const audit = inputCounts.evidence_quality;
  if (!audit || typeof audit !== 'object' || Array.isArray(audit)) return null;

  const evidenceAudit = audit as Record<string, unknown>;
  const persisted = auditNumber(evidenceAudit, 'persisted_recommendation_count');
  const dropped = auditNumber(evidenceAudit, 'dropped_without_evidence');
  const belowTarget = auditNumber(evidenceAudit, 'recommendations_below_target');
  const avg = evidenceAudit.avg_evidence_items;
  const avgLabel = typeof avg === 'number' && Number.isFinite(avg) ? avg.toFixed(1) : '0.0';

  if (persisted === 0 && dropped === 0 && belowTarget === 0) return null;
  return `${persisted} persisted, ${avgLabel} avg citations, ${belowTarget} below target, ${dropped} dropped`;
}

function inputQualityWarnings(run: StrategyRun | undefined) {
  const inputCounts = run?.input_counts || {};
  const audit = inputCounts.input_quality;
  if (!audit || typeof audit !== 'object' || Array.isArray(audit)) return [];
  const warnings = (audit as { warnings?: unknown }).warnings;
  if (!Array.isArray(warnings)) return [];
  return warnings.filter((item): item is Record<string, unknown> => (
    Boolean(item) && typeof item === 'object' && !Array.isArray(item)
  ));
}

function inputQualitySummary(run: StrategyRun | undefined) {
  const warnings = inputQualityWarnings(run).filter((item) => item.severity !== 'info');
  if (warnings.length === 0) return null;
  const labels = warnings
    .map((item) => (
      typeof item.message === 'string' && item.message
        ? item.message
        : typeof item.code === 'string'
          ? item.code.replace(/_/g, ' ')
          : null
    ))
    .filter((item): item is string => Boolean(item));
  return labels.length ? labels : ['Some inputs were unavailable when this report was generated.'];
}

function inputQualityTitle(run: StrategyRun | undefined) {
  const warnings = inputQualityWarnings(run);
  if (warnings.length === 0) return undefined;
  return warnings
    .map((item) => (
      typeof item.message === 'string' && item.message
        ? item.message
        : typeof item.code === 'string'
          ? item.code.replace(/_/g, ' ')
          : null
    ))
    .filter((item): item is string => Boolean(item))
    .join(' | ');
}

function formatPriorityDelta(value: number | null) {
  if (value === null || Math.abs(value) < 0.005) return '0';
  const sign = value > 0 ? '+' : '';
  return `${sign}${Math.round(value * 100)}`;
}

function changeLabel(value: string) {
  return value.replace(/_/g, ' ');
}

function fallbackCsvFilename(projectId: string) {
  return `csip_report_${projectId.replace(/[^a-zA-Z0-9_-]/g, '_')}.csv`;
}

function evidenceQualityBadgeLabel(quality?: Record<string, unknown>) {
  if (!quality || typeof quality !== 'object' || Array.isArray(quality)) return null;
  const adjusted = quality.priority_adjusted === true;
  const evidenceCount = typeof quality.evidence_item_count === 'number' ? quality.evidence_item_count : null;
  const sourceTypes = Array.isArray(quality.source_types) ? quality.source_types.length : null;

  if (adjusted) return 'Evidence capped';
  if (evidenceCount !== null && sourceTypes !== null) return `${evidenceCount} citations / ${sourceTypes} sources`;
  return null;
}

function EvidenceQualityBadge({ quality }: { quality?: Record<string, unknown> }) {
  const label = evidenceQualityBadgeLabel(quality);
  if (!label) return null;
  const adjusted = quality?.priority_adjusted === true;
  const penaltyReasons = quality?.penalty_reasons;
  const reasons = Array.isArray(penaltyReasons)
    ? penaltyReasons.filter((item): item is string => typeof item === 'string')
    : [];
  const title = reasons.length > 0 ? reasons.map((item) => item.replace(/_/g, ' ')).join(', ') : label;
  return (
    <span
      title={title}
      className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-xs font-medium ${
        adjusted
          ? 'border-amber-200 bg-amber-50 text-amber-700'
          : 'border-sage-200 bg-sage-50 text-sage-700'
      }`}
    >
      <ShieldCheck className="h-3 w-3" />
      {label}
    </span>
  );
}

function isSitemapEvidence(item: StrategyEvidenceItem) {
  const sourceType = item.source_type.toLowerCase();
  const sourceId = item.source_id?.toLowerCase() || '';
  return sourceType.includes('sitemap') || sourceId.startsWith('sitemap:');
}

function evidenceSourceLabel(item: StrategyEvidenceItem) {
  const label = item.source_type.replace(/_/g, ' ').trim();
  return label || 'evidence';
}

function evidenceMetricLabel(item: StrategyEvidenceItem) {
  const value = item.value;
  if (!item.metric || value === undefined || value === null || value === '') return null;
  return `${item.metric.replace(/_/g, ' ')} ${String(value)}`;
}

function evidenceDisplayLabel(item: StrategyEvidenceItem) {
  return [item.label, evidenceMetricLabel(item)].filter(Boolean).join(' · ') || item.source_id || evidenceSourceLabel(item);
}

function evidenceTitle(item: StrategyEvidenceItem) {
  return [
    evidenceSourceLabel(item),
    item.label,
    evidenceMetricLabel(item),
    item.source_id ? `source: ${item.source_id}` : null,
    item.url ? `url: ${item.url}` : null,
    item.observed_at ? `observed: ${formatDate(item.observed_at)}` : null,
  ].filter(Boolean).join(' | ');
}

function prioritizedEvidenceItems(items: StrategyEvidenceItem[]) {
  return [...items].sort((a, b) => {
    const sitemapDelta = Number(isSitemapEvidence(b)) - Number(isSitemapEvidence(a));
    if (sitemapDelta !== 0) return sitemapDelta;
    const sourceIdDelta = Number(Boolean(b.source_id)) - Number(Boolean(a.source_id));
    if (sourceIdDelta !== 0) return sourceIdDelta;
    return 0;
  });
}

function EvidenceList({ items }: { items?: StrategyEvidenceItem[] }) {
  if (!items?.length) return null;
  return (
    <ul className="mt-3 space-y-2 text-xs">
      {prioritizedEvidenceItems(items).map((item, index) => {
        const label = evidenceDisplayLabel(item);
        return (
          <li key={index} title={evidenceTitle(item)}>
            <span className="mr-2 font-medium">{titleCase(evidenceSourceLabel(item))}</span>
            {item.url && /^https?:\/\//i.test(item.url)
              ? <a href={item.url} target="_blank" rel="noreferrer" className="text-[var(--ci-accent)] underline underline-offset-2">{label}</a>
              : label}
          </li>
        );
      })}
    </ul>
  );
}

function ComparisonRows({
  title,
  items,
  icon: Icon,
  tone,
}: {
  title: string;
  items: StrategyRunComparisonItem[];
  icon: React.ElementType;
  tone: string;
}) {
  if (items.length === 0) return null;
  return (
    <div>
      <div className={`mb-2 flex items-center gap-1.5 text-xs font-semibold ${tone}`}>
        <Icon className="h-3.5 w-3.5" />
        {title}
      </div>
      <div className="divide-y divide-sage-100 border-y border-sage-100">
        {items.slice(0, 3).map((item) => {
          const rec = item.compare || item.base;
          if (!rec) return null;
          return (
            <div key={item.key} className="py-2">
              <div className="flex items-start justify-between gap-3">
                <p className="text-xs font-medium text-csip-text">{rec.title}</p>
                {item.priority_delta !== null && (
                  <span className="shrink-0 text-xs font-medium text-gray-500">
                    {formatPriorityDelta(item.priority_delta)}
                  </span>
                )}
              </div>
              {item.changes.length > 0 && (
                <p className="mt-1 text-xs text-gray-500">
                  {item.changes.slice(0, 4).map(changeLabel).join(', ')}
                </p>
              )}
            </div>
          );
        })}
      </div>
      {items.length > 3 && <p className="mt-1 text-xs text-gray-400">+{items.length - 3} more</p>}
    </div>
  );
}

function StatusBadge({
  status,
  recId,
  title,
  projectId,
}: {
  status: string;
  recId: string;
  title: string;
  projectId: string;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(false);

  const updateMut = useMutation({
    mutationFn: (newStatus: string) => strategyApi.updateStatus(projectId, recId, newStatus),
    onSuccess: (_data, newStatus) => {
      queryClient.invalidateQueries({ queryKey: ['recommendations', projectId] });
      queryClient.invalidateQueries({ queryKey: ['recommendation-events', projectId, recId] });
      toast.success(`Recommendation marked as ${newStatus}`);
      setOpen(false);
    },
    onError: () => toast.error('Failed to update status'),
  });

  const current = STATUS_CONFIG[status] || STATUS_CONFIG.proposed;
  const CurrentIcon = current.icon;
  const otherStatuses = Object.entries(STATUS_CONFIG).filter(([key]) => key !== status);

  return (
    <div className="relative">
      <button
        aria-expanded={open} aria-label={current.label + ' status for ' + title}
        onClick={() => setOpen(!open)}
        className={`inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium rounded-full border transition-colors ${current.bg} ${current.text} border-transparent hover:border-current`}
      >
        <CurrentIcon className="w-3 h-3" />
        {current.label}
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div className="absolute right-0 top-full mt-1 z-20 bg-white rounded-lg shadow-lg border border-gray-200 py-1 min-w-[140px]">
            {otherStatuses.map(([key, cfg]) => {
              const Icon = cfg.icon;
              return (
                <button
                  key={key}
                  onClick={() => updateMut.mutate(key)}
                  disabled={updateMut.isPending}
                  className={`w-full flex items-center gap-2 px-3 py-2 text-xs hover:bg-gray-50 ${cfg.text} disabled:opacity-50`}
                >
                  <Icon className="w-3.5 h-3.5" />
                  Mark as {cfg.label}
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}

function ReviewActivity({
  projectId,
  recId,
  title,
  initialOpen = false,
}: {
  projectId: string;
  recId: string;
  title: string;
  initialOpen?: boolean;
}) {
  const queryClient = useQueryClient();
  const [open, setOpen] = useState(initialOpen);
  const [draft, setDraft] = useState('');
  const [skip, setSkip] = useState(0);
  const {
    data,
    isLoading,
    isError,
    error,
    refetch,
  } = useQuery({
    queryKey: ['recommendation-events', projectId, recId, skip],
    queryFn: () => strategyApi.events(projectId, recId, skip, REVIEW_ACTIVITY_PAGE_SIZE),
    enabled: open && !!projectId && !!recId,
  });

  const commentMut = useMutation({
    mutationFn: () => strategyApi.addComment(projectId, recId, draft),
    onSuccess: () => {
      setDraft('');
      setSkip(0);
      queryClient.invalidateQueries({ queryKey: ['recommendation-events', projectId, recId] });
      toast.success('Review note added');
    },
    onError: (error: Error) => toast.error(`Failed to add review note: ${error.message}`),
  });

  const events = data?.events ?? [];
  const total = data?.total ?? 0;
  const shownStart = total === 0 ? 0 : skip + 1;
  const shownEnd = Math.min(skip + events.length, total);
  const hasNewer = skip > 0;
  const hasOlder = skip + REVIEW_ACTIVITY_PAGE_SIZE < total;

  useEffect(() => {
    setOpen(initialOpen);
    setDraft('');
    setSkip(0);
  }, [projectId, recId, initialOpen]);

  return (
    <div className="mt-3 border-t border-gray-100 pt-3">
      <button
        aria-expanded={open} aria-label={'Review ' + title}
        onClick={() => setOpen(!open)}
        className="inline-flex items-center gap-1.5 text-xs font-medium text-sage-700 hover:text-sage-800"
      >
        <MessageSquare className="h-3.5 w-3.5" />
        Review
      </button>
      {open && (
        <div className="mt-2 space-y-2">
          {isLoading ? (
            <div className="flex items-center gap-2 text-xs text-gray-500">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Loading review activity
            </div>
          ) : isError ? (
            <QueryErrorAlert
              title="Unable to load review activity"
              error={error}
              onRetry={() => {
                void refetch();
              }}
              retryLabel="Retry review activity"
            />
          ) : events.length === 0 ? (
            <p className="text-xs text-gray-500">No review activity</p>
          ) : (
            <div className="space-y-2">
              {events.map((event) => (
                <div key={event.id} className="rounded-lg bg-white/70 px-3 py-2 text-xs border border-sage-100">
                  <div className="flex items-center justify-between gap-3">
                    <span className="font-medium text-csip-text">
                      {event.event_type === 'status_change' ? 'Status' : 'Note'}
                    </span>
                    <span className="text-xs text-gray-400">
                      {displayUser(event.actor_user_id)} - {formatDate(event.created_at)}
                    </span>
                  </div>
                  <p className="mt-1 text-gray-600">{reviewEventSummary(event)}</p>
                  {event.event_type === 'status_change' && event.body && (
                    <p className="mt-1 text-gray-500">{event.body}</p>
                  )}
                </div>
              ))}
            </div>
          )}
          {total > 0 && (
            <div className="flex items-center justify-between text-xs text-gray-500">
              <span>
                Showing {shownStart}-{shownEnd} of {total} review items
              </span>
              <div className="flex items-center gap-1">
                <button
                  type="button"
                  onClick={() => setSkip((value) => Math.max(0, value - REVIEW_ACTIVITY_PAGE_SIZE))}
                  disabled={!hasNewer}
                  className="inline-flex h-7 w-7 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-sage-50 hover:text-sage-700 disabled:opacity-40"
                  title="Newer review activity"
                  aria-label="Newer review activity"
                >
                  <ChevronLeft className="h-3.5 w-3.5" />
                </button>
                <button
                  type="button"
                  onClick={() => setSkip((value) => value + REVIEW_ACTIVITY_PAGE_SIZE)}
                  disabled={!hasOlder}
                  className="inline-flex h-7 w-7 items-center justify-center rounded-md text-gray-400 transition-colors hover:bg-sage-50 hover:text-sage-700 disabled:opacity-40"
                  title="Older review activity"
                  aria-label="Older review activity"
                >
                  <ChevronRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          )}
          <div className="flex items-start gap-2">
            <textarea
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              rows={2}
              className="min-h-[52px] flex-1 resize-none rounded-lg border border-sage-200 bg-white px-3 py-2 text-xs text-gray-700 outline-none focus:border-sage-500"
              placeholder="Add review note"
            />
            <button
              onClick={() => commentMut.mutate()}
              disabled={!draft.trim() || commentMut.isPending}
              className="inline-flex h-[52px] items-center justify-center rounded-lg bg-sage-500 px-3 text-white hover:bg-sage-600 disabled:opacity-50"
              aria-label="Add review note"
            >
              {commentMut.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Send className="h-3.5 w-3.5" />}
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function ReportsPageContent() {
  const searchParams = useSearchParams();
  const linkedProjectParam = queryParam(searchParams.get('project_id'));
  const linkedRunParam = queryParam(searchParams.get('strategy_run_id'));
  const linkedRecommendationParam = queryParam(searchParams.get('recommendation_id'));
  const {
    data: projects = [],
    isLoading: isProjectsLoading,
    isError: isProjectsError,
    error: projectsError,
    refetch: refetchProjects,
  } = useQuery({ queryKey: ['projects'], queryFn: projectsApi.list });
  const [selectedProject, setSelectedProject] = useState(linkedProjectParam);
  const [selectedRunId, setSelectedRunId] = useState(linkedRunParam);
  const [linkedRecommendationId, setLinkedRecommendationId] = useState(linkedRecommendationParam);
  const [compareBaseRunId, setCompareBaseRunId] = useState('');
  const projectId = selectedProject || projects[0]?.id || '';

  useEffect(() => {
    setSelectedProject(linkedProjectParam);
    setSelectedRunId(linkedRunParam);
    setLinkedRecommendationId(linkedRecommendationParam);
    setCompareBaseRunId('');
  }, [linkedProjectParam, linkedRunParam, linkedRecommendationParam]);

  const {
    data: strategyRuns = [],
    isError: isStrategyRunsError,
    error: strategyRunsError,
    refetch: refetchStrategyRuns,
  } = useQuery({
    queryKey: ['strategy-runs', projectId],
    queryFn: () => strategyApi.runs(projectId, 5),
    enabled: !!projectId,
    refetchInterval: 5000,
  });
  const latestRunWithRecommendations = strategyRuns.find((run) => run.recommendation_count > 0);
  const activeRunId = selectedRunId || latestRunWithRecommendations?.id || '';
  const selectedActiveRun = strategyRuns.find((run) => run.id === activeRunId);
  const activeRun = selectedActiveRun || (!selectedRunId ? latestRunWithRecommendations || strategyRuns[0] : undefined);
  const activeRunSitemapSummary = sitemapSnapshotSummary(activeRun);
  const activeRunLlmAttemptSummary = llmAttemptSummary(activeRun);
  const activeRunEvidenceQualitySummary = evidenceQualitySummary(activeRun);
  const activeRunInputQualitySummary = inputQualitySummary(activeRun);
  const activeRunInputQualityTitle = inputQualityTitle(activeRun);
  const activeRunSitemapSignalSummary = inputQualitySitemapSignalSummary(activeRun);
  const comparisonCandidates = strategyRuns.filter(
    (run) => run.id !== activeRunId && run.recommendation_count > 0
  );
  const comparisonBaseRunId = (
    compareBaseRunId &&
    compareBaseRunId !== activeRunId &&
    comparisonCandidates.some((run) => run.id === compareBaseRunId)
  )
    ? compareBaseRunId
    : comparisonCandidates[0]?.id || '';

  const {
    data: recommendations = [],
    isLoading: isRecommendationsLoading,
    isError: isRecommendationsError,
    error: recommendationsError,
    refetch: refetchRecommendations,
  } = useQuery({
    queryKey: ['recommendations', projectId, activeRunId || 'latest', linkedRecommendationId || 'all'],
    queryFn: () => strategyApi.list(
      projectId,
      linkedRecommendationId
        ? {
          recommendationId: linkedRecommendationId,
          ...(activeRunId ? { strategyRunId: activeRunId } : { scope: 'all' as const }),
        }
        : activeRunId
          ? { strategyRunId: activeRunId }
          : { scope: 'latest' }
    ),
    enabled: !!projectId,
  });

  const {
    data: runComparison,
    isLoading: isComparisonLoading,
    isError: isComparisonError,
    error: comparisonError,
    refetch: refetchComparison,
  } = useQuery({
    queryKey: ['strategy-run-comparison', projectId, comparisonBaseRunId, activeRunId],
    queryFn: () => strategyApi.compareRuns(projectId, comparisonBaseRunId, activeRunId),
    enabled: !!projectId && !!comparisonBaseRunId && !!activeRunId,
  });

  const ai = useContext(GenerationEnabled);
  const generateMut = usePipelineStep({
    mutationFn: () => strategyApi.generate(projectId),
    invalidateKeys: [['recommendations', projectId], ['strategy-runs', projectId]],
    onComplete: (data) => {
      if (data.strategy_run_id) {
        setSelectedRunId(data.strategy_run_id);
        setLinkedRecommendationId('');
        setCompareBaseRunId('');
      }
    },
  });

  const handleExportCSV = async () => {
    try {
      const { blob, filename } = await strategyApi.exportCsv(projectId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename || fallbackCsvFilename(projectId);
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      URL.revokeObjectURL(url);
      toast.success('CSV exported');
    } catch (err) {
      console.error('CSV export failed:', err);
      toast.error('CSV export failed');
    }
  };

  const [category, setCategory] = useState('');
  useEffect(() => setCategory(''), [activeRunId, projectId, linkedRecommendationId]);
  const categories = Array.from(new Set(recommendations.map(rec => rec.category).filter(Boolean)));
  const visible = category && categories.includes(category)
    ? recommendations.filter(rec => rec.category === category)
    : recommendations;
  const projectQuery = '?project_id=' + encodeURIComponent(projectId);
  const latestRun = strategyRuns[0];
  const showInitialLoading = isProjectsLoading || (!!projectId && isRecommendationsLoading);
  const clearLinkedRecommendation = () => setLinkedRecommendationId('');

  return (
    <div>
      <div className="ci-title">
        <h1>Strategy</h1>
        <div className="flex min-w-0 flex-wrap gap-2 items-center">
          {projects.length > 1 && (
            <select
              aria-label="Project" value={projectId}
              onChange={(e) => {
                setSelectedProject(e.target.value);
                setSelectedRunId('');
                setLinkedRecommendationId('');
                setCompareBaseRunId('');
              }}
              className="ci-control min-w-0 max-w-full">
              {projects.map((p) => (<option key={p.id} value={p.id}>{p.name}</option>))}
            </select>
          )}
          {strategyRuns.length > 1 && (
            <select
              value={activeRunId}
              onChange={(e) => {
                setSelectedRunId(e.target.value);
                setLinkedRecommendationId('');
                setCompareBaseRunId('');
              }}
              className="ci-control min-w-0 max-w-full"
              aria-label="Strategy run"
            >
              {activeRunId && !strategyRuns.some((run) => run.id === activeRunId) && (
                <option value={activeRunId}>Linked run {activeRunId}</option>
              )}
              {strategyRuns.map((run) => (
                <option key={run.id} value={run.id}>
                  {compactRunLabel(run)}
                </option>
              ))}
            </select>
          )}
          {projectId && (
            <>
              <button onClick={handleExportCSV}
                className="ci-secondary">
                <Download className="w-4 h-4" /> Export gaps CSV
              </button>
              <button onClick={() => generateMut.run()} disabled={!ai || generateMut.isRunning}
                className="ci-primary">
                {generateMut.isRunning ? <Loader2 className="w-4 h-4 animate-spin" /> : <ListPlus className="w-4 h-4" />}
                Generate strategy
              </button>
            </>
          )}
        </div>
      </div>

      {projectId && !ai && <p className="mb-4 text-sm text-gray-600">{generationHint}</p>}
      {isProjectsError ? (
        <QueryErrorAlert
          title="Unable to load projects"
          error={projectsError}
          onRetry={() => {
            void refetchProjects();
          }}
          retryLabel="Retry projects"
        />
      ) : showInitialLoading ? (
        <div className="text-center py-12"><Loader2 className="w-8 h-8 animate-spin text-gray-500 mx-auto" /></div>
      ) : projects.length === 0 ? (
        <section className="ci-panel p-6">
          <h2>No projects available</h2>
          <p className="mt-2 mb-5 text-gray-500">Create a project to plan new pages and updates.</p>
          <Link href="/projects" className="ci-primary">Create project</Link>
        </section>
      ) : isRecommendationsError ? (
        <QueryErrorAlert
          title="Unable to load strategy recommendations"
          error={recommendationsError}
          onRetry={() => {
            void refetchRecommendations();
          }}
          retryLabel="Retry recommendations"
        />
      ) : linkedRecommendationId && recommendations.length === 0 ? (
        <div className="bg-white rounded-xl border border-sage-100 p-8">
          <div className="max-w-md mx-auto text-center">
            <MessageSquare className="w-12 h-12 text-sage-300 mx-auto mb-4" />
            <h3 className="text-lg font-semibold text-csip-text mb-2">Linked recommendation not found</h3>
            <p className="text-sm text-gray-500 mb-4">
              This review notification points to a recommendation that is no longer available in the selected project or run.
            </p>
            <button
              type="button"
              onClick={clearLinkedRecommendation}
              className="inline-flex items-center gap-2 rounded-lg bg-sage-500 px-4 py-2 text-sm font-medium text-white hover:bg-sage-600"
            >
              Show all recommendations
            </button>
          </div>
        </div>
      ) : recommendations.length === 0 ? (
        <>
          {isStrategyRunsError && (
            <div className="mb-6">
              <QueryErrorAlert
                title="Unable to load strategy run history"
                error={strategyRunsError}
                onRetry={() => {
                  void refetchStrategyRuns();
                }}
                retryLabel="Retry run history"
              />
            </div>
          )}
          <section className="ci-panel p-5 sm:p-7">
            <h2>{activeRun ? 'No recommendations in this run' : 'No strategy generated yet'}</h2>
            {activeRun?.error && <p role="alert" className="my-2 [overflow-wrap:anywhere] text-[var(--ci-danger)]">{activeRun.error}</p>}
            <p className="mt-2 mb-5 text-gray-500 max-w-prose">
              Review the topics, search demand and competitors you want to include before generating recommendations.
            </p>
            <div className="flex flex-wrap gap-3">
              <Link href={'/coverage' + projectQuery} className="ci-secondary">Check coverage</Link>
              <Link href={'/seo' + projectQuery} className="ci-secondary">Review opportunities</Link>
              <Link href={'/competitors' + projectQuery} className="ci-secondary">Check competitors</Link>
            </div>
          </section>
        </>
      ) : (
        <>
          {linkedRecommendationId && (
            <div className="mb-6 flex flex-col gap-3 rounded-lg border border-sage-200 bg-sage-50 px-4 py-3 text-sm text-sage-800 sm:flex-row sm:items-center sm:justify-between">
              <span className="min-w-0">
                Showing linked recommendation <span className="font-medium">{linkedRecommendationId}</span>
              </span>
              <button
                type="button"
                onClick={clearLinkedRecommendation}
                className="inline-flex items-center justify-center rounded-md border border-sage-200 bg-white px-3 py-1.5 text-xs font-medium text-sage-700 hover:bg-sage-100"
              >
                Show all recommendations
              </button>
            </div>
          )}
          {isStrategyRunsError && (
            <div className="mb-6">
              <QueryErrorAlert
                title="Unable to load strategy run history"
                error={strategyRunsError}
                onRetry={() => {
                  void refetchStrategyRuns();
                }}
                retryLabel="Retry run history"
              />
            </div>
          )}
          {activeRunInputQualitySummary && (
            <aside aria-label="Report limitations" className="mb-5 flex items-start gap-2 rounded-lg bg-amber-50 p-3 text-sm text-amber-800" title={activeRunInputQualityTitle}>
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
              <div className="min-w-0 [overflow-wrap:anywhere]">
                <strong className="font-medium">Report limitations</strong>
                {activeRunInputQualitySummary.map((message, index) => <p key={index}>{message}</p>)}
              </div>
            </aside>
          )}
          <section className="ci-panel mb-6 divide-y divide-[var(--ci-line)] [overflow-wrap:anywhere]">
            <div className="flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
              <h2>Recommendations <span className="text-gray-500 font-normal">({visible.length})</span></h2>
              <div className="flex min-w-0 flex-wrap items-center gap-4">
                {activeRun && <a className="text-sm underline text-[var(--ci-accent)]" href="#run-details">Run details</a>}
                {categories.length > 1 && (
                  <select className="ci-control min-w-0 max-w-full" value={category} aria-label="Recommendation category"
                    onChange={event => setCategory(event.target.value)}>
                    <option value="">All categories</option>
                    {categories.map(value => <option key={value} value={value}>{titleCase(value.replace(/_/g, ' '))}</option>)}
                  </select>
                )}
              </div>
            </div>
            {visible.map(rec => (
              <article key={rec.id} className="p-4 sm:p-5">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1 basis-72">
                    <h3>{rec.title}</h3>
                    <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-gray-500">
                      <span className="font-medium text-[var(--ci-accent)]">Priority {(rec.priority * 100).toFixed(0)}</span>
                      <span>{titleCase((rec.category || 'new_content').replace(/_/g, ' '))}</span>
                      <span>{EFFORT_LABEL[rec.effort_estimate] || rec.effort_estimate}</span>
                      <span>{titleCase(rec.impact_estimate)} impact</span>
                    </div>
                  </div>
                  <div className="ml-auto">
                    <StatusBadge status={rec.status || 'proposed'} title={rec.title} recId={rec.id} projectId={projectId} />
                  </div>
                </div>
                <p className="mt-3 max-w-prose leading-relaxed">{rec.description}</p>
                {(rec.reasoning || !!rec.evidence_items?.length) && (
                  <details className="mt-3 text-sm">
                    <summary className="w-fit cursor-pointer font-medium text-[var(--ci-accent)]">
                      Why this recommendation?{rec.evidence_items?.length ? ` (${rec.evidence_items.length} ${rec.evidence_items.length === 1 ? 'source' : 'sources'})` : ''}
                    </summary>
                    {rec.reasoning && <p className="mt-2 max-w-prose text-gray-500">{rec.reasoning}</p>}
                    <EvidenceList items={rec.evidence_items} />
                  </details>
                )}
                <div className="mt-2 empty:hidden"><EvidenceQualityBadge quality={rec.evidence_quality} /></div>
                <ReviewActivity
                  projectId={projectId} title={rec.title} recId={rec.id}
                  initialOpen={linkedRecommendationId === rec.id}
                />
              </article>
            ))}
          </section>

          {activeRun && (
            <div id="run-details" className="ci-panel p-4 sm:p-5 mb-6 scroll-mt-5">
              <div className="flex min-w-0 flex-col gap-3 [overflow-wrap:anywhere]">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h2>Run details</h2>
                    <span className="px-2 py-0.5 rounded-full bg-sage-100 text-sage-700 text-xs font-medium">
                      {activeRun.status}
                    </span>
                    {latestRun?.id === activeRun.id && (
                      <span className="px-2 py-0.5 rounded-full bg-gray-100 text-gray-600 text-xs font-medium">
                        latest
                      </span>
                    )}
                  </div>
                  <p className="text-xs text-gray-500 mt-1">
                    {[activeRun.llm_provider, activeRun.llm_model, activeRun.prompt_version].filter(Boolean).join(' / ')}
                  </p>
                  {activeRunSitemapSummary && (
                    <p className="mt-1 text-xs text-gray-500">
                      Sitemap snapshot: {activeRunSitemapSummary}
                    </p>
                  )}
	                  {activeRunLlmAttemptSummary && (
	                    <p className="mt-1 text-xs text-gray-500">
	                      LLM path: {activeRunLlmAttemptSummary}
	                    </p>
	                  )}
	                  {activeRunEvidenceQualitySummary && (
	                    <p className="mt-1 inline-flex max-w-full items-center gap-1 text-xs text-gray-500">
	                      <ShieldCheck className="h-3.5 w-3.5 flex-shrink-0 text-sage-600" />
	                      <span className="min-w-0 whitespace-normal [overflow-wrap:anywhere]">Evidence audit: {activeRunEvidenceQualitySummary}</span>
	                    </p>
	                  )}
                  {activeRunSitemapSignalSummary && (
                    <p className="mt-1 inline-flex max-w-full items-center gap-1 text-xs text-gray-500">
                      <BarChart3 className="h-3.5 w-3.5 flex-shrink-0 text-sage-600" />
                      <span className="min-w-0 whitespace-normal [overflow-wrap:anywhere]">Sitemap signal audit: {activeRunSitemapSignalSummary}</span>
                    </p>
                  )}
	                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-2 text-xs text-gray-500">
  
                  {activeRun.initiated_by_user_id && <p>Started by {activeRun.initiated_by_user_id}</p>}
                  <p>{formatDate(activeRun.completed_at || activeRun.queued_at)}</p>
                </div>
              </div>
              {activeRun.error && (
                <p className="mt-3 text-xs text-red-600 bg-red-50 rounded-lg p-2">{activeRun.error}</p>
              )}
              {comparisonCandidates.length > 0 && (
                <div className="mt-4 border-t border-sage-100 pt-4">
                  <div className="flex flex-col gap-3 lg:flex-row lg:items-center lg:justify-between">
                    <div className="flex items-center gap-2">
                      <GitCompareArrows className="h-4 w-4 text-sage-600" />
                      <h4 className="text-sm font-semibold text-csip-text">Run Comparison</h4>
                    </div>
                    <select
                      value={comparisonBaseRunId}
                      onChange={(event) => setCompareBaseRunId(event.target.value)}
                      className="max-w-full rounded-lg border border-sage-200 px-3 py-2 text-xs"
                      aria-label="Compare strategy run against"
                    >
                      {comparisonCandidates.map((run) => (
                        <option key={run.id} value={run.id}>
                          {compactRunLabel(run)}
                        </option>
                      ))}
                    </select>
                  </div>

                  {isComparisonLoading ? (
                    <div className="mt-3 flex items-center gap-2 text-xs text-gray-500">
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      Comparing runs
                    </div>
                  ) : isComparisonError ? (
                    <div className="mt-3">
                      <QueryErrorAlert
                        title="Unable to compare strategy runs"
                        error={comparisonError}
                        onRetry={() => {
                          void refetchComparison();
                        }}
                        retryLabel="Retry comparison"
                      />
                    </div>
                  ) : runComparison ? (
                    <div className="mt-4 space-y-4">
                      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                        <div className="rounded-lg bg-green-50 px-3 py-2">
                          <p className="text-xs font-medium text-green-700">Added</p>
                          <p className="text-lg font-bold text-green-800">{runComparison.summary.added}</p>
                        </div>
                        <div className="rounded-lg bg-red-50 px-3 py-2">
                          <p className="text-xs font-medium text-red-600">Removed</p>
                          <p className="text-lg font-bold text-red-700">{runComparison.summary.removed}</p>
                        </div>
                        <div className="rounded-lg bg-amber-50 px-3 py-2">
                          <p className="text-xs font-medium text-amber-700">Changed</p>
                          <p className="text-lg font-bold text-amber-800">{runComparison.summary.changed}</p>
                        </div>
                        <div className="rounded-lg bg-sage-50 px-3 py-2">
                          <p className="text-xs font-medium text-sage-700">Unchanged</p>
                          <p className="text-lg font-bold text-sage-800">{runComparison.summary.unchanged}</p>
                        </div>
                      </div>
                      <div className="grid gap-4 lg:grid-cols-3">
                        <ComparisonRows
                          title="Added"
                          items={runComparison.added}
                          icon={PlusCircle}
                          tone="text-green-700"
                        />
                        <ComparisonRows
                          title="Changed"
                          items={runComparison.changed}
                          icon={TrendingUp}
                          tone="text-amber-700"
                        />
                        <ComparisonRows
                          title="Removed"
                          items={runComparison.removed}
                          icon={MinusCircle}
                          tone="text-red-600"
                        />
                      </div>
                    </div>
                  ) : null}
                </div>
              )}
            </div>
          )}

          <SitemapAnalysisPanel run={activeRun} projectId={projectId} />
        </>
      )}
    </div>
  );
}
