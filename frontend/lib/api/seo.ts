import { api } from './client';

export interface SEOOpportunity {
  enriched?: boolean;
  gap_id: string;
  topic: string;
  gap_type: string;
  severity: number;
  seo_opportunity: number;
  priority_score: number;
  status: string;
  keyword: string;
  monthly_volume: number;
  difficulty: number | null;
  cpc: number;
  serp_features: string[];
  related_keywords: string[];
  search_intent: string | null;
  intent_confidence: number;
  intent_signals: Record<string, unknown>;
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

export const seoApi = {
  enrich: (projectId: string) =>
    api.post<{ task_id?: string | null; enriched: number; skipped: number }>(`/api/v1/seo/${pathSegment(projectId)}/enrich`),
  opportunities: (projectId: string) =>
    api.get<{ opportunities: SEOOpportunity[] }>(`/api/v1/seo/${pathSegment(projectId)}/opportunities`),
  keywordLookup: (keyword: string) =>
    api.post<{ results: any[] }>('/api/v1/seo/keyword-lookup', { keyword }),
  serpAnalysis: (keyword: string) =>
    api.post<{ keyword: string; results: any[]; features: string[] }>('/api/v1/seo/serp-analysis', { keyword }),
};
