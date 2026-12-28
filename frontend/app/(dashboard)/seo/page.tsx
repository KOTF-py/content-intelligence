'use client';
import { usePipelineStep } from '@/lib/hooks/usePipelineStep';

import { useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { projectsApi } from '@/lib/api/projects';
import { seoApi } from '@/lib/api/seo';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { Loader2, RefreshCw } from 'lucide-react';
import Link from 'next/link';

function intentLabel(intent?: string | null) {
  if (!intent) return 'Unclassified';
  return intent.replace(/_/g, ' ');
}

export default function SEOPage() {
  const {
    data: projects = [],
    isLoading: isLoadingProjects,
    isFetching: isFetchingProjects,
    isError: isProjectsError,
    error: projectsError,
    refetch: refetchProjects,
  } = useQuery({ queryKey: ['projects'], queryFn: projectsApi.list });
  const params = useSearchParams();
  const projectId = params.get('project_id') || projects[0]?.id || '';
  const setSelectedProject = (id: string) => window.history.replaceState(null, '', '?project_id=' + encodeURIComponent(id));
  const [sortBy, setSortBy] = useState<'priority' | 'volume' | 'difficulty'>('priority');

  const {
    data,
    isLoading,
    isFetching: isFetchingOpportunities,
    isError: isOpportunitiesError,
    error: opportunitiesError,
    refetch: refetchOpportunities,
  } = useQuery({
    queryKey: ['seo-opportunities', projectId],
    queryFn: () => seoApi.opportunities(projectId),
    enabled: !!projectId,
  });

  const enrichMut = usePipelineStep({
    mutationFn: () => seoApi.enrich(projectId),
    invalidateKeys: [['seo-opportunities', projectId], ['gaps', projectId]],
  });

  const opportunities = [...(data?.opportunities || [])].sort((a, b) => {
    if (sortBy === 'volume') return (b.enriched === false ? -1 : b.monthly_volume) - (a.enriched === false ? -1 : a.monthly_volume);
    if (sortBy === 'difficulty') return (a.difficulty ?? 101) - (b.difficulty ?? 101);
    return b.priority_score - a.priority_score;
  });

  const projectQuery = '?project_id=' + encodeURIComponent(projectId);
  const measured = opportunities.filter(opp => opp.enriched !== false);

  return (
    <div>
      <div className="ci-title">
        <h1>Opportunities</h1>
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          {!isProjectsError && projects.length > 1 && (
            <select aria-label="Project" value={projectId} onChange={(e) => setSelectedProject(e.target.value)}
              className="ci-control max-w-full">
              {projects.map((p) => (<option key={p.id} value={p.id}>{p.name}</option>))}
            </select>
          )}
          {!isProjectsError && projectId && opportunities.length > 0 && (
            <button onClick={() => enrichMut.run()} disabled={enrichMut.isRunning}
              className="ci-primary">
              {enrichMut.isRunning ? <Loader2 className="w-4 h-4 animate-spin" /> : <RefreshCw className="w-4 h-4" />}
              Update keyword data
            </button>
          )}
        </div>
      </div>

      {enrichMut.isRunning && <p role="status">Checking SEO opportunities...</p>}
      {isProjectsError ? (
        <QueryErrorAlert
          title="Unable to load projects"
          error={projectsError}
          onRetry={() => { void refetchProjects(); }}
          retryLabel="Retry projects"
          isRetrying={isFetchingProjects}
        />
      ) : isLoadingProjects ? (
        <div className="text-center py-12"><Loader2 className="w-8 h-8 animate-spin text-gray-500 mx-auto" /></div>
      ) : !projectId ? (
        <section className="ci-panel p-6">
          <h2>No projects to analyze</h2>
          <p className="mt-2 mb-5 text-gray-500">Create a project to rank content gaps by search demand.</p>
          <Link href="/projects" className="ci-primary">Create project</Link>
        </section>
      ) : isLoading ? (
        <div className="text-center py-12"><Loader2 className="w-8 h-8 animate-spin text-gray-500 mx-auto" /></div>
      ) : isOpportunitiesError ? (
        <QueryErrorAlert
          title="Unable to load SEO opportunities"
          error={opportunitiesError}
          onRetry={() => { void refetchOpportunities(); }}
          retryLabel="Retry SEO"
          isRetrying={isFetchingOpportunities}
        />
      ) : opportunities.length === 0 ? (
        <section className="ci-panel p-5 sm:p-7">
          <h2>No gaps to rank yet</h2>
          <p className="mt-2 mb-5 max-w-prose text-gray-500">
            Check coverage to identify missing topics. When gaps appear, compare keyword volume, difficulty and the cost per click here.
          </p>
          <div className="flex flex-wrap gap-3 items-center">
            <Link href={'/coverage' + projectQuery} className="ci-primary">Check coverage</Link>
            <Link href={'/search' + projectQuery} className="ci-secondary">Review search queries</Link>
            <Link href={'/gaps' + projectQuery} className="text-[var(--ci-accent)] underline">Review gaps</Link>
          </div>
        </section>
      ) : (
        <section className="ci-panel">
          <div className="flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
            <div>
              <h2>{opportunities.length} {opportunities.length === 1 ? 'gap' : 'gaps'}</h2>
              <p className="mt-1 text-sm text-gray-500">
                {measured.length} with keyword data{opportunities.length === 50 && ' · Top 50 by priority'}
              </p>
            </div>
            <select aria-label="Sort opportunities" value={sortBy} className="ci-control max-w-full"
              onChange={(e) => setSortBy(e.target.value as typeof sortBy)}>
              <option value="priority">Highest priority</option>
              <option value="volume">Most searches</option>
              <option value="difficulty">Lowest difficulty</option>
            </select>
          </div>
          <div className="record-list opportunity-list">
            <table className="w-full text-right tabular-nums">
              <thead className="bg-[var(--ci-subtle)] text-xs text-gray-500">
                <tr>
                  <th scope="col" className="text-left p-4 font-medium">Topic</th>
                  <th scope="col" className="p-4 font-medium">Searches / month</th>
                  <th scope="col" className="p-4 font-medium">Difficulty</th>
                  <th scope="col" className="p-4 font-medium">Cost per click</th>
                  <th scope="col" className="p-4 font-medium">Severity</th>
                  <th scope="col" className="p-4 font-medium">Priority</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--ci-line)]">
                {opportunities.map((opp) => (
                  <tr key={opp.gap_id} className="hover:bg-[var(--ci-subtle)] [padding:1rem]">
                    <td className="text-left p-4 [overflow-wrap:anywhere]" data-label="Topic">
                      <Link className="font-medium text-[var(--ci-accent)] hover:underline"
                        href={'/gaps' + projectQuery + '&gap_id=' + encodeURIComponent(opp.gap_id)}>
                        {opp.topic}
                      </Link>
                      <p className="mt-1 text-xs text-gray-500">
                        {opp.gap_type === 'missing' ? 'Missing content' : opp.gap_type.replace(/_/g, ' ')} · {intentLabel(opp.search_intent)}
                        {opp.intent_confidence > 0 && ` (${Math.round(opp.intent_confidence * 100)}% confidence)`}
                      </p>
                    </td>
                    <td data-label="Searches / month" className="p-4">{opp.enriched === false ? 'Pending' : opp.monthly_volume.toLocaleString()}</td>
                    <td data-label="Difficulty" className="p-4">{opp.enriched === false ? 'Pending' : opp.difficulty?.toFixed(0) ?? 'Unavailable'}</td>
                    <td data-label="Cost per click" className="p-4">{opp.enriched === false ? 'Pending' : '$' + opp.cpc.toFixed(2)}</td>
                    <td data-label="Severity" className="p-4">{(opp.severity * 100).toFixed(0)}%</td>
                    <td data-label="Priority" className="p-4 font-semibold">{(opp.priority_score * 100).toFixed(0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}
    </div>
  );
}
