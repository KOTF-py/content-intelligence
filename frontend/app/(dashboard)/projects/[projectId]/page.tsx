'use client';
import { useContext, useState } from 'react';
import { GenerationEnabled, generationHint } from '@/lib/generation';

import { useParams } from 'next/navigation';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { projectsApi, type CrawlRun, type Domain } from '@/lib/api/projects';
import { coverageApi } from '@/lib/api/coverage';
import { gapsApi } from '@/lib/api/gaps';
import { seoApi } from '@/lib/api/seo';
import { competitorsApi } from '@/lib/api/competitors';
import { strategyApi } from '@/lib/api/strategy';
import '@/components/projects/workspace.css';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { usePipelineStep } from '@/lib/hooks/usePipelineStep';
import { DocumentInventory } from '@/components/documents/DocumentInventory';
import { ProjectMembersPanel } from '@/components/projects/ProjectMembersPanel';
import { toast } from 'sonner';
import {
  ArrowLeft,
  Loader2, CheckCircle, ArrowRight,
  RotateCcw, AlertTriangle,
} from 'lucide-react';
import Link from 'next/link';

interface StepCardProps {
  step: number;
  title: string;
  description: string;
  status: 'complete' | 'ready' | 'locked';
  actionLabel?: string;
  onAction?: () => void;
  isLoading?: boolean;
  disabled?: boolean;
  href?: string;
  detail?: string;
}

function StepCard({ step, title, description, status, actionLabel, onAction, isLoading, disabled, href, detail }: StepCardProps) {
  const complete = status === 'complete';
  const action = status !== 'locked' && actionLabel && (!complete || href || step === 2);
  return (
    <div className="project-step" data-status={status} aria-busy={isLoading || undefined}>
      <span className="project-step-index">
        {complete ? <CheckCircle size={19} aria-label="Complete" /> : step}
      </span>
      <div className="min-w-0">
        <h3>{title}</h3>
        <p>{detail || description}</p>
      </div>
      {action && (href ? (
        <Link href={href} className="ci-secondary">
          {complete ? 'View results' : actionLabel} <ArrowRight size={14} />
        </Link>
      ) : onAction ? (
        <button id={step === 1 ? 'add-domain' : undefined} onClick={onAction} disabled={isLoading || disabled} className={complete ? 'ci-secondary' : 'ci-primary'}>
          {isLoading && <Loader2 className="w-4 h-4 animate-spin" />}
          {actionLabel}
        </button>
      ) : null)}
    </div>
  );
}

function mutationErrorMessage(error: unknown) {
  return error instanceof Error && error.message ? error.message : 'Unexpected error';
}

function DomainPolicyEditor({
  domain,
  isSaving,
  onSave,
}: {
  domain: Domain;
  isSaving: boolean;
  onSave: (data: {
    sitemap_url?: string | null;
    crawl_delay_seconds?: number | null;
    crawl_robots_policy?: Domain['crawl_robots_policy'];
    crawl_max_concurrency?: number;
  }) => void;
}) {
  const [sitemapUrl, setSitemapUrl] = useState(domain.sitemap_url || '');
  const [delay, setDelay] = useState(String(domain.crawl_delay_seconds ?? ''));
  const [robotsPolicy, setRobotsPolicy] = useState<Domain['crawl_robots_policy']>(domain.crawl_robots_policy || 'respect');
  const [concurrency, setConcurrency] = useState(String(domain.crawl_max_concurrency || 1));

  return (
    <div className="project-domain">
      <form className="project-settings" onSubmit={event => {
        event.preventDefault();
        onSave({
            sitemap_url: sitemapUrl.trim() || null,
            crawl_delay_seconds: delay.trim() ? Number(delay) : null,
            crawl_robots_policy: robotsPolicy,
            crawl_max_concurrency: Math.max(1, Math.min(10, Number(concurrency) || 1)),
          });
      }}>
        <div className="min-w-0 flex-1">
          <p className="text-sm font-medium">{domain.url}</p>
          <p className="mt-0.5 text-xs text-gray-500">{domain.page_count || 0} {domain.page_count === 1 ? 'page' : 'pages'} · {domain.crawl_status}</p>
        </div>
        <label className="grid min-w-0 gap-1 text-xs font-medium">Sitemap URL (optional)
          <input type="url" pattern="https?://.+" title="Enter a full URL starting with http:// or https://"
          value={sitemapUrl}
          onChange={(event) => setSitemapUrl(event.target.value)}
          placeholder="Sitemap URL"
          className="ci-control min-w-0 w-full"
        /></label>
        <label className="grid min-w-0 gap-1 text-xs font-medium">Delay in seconds (0 to 60)
<input
          value={delay}
          onChange={(event) => setDelay(event.target.value)}
          placeholder="Delay"
          type="number"
          min={0}
          max={60}
          step={0.5}
          className="ci-control min-w-0 w-full"
        /></label>
        <label className="grid min-w-0 gap-1 text-xs font-medium">Robots policy
<select
          value={robotsPolicy}
          onChange={(event) => setRobotsPolicy(event.target.value as Domain['crawl_robots_policy'])}
          className="ci-control min-w-0 w-full"
        >
          <option value="respect">Respect robots</option>
          <option value="ignore">Ignore robots</option>
          <option value="block_all">Block all</option>
        </select></label>
        <label className="grid min-w-0 gap-1 text-xs font-medium">Parallel fetches (1 to 10)
<input
          value={concurrency}
          onChange={(event) => setConcurrency(event.target.value)}
          placeholder="Fetches"
          type="number" required
          min={1}
          max={10}
          className="ci-control min-w-0 w-full"
        /></label>
        <button
          type="submit"
          disabled={isSaving}
          className="ci-secondary"
        >
          {isSaving ? <Loader2 className="w-3 h-3 animate-spin" /> : null}
          Save
        </button>
      </form>
    </div>
  );
}

export default function ProjectWorkspacePage() {
  const params = useParams();
  const projectId = params.projectId as string;
  const queryClient = useQueryClient();
  const [domainUrl, setDomainUrl] = useState('');
  const [domainSitemapUrl, setDomainSitemapUrl] = useState('');
  const [domainDelay, setDomainDelay] = useState('');
  const [domainRobotsPolicy, setDomainRobotsPolicy] = useState<Domain['crawl_robots_policy']>('respect');
  const [domainConcurrency, setDomainConcurrency] = useState('1');
  const [showAddDomain, setShowAddDomain] = useState(false);
  const closeDomainForm = () => {
    setShowAddDomain(false);
    document.getElementById('add-domain')?.focus();
  };

  const {
    data: project,
    isLoading: loadingProject,
    isFetching: isFetchingProject,
    isError: isProjectError,
    error: projectError,
    refetch: refetchProject,
  } = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => projectsApi.get(projectId),
    enabled: !!projectId,
  });

  const {
    data: domains = [],
    isFetching: isFetchingDomains,
    isError: isDomainsError,
    error: domainsError,
    refetch: refetchDomains,
  } = useQuery({
    queryKey: ['domains', projectId],
    queryFn: () => projectsApi.listDomains(projectId),
    enabled: !!projectId,
  });

  const {
    data: ontologyData,
    isFetching: isFetchingOntology,
    isError: isOntologyError,
    error: ontologyError,
    refetch: refetchOntology,
  } = useQuery({
    queryKey: ['ontology', projectId],
    queryFn: () => coverageApi.getOntology(projectId),
    enabled: !!projectId,
  });

  const {
    data: heatmap,
    isFetching: isFetchingHeatmap,
    isError: isHeatmapError,
    error: heatmapError,
    refetch: refetchHeatmap,
  } = useQuery({
    queryKey: ['coverage-heatmap', projectId],
    queryFn: () => coverageApi.heatmap(projectId),
    enabled: !!projectId,
  });

  const {
    isFetching: isFetchingGaps,
    isError: isGapsError,
    error: gapsError,
    refetch: refetchGaps,
  } = useQuery({
    queryKey: ['gaps', projectId, 'all'],
    queryFn: () => gapsApi.list(projectId),
    enabled: !!projectId,
  });

  const {
    data: seoData,
    isFetching: isFetchingSeo,
    isError: isSeoError,
    error: seoError,
    refetch: refetchSeo,
  } = useQuery({
    queryKey: ['seo-opportunities', projectId],
    queryFn: () => seoApi.opportunities(projectId),
    enabled: !!projectId,
  });

  const {
    data: competitors = [],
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
    data: recommendations = [],
    isFetching: isFetchingRecommendations,
    isError: isRecommendationsError,
    error: recommendationsError,
    refetch: refetchRecommendations,
  } = useQuery({
    queryKey: ['recommendations', projectId],
    queryFn: () => strategyApi.list(projectId),
    enabled: !!projectId,
  });

  const {
    data: crawlRuns = [],
    isFetching: isFetchingCrawlRuns,
    isError: isCrawlRunsError,
    error: crawlRunsError,
    refetch: refetchCrawlRuns,
  } = useQuery({
    queryKey: ['crawl-runs', projectId],
    queryFn: () => projectsApi.listCrawlRuns(projectId, 5),
    enabled: !!projectId,
    refetchInterval: 5000,
  });

  const [crawlDomainId, setCrawlDomainId] = useState('');
  const crawlDomain = domains.find(d => d.id === crawlDomainId) ?? domains[0];
  const hasDomain = domains.length > 0;
  const hasCrawled = domains.some((d) => d.crawl_status === 'completed');
  const hasOntology = (ontologyData?.total_nodes ?? 0) > 0;
  const scored = heatmap?.data.filter(t => t.scored ?? t.coverage_score > 0).length ?? 0;
  const hasCoverage = scored > 0;
  const enriched = seoData?.opportunities.filter(o => o.enriched ?? o.monthly_volume > 0).length ?? 0;
  const hasSeo = enriched > 0;
  const hasCompetitors = competitors.length > 0;
  const hasStrategy = recommendations.length > 0;
  const latestCrawlRun = crawlRuns.find(run => run.domain_id === crawlDomain?.id);
  const activeCrawlRun = latestCrawlRun && ['queued', 'running'].includes(latestCrawlRun.status);
  const retryableCrawlRun = latestCrawlRun && ['failed', 'stale'].includes(latestCrawlRun.status)
    ? latestCrawlRun
    : undefined;
  const crawlDetail = crawlRunDetail(
    latestCrawlRun,
    crawlDomain?.crawl_status === 'completed' ? `${crawlDomain.page_count ?? 0} ${crawlDomain.page_count === 1 ? 'page' : 'pages'} indexed` : undefined
  );

  const workflowQueryFailures = [
    {
      key: 'domains',
      failed: isDomainsError,
      title: 'Unable to load domains',
      error: domainsError,
      retryLabel: 'Retry domains',
      onRetry: () => { void refetchDomains(); },
      isRetrying: isFetchingDomains,
    },
    {
      key: 'ontology',
      failed: isOntologyError,
      title: 'Unable to load ontology status',
      error: ontologyError,
      retryLabel: 'Retry ontology',
      onRetry: () => { void refetchOntology(); },
      isRetrying: isFetchingOntology,
    },
    {
      key: 'coverage',
      failed: isHeatmapError,
      title: 'Unable to load coverage status',
      error: heatmapError,
      retryLabel: 'Retry coverage',
      onRetry: () => { void refetchHeatmap(); },
      isRetrying: isFetchingHeatmap,
    },
    {
      key: 'gaps',
      failed: isGapsError,
      title: 'Unable to load gap status',
      error: gapsError,
      retryLabel: 'Retry gaps',
      onRetry: () => { void refetchGaps(); },
      isRetrying: isFetchingGaps,
    },
    {
      key: 'seo',
      failed: isSeoError,
      title: 'Unable to load SEO status',
      error: seoError,
      retryLabel: 'Retry SEO',
      onRetry: () => { void refetchSeo(); },
      isRetrying: isFetchingSeo,
    },
    {
      key: 'competitors',
      failed: isCompetitorsError,
      title: 'Unable to load competitor status',
      error: competitorsError,
      retryLabel: 'Retry competitors',
      onRetry: () => { void refetchCompetitors(); },
      isRetrying: isFetchingCompetitors,
    },
    {
      key: 'strategy',
      failed: isRecommendationsError,
      title: 'Unable to load strategy status',
      error: recommendationsError,
      retryLabel: 'Retry strategy',
      onRetry: () => { void refetchRecommendations(); },
      isRetrying: isFetchingRecommendations,
    },
    {
      key: 'crawl-runs',
      failed: isCrawlRunsError,
      title: 'Unable to load crawl run history',
      error: crawlRunsError,
      retryLabel: 'Retry crawl history',
      onRetry: () => { void refetchCrawlRuns(); },
      isRetrying: isFetchingCrawlRuns,
    },
  ].filter((failure) => failure.failed);

  const addDomainMut = useMutation({
    mutationFn: () => projectsApi.addDomain(projectId, {
      url: domainUrl.trim(),
      sitemap_url: domainSitemapUrl.trim() || undefined,
      crawl_delay_seconds: domainDelay.trim() ? Number(domainDelay) : null,
      crawl_robots_policy: domainRobotsPolicy,
      crawl_max_concurrency: Math.max(1, Math.min(10, Number(domainConcurrency) || 1)),
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['domains', projectId] });
      queryClient.invalidateQueries({ queryKey: ['project', projectId] });
      queryClient.invalidateQueries({ queryKey: ['projects'] });
      toast.success('Domain added');
      setShowAddDomain(false);
      setDomainUrl('');
      setDomainSitemapUrl('');
      setDomainDelay('');
      setDomainRobotsPolicy('respect');
      setDomainConcurrency('1');
    },
    onError: (error) => toast.error(`Failed to add domain: ${mutationErrorMessage(error)}`),
  });

  const updateDomainMut = useMutation({
    mutationFn: ({ domainId, data }: {
      domainId: string;
      data: {
        sitemap_url?: string | null;
        crawl_delay_seconds?: number | null;
        crawl_robots_policy?: Domain['crawl_robots_policy'];
        crawl_max_concurrency?: number;
      };
    }) => projectsApi.updateDomain(projectId, domainId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['domains', projectId] });
      toast.success('Crawl settings saved');
    },
    onError: (error) => toast.error(`Failed to update domain: ${mutationErrorMessage(error)}`),
  });

  const crawl = usePipelineStep<string | void>({
    mutationFn: async (runId) => {
      if (runId) return projectsApi.retryCrawlRun(projectId, runId);
      const { api } = await import('@/lib/api/client');
      return api.post<{ task_id: string }>(`/api/v1/ingest/crawl`, { domain_id: crawlDomain?.id });
    },
    invalidateKeys: [['domains', projectId], ['project', projectId], ['crawl-runs', projectId], ['documents', projectId]],
  });

  const ai = useContext(GenerationEnabled);
  const ontology = usePipelineStep({
    mutationFn: () => coverageApi.generateOntology(projectId),
    invalidateKeys: [['ontology', projectId], ['coverage-heatmap', projectId]],
  });

  const coverage = usePipelineStep({
    mutationFn: () => coverageApi.analyze(projectId),
    invalidateKeys: [['coverage-heatmap', projectId], ['gaps', projectId], ['gap-stats', projectId]],
  });

  const seo = usePipelineStep({
    mutationFn: () => seoApi.enrich(projectId),
    invalidateKeys: [['seo-opportunities', projectId]],
  });

  const strategy = usePipelineStep({
    mutationFn: () => strategyApi.generate(projectId),
    invalidateKeys: [['recommendations', projectId], ['strategy-runs', projectId]],
  });

  if (loadingProject) {
    return <div className="text-center py-20"><Loader2 className="w-8 h-8 animate-spin text-gray-400 mx-auto" /></div>;
  }

  if (isProjectError) {
    return (
      <div className="space-y-4">
        <QueryErrorAlert
          title="Unable to load project"
          error={projectError}
          onRetry={() => { void refetchProject(); }}
          retryLabel="Retry project"
          isRetrying={isFetchingProject}
        />
        <Link href="/projects" className="text-sm text-sage-700 hover:underline">Back to projects</Link>
      </div>
    );
  }

  if (!project) {
    return (
      <div className="text-center py-20">
        <p className="text-csip-text font-medium">Project not found</p>
        <Link href="/projects" className="text-sm text-sage-700 hover:underline mt-2 inline-block">Back to projects</Link>
      </div>
    );
  }

  function stepStatus(done: boolean, isNext: boolean): 'complete' | 'ready' | 'locked' {
    if (done) return 'complete';
    if (isNext) return 'ready';
    return 'locked';
  }

  return (
    <div className="project-workspace">
      <Link href="/projects" className="project-back"><ArrowLeft size={15} /> Projects</Link>
      <div className="ci-title">
        <div className="min-w-0">
          <h1>{project.name}</h1>
          {project.description && <p className="text-gray-500 mt-1">{project.description}</p>}
        </div>
        <nav aria-label="Project sections" className="flex flex-wrap gap-4">
          <a href="#documents">Knowledge base</a>
          <a href="#members">Members</a>
        </nav>
      </div>

      {workflowQueryFailures.length > 0 && (
        <div className="mb-6 space-y-3">
          {workflowQueryFailures.map((failure) => (
            <QueryErrorAlert
              key={failure.key}
              title={failure.title}
              error={failure.error}
              onRetry={failure.onRetry}
              retryLabel={failure.retryLabel}
              isRetrying={failure.isRetrying}
            />
          ))}
        </div>
      )}

      <section className="ci-panel project-workflow" aria-label="Project workflow">
        <StepCard
          step={1} title={hasDomain ? 'Crawl settings' : 'Website'} description="Add the website you want to analyze."
          status={stepStatus(hasDomain, !hasDomain)}
          detail={hasDomain ? 'Changes apply to your next crawl.' : undefined}
          actionLabel={hasDomain ? undefined : 'Add Domain'} disabled={addDomainMut.isPending}
          onAction={() => setShowAddDomain(!showAddDomain)}
        />

        {showAddDomain && (
          <div className="project-domain">
            <form className="project-settings"
              onKeyDown={event => { if (event.key === 'Escape' && !addDomainMut.isPending) closeDomainForm(); }}
              onSubmit={event => {
                event.preventDefault();
                if (!addDomainMut.isPending) addDomainMut.mutate();
              }}>
              <label className="grid min-w-0 gap-1 text-xs font-medium">Website URL
                <input type="url" pattern="https?://.+" title="Enter a full URL starting with http:// or https://" autoFocus required value={domainUrl} onChange={(e) => setDomainUrl(e.target.value)} placeholder="https://example.com"
                className="ci-control min-w-0 w-full" /></label>
              <label className="grid min-w-0 gap-1 text-xs font-medium">Sitemap URL (optional)
          <input type="url" pattern="https?://.+" title="Enter a full URL starting with http:// or https://" value={domainSitemapUrl} onChange={(e) => setDomainSitemapUrl(e.target.value)} placeholder="Sitemap URL"
                className="ci-control min-w-0 w-full" /></label>
              <label className="grid min-w-0 gap-1 text-xs font-medium">Delay in seconds (0 to 60)
<input value={domainDelay} onChange={(e) => setDomainDelay(e.target.value)} placeholder="Delay" type="number" min={0} max={60} step={0.5}
                className="ci-control min-w-0 w-full" /></label>
              <label className="grid min-w-0 gap-1 text-xs font-medium">Robots policy
<select value={domainRobotsPolicy} onChange={(e) => setDomainRobotsPolicy(e.target.value as Domain['crawl_robots_policy'])}
                className="ci-control min-w-0 w-full">
                <option value="respect">Respect robots</option>
                <option value="ignore">Ignore robots</option>
                <option value="block_all">Block all</option>
              </select></label>
              <label className="grid min-w-0 gap-1 text-xs font-medium">Parallel fetches (1 to 10)
<input value={domainConcurrency} onChange={(e) => setDomainConcurrency(e.target.value)} placeholder="Fetches" type="number" required min={1} max={10}
                className="ci-control min-w-0 w-full" /></label>
              <div className="flex flex-wrap gap-2">
                <button type="submit" disabled={!domainUrl.trim() || addDomainMut.isPending} className="ci-primary">
                  {addDomainMut.isPending ? 'Adding...' : 'Add'}
                </button>
                <button type="button" className="ci-secondary" disabled={addDomainMut.isPending} onClick={closeDomainForm}>
                  Cancel
                </button>
              </div>
            </form>
          </div>
        )}

        {hasDomain && (
          <div className="project-domains">
            {domains.map((domain) => (
              <DomainPolicyEditor
                key={domain.id}
                domain={domain}
                isSaving={updateDomainMut.isPending && updateDomainMut.variables?.domainId === domain.id}
                onSave={(data) => updateDomainMut.mutate({ domainId: domain.id, data })}
              />
            ))}
          </div>
        )}

        {domains.length > 1 && (
          <label className="block text-sm px-4 py-2">
            Domain to crawl
            <select className="ci-control mt-1" value={crawlDomain.id}
              disabled={crawl.isRunning} onChange={(e) => setCrawlDomainId(e.target.value)}>
              {domains.map(domain => <option key={domain.id} value={domain.id}>{domain.url}</option>)}
            </select>
          </label>
        )}
        <StepCard
          step={2} title="Website crawl" description="Index pages from your website."
          status={stepStatus(crawlDomain?.crawl_status === 'completed', hasDomain)}
          detail={crawlDetail}
          actionLabel={crawlDomain?.crawl_status === 'completed' ? 'Crawl again' : 'Start Crawl'} onAction={() => crawl.run()} isLoading={crawl.isRunning || !!activeCrawlRun}
        />

        {retryableCrawlRun && !crawl.isRunning && (
          <div className="mx-4 mb-3 rounded-lg border border-amber-200 bg-amber-50 p-3 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="flex items-start gap-2 min-w-0">
              <AlertTriangle className="w-4 h-4 text-amber-600 mt-0.5 flex-shrink-0" />
              <div className="min-w-0">
                <p className="text-xs font-semibold text-amber-900">
                  Crawl {retryableCrawlRun.status === 'stale' ? 'stalled' : 'failed'}
                </p>
                <p className="text-xs text-amber-800">
                  {retryableCrawlRun.last_error || crawlRunDetail(retryableCrawlRun)}
                </p>
              </div>
            </div>
            <button
              onClick={() => crawl.run(retryableCrawlRun.id)}
              disabled={crawl.isRunning}
              className="ci-secondary shrink-0"
            >
              {crawl.isRunning ? <Loader2 className="w-3 h-3 animate-spin" /> : <RotateCcw className="w-3 h-3" />}
              Retry Crawl
            </button>
          </div>
        )}

        <StepCard
          step={3} title="Topic map" disabled={!ai} description={ai ? "Group indexed pages by topic." : generationHint}
          status={stepStatus(hasOntology, hasCrawled && !hasOntology)}
          detail={hasOntology ? `${ontologyData?.total_nodes ?? 0} topics mapped` : undefined}
          actionLabel="Map topics" onAction={() => ontology.run()} isLoading={ontology.isRunning}
        />

        <StepCard
          step={4} title="Coverage" description="Check depth, freshness and authority for each topic."
          status={stepStatus(hasCoverage, hasOntology && !hasCoverage)}
          detail={hasCoverage ? `${scored} topics scored` : undefined}
          actionLabel="Run analysis" onAction={() => coverage.run()} isLoading={coverage.isRunning}
          href={hasCoverage ? `/coverage?project_id=${encodeURIComponent(projectId)}` : undefined}
        />

        <StepCard
          step={5} title="Keyword research" description="Find search volume and difficulty for missing topics."
          status={stepStatus(hasSeo, hasCoverage && !hasSeo)}
          detail={hasSeo ? `${enriched} keywords enriched` : undefined}
          actionLabel="Get keyword data" onAction={() => seo.run()} isLoading={seo.isRunning}
          href={hasSeo ? `/seo?project_id=${encodeURIComponent(projectId)}` : undefined}
        />

        <StepCard
          step={6} title="Competitors" description="Compare your coverage with other websites."
          status={stepStatus(hasCompetitors, hasCoverage && !hasCompetitors)}
          detail={hasCompetitors ? `${competitors.length} competitor${competitors.length > 1 ? 's' : ''} tracked` : undefined}
          actionLabel="Add competitors" href={`/competitors?project_id=${encodeURIComponent(projectId)}`}
        />

        <StepCard
          step={7} title="Content strategy" disabled={!ai} description={ai || (!hasSeo && !hasCompetitors) ? "Prioritize topics to create or update." : generationHint}
          status={stepStatus(hasStrategy, (hasSeo || hasCompetitors) && !hasStrategy)}
          detail={hasStrategy ? `${recommendations.length} recommendations` : undefined}
          actionLabel="Generate strategy" onAction={() => strategy.run()} isLoading={strategy.isRunning}
          href={hasStrategy ? `/reports?project_id=${encodeURIComponent(projectId)}` : undefined}
        />
      </section>

      <DocumentInventory projectId={projectId} />
      <ProjectMembersPanel projectId={projectId} />
    </div>
  );
}

function crawlRunDetail(run: CrawlRun | undefined, fallback?: string) {
  if (!run) return fallback;
  const total = run.scheduled_url_count || 0;
  const processed = run.processed_url_count || 0;
  const remaining = (run.pending_url_count || 0) + (run.running_url_count || 0);
  const progress = total > 0 ? `${processed}/${total} URLs` : `${processed} URLs`;
  const retryPrefix = run.retry_of_run_id ? 'Retry: ' : '';

  if (run.status === 'queued') return `${retryPrefix}Queued ${remaining || total || 0} URLs`;
  if (run.status === 'running') return `${retryPrefix}Crawling ${progress}, ${remaining} remaining`;
  if (run.status === 'failed') return `Last crawl failed after ${progress}`;
  if (run.status === 'stale') return `Crawl stalled after ${progress}`;
  if (run.status === 'completed') return `${run.pages_crawled} ${run.pages_crawled === 1 ? 'page' : 'pages'} indexed, ${run.chunks_created} ${run.chunks_created === 1 ? 'passage' : 'passages'}`;
  return fallback;
}
