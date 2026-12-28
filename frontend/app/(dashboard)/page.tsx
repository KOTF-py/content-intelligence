'use client';

import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { ArrowRight, ArrowUpRight, CalendarDays, ChevronDown } from 'lucide-react';
import { api } from '@/lib/api/client';
import { projectsApi, type Project } from '@/lib/api/projects';
import { gapsApi } from '@/lib/api/gaps';
import { competitorsApi } from '@/lib/api/competitors';
import { displayPeriod, readQueries } from '@/lib/search-review';
import { type Accounts, endpoint } from '@/components/Connections';
import { OnboardingChecklist } from '@/components/onboarding/OnboardingChecklist';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';

const number = new Intl.NumberFormat('en-US');

function SearchOverview({project, href}: {project: Project; href: string}) {
  const sources = useQuery({
    queryKey: ['connected-report', project.org_id, project.id],
    queryFn: () => api.get<Accounts>(endpoint(project.id)),
    gcTime: 0,
    staleTime: 0,
    refetchInterval: 60000,
  });
  const source = sources.data?.links.gsc;
  const rows = useMemo(() => {
    if (!source?.data) return [];
    try {
      if (typeof source.data !== 'string') return null;
      return readQueries(source.data).slice(0, 5);
    } catch {
      return null;
    }
  }, [source?.data]);
  if (sources.isError) return (
    <p role="alert" className="home-message">
      Could not load search data. <button onClick={() => void sources.refetch()}>Retry</button>
    </p>
  );
  if (!sources.data) return <p role="status" className="home-message">Loading search queries…</p>;
  const issue = !source ? '' : source.reconnect ? 'Reconnect Search Console to refresh this report.'
    : !source.enabled ? 'Search Console sync is paused.'
    : source.error ? 'The last sync failed.' : '';
  if (!rows?.length) {
    const message = !source ? 'Connect Search Console to see which searches lead to your pages.'
      : issue || (rows === null ? 'Search data could not be read. Try syncing again.'
        : source.syncing ? 'Search Console is syncing…'
        : source.synced ? 'Search Console returned no query and page pairs.' : 'Waiting for the first Search Console sync.');
    return <p className="home-message">{message} <Link href={href}>Manage sources</Link></p>;
  }
  return (
    <section className="top-search" aria-labelledby="top-queries">
      <div className="top-search-title">
        <h2 id="top-queries">Top search queries</h2>
        {rows[0].period && <span><CalendarDays size={15} />{displayPeriod(rows[0].period)}</span>}
      </div>
      {issue && <p className="home-warning">{issue} Showing the last saved report. <Link href={href}>Manage sources</Link></p>}
      <table>
        <caption className="sr-only">Top query and page pairs in the saved Search Console report, ranked by impressions</caption>
        <thead><tr>
          <th scope="col">Query and page</th>
          <th scope="col" aria-sort="descending">Impressions</th>
          <th scope="col">Clicks</th>
          <th scope="col">Avg. position</th>
        </tr></thead>
        <tbody>
          {rows.map(row => (
            <tr key={JSON.stringify([row.query, row.page])}>
              <th scope="row">
                <strong>{row.query}</strong>
                {row.page && <a href={row.page} target="_blank" rel="noreferrer" title={row.page}>
                  <span>{row.page.replace(/^https?:\/\//i, '')}</span><ArrowUpRight size={12} />
                </a>}
              </th>
              <td>
                <div className="impression-value">
                  <div aria-hidden="true"><i style={{width: (row.impressions / rows[0].impressions * 100) + '%'}} /></div>
                  {number.format(row.impressions)}
                </div>
              </td>
              <td>{number.format(row.clicks)}</td>
              <td>{row.position.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export default function DashboardPage() {
  const list = useQuery({queryKey: ['projects'], queryFn: projectsApi.list});
  const projectParam = useSearchParams().get('project_id');
  const projects = list.data ?? [];
  const project = projects.find(p => p.id === projectParam) ?? projects[0];
  const id = project?.id ?? '';
  const stats = useQuery({
    queryKey: ['gap-stats', id], queryFn: () => gapsApi.stats(id), enabled: !!id,
  });
  const competitors = useQuery({
    queryKey: ['competitors', id], queryFn: () => competitorsApi.list(id), enabled: !!id,
  });
  const encoded = encodeURIComponent(id);
  const scope = '?project_id=' + encoded;
  const review = projects.length > 1 && project !== projects[0] ? '/search' + scope : '/search';
  const counts = stats.isError ? undefined : stats.data;
  const rivals = competitors.isError ? undefined : competitors.data?.length;
  return (
    <div className="workspace-home">
      {list.isError ? (
        <>
          <h1>Projects</h1>
          <QueryErrorAlert
            title="Unable to load project workspace" error={list.error} onRetry={() => void list.refetch()}
            retryLabel="Retry projects" isRetrying={list.isFetching} className="my-6"
          />
          <Link className="home-link" href="/projects">Open projects <ArrowRight size={16}/></Link>
        </>
      ) : list.isLoading ? <p role="status">Loading projects…</p> : !project ? (
        <>
          <div className="home-title"><h1>Projects</h1><Link className="review-link" href="/projects">Create a project <ArrowRight size={16}/></Link></div>
          <OnboardingChecklist />
        </>
      ) : (
        <>
          <div className="home-title">
            <div className="project-title">
              <h1>{project.name}</h1>
              {projects.length > 1 && <>
                <ChevronDown size={20} aria-hidden="true" />
                <select aria-label="Switch project" value={project.id}
                  onChange={event => window.history.replaceState(null, '', '?project_id=' + encodeURIComponent(event.target.value))}>
                  {projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
                </select>
              </>}
            </div>
            <Link href={review} className="review-link">Review search queries <ArrowRight size={16}/></Link>
          </div>
          <div className="project-facts">
            <Link href={'/projects/' + encoded}>
              <span>Domains <ArrowUpRight size={15}/></span>
              <strong>{number.format(project.domain_count)}</strong>
            </Link>
            <Link href={'/gaps' + scope}>
              <span>Open gaps <ArrowUpRight size={15}/></span>
              <strong>{counts ? number.format(counts.open) : stats.isError ? 'N/A' : '…'}</strong>
            </Link>
            <Link href={'/competitors' + scope}>
              <span>Competitors <ArrowUpRight size={15}/></span>
              <strong>{rivals === undefined ? competitors.isError ? 'N/A' : '…' : number.format(rivals)}</strong>
            </Link>
          </div>
          {(stats.isError || competitors.isError) && (
            <p className="home-warning" role="alert">Some counts are unavailable. <button onClick={() => {
              if (stats.isError) void stats.refetch();
              if (competitors.isError) void competitors.refetch();
            }}>Retry counts</button></p>
          )}
          <SearchOverview project={project} href={review} />
        </>
      )}
    </div>
  );
}
