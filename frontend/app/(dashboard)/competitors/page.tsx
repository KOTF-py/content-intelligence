'use client';

import '@/components/projects/workspace.css';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { projectsApi } from '@/lib/api/projects';
import { competitorsApi, type Competitor } from '@/lib/api/competitors';
import { usePipelineStep } from '@/lib/hooks/usePipelineStep';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { Users, Plus, Loader2, Trash2, Pencil, Save, X } from 'lucide-react';
import { toast } from 'sonner';

const PAGE_SIZES = [10, 20, 50] as const;

export default function CompetitorsPage() {
  const queryClient = useQueryClient();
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
  const [addUrl, setAddUrl] = useState('');
  const [addName, setAddName] = useState('');
  const [addSitemapUrl, setAddSitemapUrl] = useState('');
  const [showAdd, setShowAdd] = useState(false);
  const [analyzingId, setAnalyzingId] = useState<string | null>(null);
  const closeAdd = () => {
    setShowAdd(false);
    setAddUrl('');
    setAddName('');
    setAddSitemapUrl('');
    document.getElementById('open-competitor')?.focus();
  };
  const [editingCompetitorId, setEditingCompetitorId] = useState<string | null>(null);
  const [editName, setEditName] = useState('');
  const [editSitemapUrl, setEditSitemapUrl] = useState('');
  const [pages, setPages] = useState<Record<string, { size: number; page: number }>>({});

  const {
    data: competitors = [],
    isLoading: isLoadingCompetitors,
    isFetching: isFetchingCompetitors,
    isError: isCompetitorsError,
    error: competitorsError,
    refetch: refetchCompetitors,
  } = useQuery({
    queryKey: ['competitors', projectId],
    queryFn: () => competitorsApi.list(projectId),
    enabled: !!projectId,
  });

  const {
    data: comparisonData,
    isFetching: isFetchingComparison,
    isError: isComparisonError,
    error: comparisonError,
    refetch: refetchComparison,
  } = useQuery({
    queryKey: ['competitor-comparison', projectId],
    queryFn: () => competitorsApi.comparison(projectId),
    enabled: !!projectId && competitors.length > 0 && !isCompetitorsError,
  });

  const addMut = useMutation({
    mutationFn: () => {
      const trimmedUrl = addUrl.trim();
      const trimmedName = addName.trim();
      const trimmedSitemapUrl = addSitemapUrl.trim();
      return competitorsApi.add(projectId, {
        url: trimmedUrl,
        name: trimmedName || undefined,
        sitemap_url: trimmedSitemapUrl || undefined,
      });
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['competitors', projectId] });
      closeAdd();
      toast.success('Competitor added');
    },
    onError: (error: Error) => toast.error(`Failed to add competitor: ${error.message}`),
  });

  const resetEdit = () => {
    setEditingCompetitorId(null);
    setEditName('');
    setEditSitemapUrl('');
  };

  const startEdit = (competitor: Competitor) => {
    setEditingCompetitorId(competitor.id);
    setEditName(competitor.name);
    setEditSitemapUrl(competitor.sitemap_url || '');
  };

  const updateMut = useMutation({
    mutationFn: ({ competitorId, name, sitemapUrl }: { competitorId: string; name: string; sitemapUrl: string }) =>
      competitorsApi.update(projectId, competitorId, {
        name: name.trim() || null,
        sitemap_url: sitemapUrl.trim() || null,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['competitors', projectId] });
      queryClient.invalidateQueries({ queryKey: ['competitor-comparison', projectId] });
      resetEdit();
      toast.success('Competitor updated');
    },
    onError: (error: Error) => toast.error(`Failed to update competitor: ${error.message}`),
  });

  // Async pipeline parity: analyze dispatches a Celery task; the polling
  // hook reports its terminal state and invalidates dependent queries.
  const analyze = usePipelineStep<string>({
    mutationFn: (competitorId: string) =>
      competitorsApi.analyze(projectId, competitorId) as Promise<{ task_id?: string } & Record<string, unknown>>,
    invalidateKeys: [
      ['competitors', projectId],
      ['competitor-comparison', projectId],
    ],
  });

  const deleteMut = useMutation({
    mutationFn: (competitorId: string) => competitorsApi.delete(projectId, competitorId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['competitors', projectId] });
      queryClient.invalidateQueries({ queryKey: ['competitor-comparison', projectId] });
      toast.success('Competitor removed');
    },
    onError: (error: Error) => toast.error(`Failed to delete competitor: ${error.message}`),
  });

  const comparisons = comparisonData?.competitors || [];

  return (
    <div>
      <div className="ci-title">
        <h1>Competitors</h1>
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          {!isProjectsError && projects.length > 1 && (
            <select aria-label="Project" value={projectId}
              disabled={addMut.isPending || updateMut.isPending || analyze.isRunning || deleteMut.isPending}
              onChange={(e) => {
                if (showAdd) closeAdd();
                setSelectedProject(e.target.value);
                resetEdit();
              }} className="ci-control min-w-0">
              {projects.map((p) => (<option key={p.id} value={p.id}>{p.name}</option>))}
            </select>
          )}
          <button id="open-competitor" aria-expanded={showAdd} onClick={() => setShowAdd(true)}
            disabled={!projectId || isProjectsError} className="ci-primary">
            <Plus size={16} /> Add competitor
          </button>
        </div>
      </div>

      {showAdd && (
        <div className="ci-panel p-4 mb-5">
          <form onSubmit={event => { event.preventDefault(); if (!addMut.isPending) addMut.mutate(); }}
            onKeyDown={event => { if (event.key === 'Escape' && !addMut.isPending) closeAdd(); }}
            className="competitor-form">
            <label className="grid min-w-0 gap-1 text-xs font-medium">Competitor URL
<input type="url" pattern="https?://.+" title="Enter a full URL starting with http:// or https://" autoFocus required value={addUrl} onChange={(e) => setAddUrl(e.target.value)} placeholder="https://competitor.com"
              className="ci-control min-w-0 w-full" /></label>
            <label className="grid min-w-0 gap-1 text-xs font-medium">Name (optional)
<input value={addName} onChange={(e) => setAddName(e.target.value)} placeholder="Name (optional)"
              className="ci-control min-w-0 w-full" /></label>
            <label className="grid min-w-0 gap-1 text-xs font-medium">Sitemap URL (optional)
<input type="url" pattern="https?://.+" title="Enter a full URL starting with http:// or https://" value={addSitemapUrl} onChange={(e) => setAddSitemapUrl(e.target.value)} placeholder="https://competitor.com/sitemap.xml"
              className="ci-control min-w-0 w-full" /></label>
            <div className="flex gap-2">
              <button type="submit" disabled={!addUrl.trim() || addMut.isPending} className="ci-primary">
                {addMut.isPending ? 'Adding...' : 'Add'}
              </button>
              <button type="button" onClick={closeAdd} disabled={addMut.isPending} className="ci-secondary">Cancel</button>
            </div>
          </form>
        </div>
      )}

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
        <div className="ci-panel px-4 py-10 text-center">
          <Users className="w-7 h-7 text-gray-500 mx-auto mb-3" />
          <Link href="/projects" className="project-link mx-auto">Create a project to compare websites</Link>
        </div>
      ) : (
        <>
          {isLoadingCompetitors ? (
            <div className="text-center py-12"><Loader2 className="w-8 h-8 animate-spin text-gray-500 mx-auto" /></div>
          ) : isCompetitorsError ? (
            <QueryErrorAlert
              title="Unable to load competitors"
              error={competitorsError}
              onRetry={() => { void refetchCompetitors(); }}
              retryLabel="Retry competitors"
              isRetrying={isFetchingCompetitors}
              className="mb-8"
            />
          ) : competitors.length === 0 ? (
            !showAdd && <div className="ci-panel px-4 py-10 text-center">
              <Users className="w-7 h-7 text-gray-500 mx-auto mb-3" />
              <p className="text-csip-text font-medium">No competitors tracked yet</p>
              <p className="mt-1 text-sm text-gray-500">Add a website and run an analysis to see which topics it covers better.</p>
            </div>
          ) : (
            <div className="ci-panel mb-5">
            {competitors.map((comp) => (
              <div key={comp.id} className="project-row competitor-row">
                <div className="flex min-w-0 items-center justify-between">
                  <div className="min-w-0 flex-1">
                    {editingCompetitorId === comp.id ? (
                      <div className="space-y-2">
                        <input
                          autoFocus
                          aria-label={`Name for ${comp.url}`}
                          value={editName}
                          onChange={(e) => setEditName(e.target.value)}
                          className="ci-control min-w-0 w-full"
                        />
                        <input
                          aria-label={`Sitemap URL for ${comp.url}`}
                          value={editSitemapUrl}
                          onChange={(e) => setEditSitemapUrl(e.target.value)}
                          placeholder="https://competitor.com/sitemap.xml"
                          className="ci-control min-w-0 w-full"
                        />
                      </div>
                    ) : (
                      <>
                        <h3 className="font-semibold text-sm text-csip-text">{comp.name}</h3>
                        <p className="text-xs text-gray-500 truncate">{comp.url}</p>
                        {comp.sitemap_url && (
                          <p className="text-xs text-gray-400 truncate">Sitemap {comp.sitemap_url}</p>
                        )}
                      </>
                    )}
                  </div>
                  <div className="competitor-tools ml-2 flex items-center gap-1">
                    {editingCompetitorId === comp.id ? (
                      <>
                        <button
                          onClick={() => updateMut.mutate({ competitorId: comp.id, name: editName, sitemapUrl: editSitemapUrl })}
                          disabled={updateMut.isPending}
                          title="Save"
                          aria-label={`Save competitor ${comp.name}`}
                          className="p-1.5 text-sage-600 hover:bg-sage-50 rounded-lg transition-colors disabled:opacity-50"
                        >
                          {updateMut.isPending ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Save className="w-3.5 h-3.5" />}
                        </button>
                        <button
                          onClick={resetEdit}
                          title="Cancel"
                          aria-label={`Cancel editing ${comp.name}`}
                          className="p-1.5 text-gray-400 hover:bg-gray-50 rounded-lg transition-colors"
                        >
                          <X className="w-3.5 h-3.5" />
                        </button>
                      </>
                    ) : (
                      <button
                        onClick={() => startEdit(comp)}
                        title="Edit"
                        aria-label={`Edit competitor ${comp.name}`}
                        className="p-1.5 text-gray-400 hover:text-sage-600 hover:bg-sage-50 rounded-lg transition-colors"
                      >
                        <Pencil className="w-3.5 h-3.5" />
                      </button>
                    )}
                    <button title="Remove competitor" disabled={deleteMut.isPending || updateMut.isPending || analyze.isRunning} aria-label={`Remove competitor ${comp.name}`}
                      onClick={() => { if (window.confirm(`Remove competitor "${comp.name}"?`)) deleteMut.mutate(comp.id); }}
                      className="p-1.5 text-gray-400 hover:text-red-500 rounded-lg transition-colors">
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
                <div className="text-[13px] text-gray-500">
                  <p>{comp.page_count} {comp.page_count === 1 ? 'page' : 'pages'} indexed</p>
                  <p>{comp.last_analyzed ? `Analyzed ${new Date(comp.last_analyzed).toLocaleDateString()}` : 'Not analyzed'}</p>
                </div>
                <button onClick={() => { setAnalyzingId(comp.id); analyze.run(comp.id); }}
                  disabled={analyze.isRunning || deleteMut.isPending || editingCompetitorId === comp.id}
                  className="ci-secondary">
                  {analyze.isRunning && analyzingId === comp.id ? (
                    <><Loader2 className="w-4 h-4 animate-spin" /> Analyzing</>
                  ) : 'Analyze'}
                </button>
              </div>
            ))}
            </div>
          )}

          {isComparisonError ? (
            <QueryErrorAlert
              title="Unable to load competitor comparison"
              error={comparisonError}
              onRetry={() => { void refetchComparison(); }}
              retryLabel="Retry comparison"
              isRetrying={isFetchingComparison}
            />
          ) : comparisons.length > 0 && (
            <div className="space-y-6">
              {comparisons.map((comp) => {
                const matrix = comp.coverage_matrix || [];
                const totalTopics = matrix.length;
                const key = comp.competitor_id;
                const selectedSize = pages[key]?.size ?? 20;
                const pageSize = selectedSize || Math.max(1, totalTopics);
                const totalPages = Math.ceil(totalTopics / pageSize);
                const currentPage = Math.min(pages[key]?.page ?? 0, Math.max(0, totalPages - 1));
                const changePage = (page: number, size = selectedSize) =>
                  setPages(prev => ({ ...prev, [key]: { size, page } }));
                const paginatedRows = matrix.slice(currentPage * pageSize, (currentPage + 1) * pageSize);

                return (
                  <div key={comp.competitor_id} className="ci-panel competitor-comparison">
                    <div className="p-4 border-b border-sage-100">
                      <h3 className="font-semibold text-csip-text">{comp.competitor_name}</h3>
                      <div className="flex flex-wrap gap-x-4 gap-y-1 mt-1 text-[13px] text-gray-500">
                        <span>{comp.topics_analyzed} topics compared</span>
                        <span className="text-red-600">{comp.competitive_gaps?.length || 0} topics behind</span>
                        <span className="text-green-600">{comp.competitive_advantages?.length || 0} topics ahead</span>
                        {comp.sitemap_summary?.latest_sitemap_lastmod && (
                          <span>
                            Sitemap updated {new Date(comp.sitemap_summary.latest_sitemap_lastmod).toLocaleDateString()}
                          </span>
                        )}
                      </div>
                    </div>
                    {totalTopics === 0 ? <p className="p-4 text-sm text-gray-500">No topic matches available yet.</p> : (
                    <table className="w-full">
                      <caption className="p-3 text-left text-xs text-gray-500">
                        Scores show the closest page match for each topic. A positive difference favors your site.
                      </caption>
                      <thead className="bg-sage-50 text-xs text-gray-500">
                        <tr>
                          <th className="text-left p-3">Topic</th>
                          <th className="text-right p-3">Your site</th>
                          <th className="text-right p-3">Competitor</th>
                          <th className="text-right p-3">Difference</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-gray-100">
                        {paginatedRows.map((entry) => (
                          <tr key={entry.topic_id} className="hover:bg-gray-50">
                            <td className="p-3 text-sm text-csip-text">{entry.topic}</td>
                            <td className="p-3 text-right text-sm">{(entry.our_coverage * 100).toFixed(0)}%</td>
                            <td className="p-3 text-right text-sm">{(entry.competitor_coverage * 100).toFixed(0)}%</td>
                            <td className="p-3 text-right">
                              <div className="flex items-center justify-end gap-1">
                                <span className={`text-xs font-medium ${entry.delta > 0 ? 'text-green-600' : entry.delta < 0 ? 'text-red-600' : 'text-gray-400'}`}>
                                  {entry.delta > 0 ? '+' : ''}{(entry.delta * 100).toFixed(0)} pp
                                </span>
                              </div>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                    )}

                    {totalTopics > 10 && (
                      <div className="flex flex-wrap gap-3 items-center justify-between px-4 py-3 border-t border-sage-100">
                        <div className="flex flex-wrap items-center gap-2 text-xs text-gray-500">
                          <span>Show</span>
                          {PAGE_SIZES.map((size) => (
                            <button
                              key={size}
                              onClick={() => { changePage(0, size); }}
                              className={`px-2 py-0.5 rounded ${selectedSize === size ? 'bg-sage-500 text-white' : 'bg-white border border-sage-200 hover:bg-sage-100'}`}
                            >
                              {size}
                            </button>
                          ))}
                          <button
                            onClick={() => { changePage(0, 0); }}
                            className={`px-2 py-0.5 rounded ${selectedSize === 0 ? 'bg-sage-500 text-white' : 'bg-white border border-sage-200 hover:bg-sage-100'}`}
                          >
                            All
                          </button>
                          <span className="ml-2 text-gray-400">
                            {currentPage * pageSize + 1}-{Math.min((currentPage + 1) * pageSize, totalTopics)} of {totalTopics}
                          </span>
                        </div>
                        {totalPages > 1 && (
                          <div className="flex items-center gap-1">
                            <button
                              onClick={() => changePage(currentPage - 1)}
                              disabled={currentPage === 0}
                              className="px-2 py-1 text-xs rounded border border-sage-200 bg-white hover:bg-sage-100 disabled:opacity-40"
                            >
                              Prev
                            </button>
                            <span className="text-xs text-gray-500 px-2">
                              {currentPage + 1} / {totalPages}
                            </span>
                            <button
                              onClick={() => changePage(currentPage + 1)}
                              disabled={currentPage >= totalPages - 1}
                              className="px-2 py-1 text-xs rounded border border-sage-200 bg-white hover:bg-sage-100 disabled:opacity-40"
                            >
                              Next
                            </button>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );
}
