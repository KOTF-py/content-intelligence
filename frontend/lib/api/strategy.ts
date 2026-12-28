import { api } from './client';

export interface StrategyRecommendation {
  id: string;
  strategy_run_id: string | null;
  title: string;
  description: string;
  priority: number;
  category: string;
  effort_estimate: string;
  impact_estimate: string;
  reasoning: string;
  evidence_items: StrategyEvidenceItem[];
  evidence_quality: Record<string, unknown>;
  status: string;
  status_updated_by_user_id: string | null;
  status_updated_at: string | null;
  created_at: string | null;
}

export interface StrategyEvidenceItem {
  source_type: string;
  label: string;
  url?: string;
  source_id?: string;
  metric?: string;
  value?: string | number | boolean | null;
  observed_at?: string;
}

export interface StrategyRun {
  id: string;
  task_id: string | null;
  status: string;
  initiated_by_user_id: string | null;
  llm_provider: string | null;
  llm_model: string | null;
  prompt_version: string;
  input_counts: Record<string, unknown>;
  source_timestamps: Record<string, unknown>;
  llm_attempts: Array<Record<string, unknown>>;
  sitemap_comparison_snapshot: Record<string, unknown>;
  recommendation_count: number;
  summary: string | null;
  error: string | null;
  queued_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  updated_at: string | null;
}

export interface StrategyRecommendationEvent {
  id: string;
  project_id: string;
  recommendation_id: string;
  actor_user_id: string | null;
  event_type: string;
  body: string;
  event_metadata: Record<string, unknown>;
  created_at: string | null;
}

export interface StrategyRunComparisonItem {
  key: string;
  match_score: number | null;
  priority_delta: number | null;
  changes: string[];
  base: StrategyRecommendation | null;
  compare: StrategyRecommendation | null;
}

export interface StrategyRunComparison {
  base_run: StrategyRun;
  compare_run: StrategyRun;
  summary: {
    base_total: number;
    compare_total: number;
    added: number;
    removed: number;
    changed: number;
    unchanged: number;
  };
  added: StrategyRunComparisonItem[];
  removed: StrategyRunComparisonItem[];
  changed: StrategyRunComparisonItem[];
  unchanged: StrategyRunComparisonItem[];
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

function boundedInteger(value: number, min: number, max: number) {
  if (!Number.isFinite(value)) return min;
  return Math.min(max, Math.max(min, Math.trunc(value)));
}

export const strategyApi = {
  generate: (projectId: string) =>
    api.post<{ task_id?: string; strategy_run_id?: string; recommendations: StrategyRecommendation[]; summary: string }>(
      `/api/v1/strategy/${pathSegment(projectId)}/generate`
    ),
  list: (projectId: string, params?: { strategyRunId?: string; recommendationId?: string; scope?: 'all' | 'latest' }) => {
    const search = new URLSearchParams();
    if (params?.strategyRunId) search.set('strategy_run_id', params.strategyRunId);
    if (params?.recommendationId) search.set('recommendation_id', params.recommendationId);
    if (params?.scope) search.set('scope', params.scope);
    const suffix = search.toString() ? `?${search.toString()}` : '';
    return api.get<StrategyRecommendation[]>(`/api/v1/strategy/${pathSegment(projectId)}/recommendations${suffix}`);
  },
  runs: (projectId: string, limit = 10) =>
    api.get<StrategyRun[]>(`/api/v1/strategy/${pathSegment(projectId)}/runs?limit=${boundedInteger(limit, 1, 100)}`),
  compareRuns: (projectId: string, baseRunId: string, compareRunId: string) =>
    api.get<StrategyRunComparison>(
      `/api/v1/strategy/${pathSegment(projectId)}/runs/compare?base_run_id=${encodeURIComponent(baseRunId)}&compare_run_id=${encodeURIComponent(compareRunId)}`
    ),
  events: (projectId: string, recId: string, skip = 0, limit = 50) =>
    api.get<{ events: StrategyRecommendationEvent[]; total: number }>(
      `/api/v1/strategy/${pathSegment(projectId)}/recommendations/${pathSegment(recId)}/events?skip=${boundedInteger(skip, 0, Number.MAX_SAFE_INTEGER)}&limit=${boundedInteger(limit, 1, 200)}`
    ),
  addComment: (projectId: string, recId: string, body: string) =>
    api.post<StrategyRecommendationEvent>(
      `/api/v1/strategy/${pathSegment(projectId)}/recommendations/${pathSegment(recId)}/comments`,
      { body }
    ),
  updateStatus: (projectId: string, recId: string, status: string, note?: string) => {
    const params = new URLSearchParams({ status });
    if (note?.trim()) params.set('note', note.trim());
    return api.patch(
      `/api/v1/strategy/${pathSegment(projectId)}/recommendations/${pathSegment(recId)}?${params.toString()}`
    );
  },
  fullReport: (projectId: string) =>
    api.get<{ report: any }>(`/api/v1/reports/${pathSegment(projectId)}/full`),
  exportCsv: (projectId: string) =>
    api.download(`/api/v1/reports/${pathSegment(projectId)}/csv`),
};
