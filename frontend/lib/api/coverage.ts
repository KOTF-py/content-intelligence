import { api } from './client';

export interface TopicCoverage {
  id: string;
  name: string;
  depth: number;
  parent_id: string | null;
  scored?: boolean;
  coverage_score: number;
  content_count: number;
}

export interface CoverageResult {
  topic_id: string;
  topic_name: string;
  depth: number;
  overall: number;
  depth_score: number;
  freshness: number;
  authority: number;
  completeness: number;
  aspects_covered: string[];
  aspects_missing: string[];
  gap_type: string;
}

function pathSegment(value: string) {
  return encodeURIComponent(value);
}

export const coverageApi = {
  analyze: (projectId: string) =>
    api.post<{ task_id?: string | null; topics_analyzed: number; results: CoverageResult[] }>(
      `/api/v1/coverage/${pathSegment(projectId)}/analyze`
    ),
  heatmap: (projectId: string) =>
    api.get<{ data: TopicCoverage[]; total_topics: number }>(
      `/api/v1/coverage/${pathSegment(projectId)}/heatmap`
    ),
  getOntology: (projectId: string) =>
    api.get<{ tree: any[]; total_nodes: number }>(`/api/v1/ontology/${pathSegment(projectId)}`),
  generateOntology: (projectId: string) =>
    api.post<{ task_id?: string | null; topics_created: number }>(`/api/v1/ontology/${pathSegment(projectId)}/generate`),
};
