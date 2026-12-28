import { api } from './client';

export interface Competitor {
  id: string;
  url: string;
  name: string;
  sitemap_url: string | null;
  page_count: number;
  last_analyzed: string | null;
}

export interface CoverageMatrixEntry {
  topic: string;
  topic_id: string;
  our_coverage: number;
  competitor_coverage: number;
  delta: number;
}

export interface CompetitorComparison {
  competitor_id: string;
  competitor_name: string;
  competitor_url: string;
  sitemap_url?: string | null;
  pages_indexed: number;
  sitemap_summary?: {
    pages_with_sitemap_lastmod: number;
    latest_sitemap_lastmod: string | null;
    recent_pages: Array<{
      url: string;
      title: string | null;
      created_by_user_id?: string | null;
      updated_by_user_id?: string | null;
      sitemap_lastmod: string | null;
      sitemap_changefreq: string | null;
      sitemap_priority: number | null;
    }>;
  };
  coverage_matrix: CoverageMatrixEntry[];
  competitive_gaps: Array<{ topic: string; competitor_coverage: number; our_coverage: number; urgency: string }>;
  competitive_advantages: Array<{ topic: string; our_coverage: number; competitor_coverage: number }>;
  topics_analyzed: number;
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

export const competitorsApi = {
  list: (projectId: string) =>
    api.get<Competitor[]>(`/api/v1/competitors/${pathSegment(projectId)}`),
  add: (projectId: string, data: { url: string; name?: string; sitemap_url?: string }) =>
    api.post<Competitor>(`/api/v1/competitors/${pathSegment(projectId)}`, data),
  update: (projectId: string, competitorId: string, data: { name?: string | null; sitemap_url?: string | null }) =>
    api.patch<Competitor>(
      `/api/v1/competitors/${pathSegment(projectId)}/${pathSegment(competitorId)}`,
      data
    ),
  analyze: (projectId: string, competitorId: string) =>
    api.post(`/api/v1/competitors/${pathSegment(projectId)}/${pathSegment(competitorId)}/analyze`),
  comparison: (projectId: string) =>
    api.get<{ competitors: CompetitorComparison[] }>(`/api/v1/competitors/${pathSegment(projectId)}/comparison`),
  delete: (projectId: string, competitorId: string) =>
    api.delete(`/api/v1/competitors/${pathSegment(projectId)}/${pathSegment(competitorId)}`),
};
