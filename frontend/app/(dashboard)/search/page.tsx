'use client';

import { Fragment, useMemo, useEffect, useRef, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import Link from 'next/link';
import {
  ArrowDown, ArrowUp, ArrowUpRight, ArrowUpDown, CalendarDays, Check, ChevronDown,
  Download, FileText, Folder, Search, SlidersHorizontal, X,
} from 'lucide-react';
import './review.css';
import { api } from '@/lib/api/client';
import { Connections, endpoint, pendingKey, type Accounts, type Selection } from '@/components/Connections';
import { readContext, pageFacts, type PageContext } from '@/lib/page-context';
import { projectsApi, type Project } from '@/lib/api/projects';
import { gapsApi } from '@/lib/api/gaps';
import { useSearchParams } from 'next/navigation';
import { displayPeriod, indexGaps, readQueries, reviewBrief, type SearchRow } from '@/lib/search-review';

const perPage = 25;
const number = new Intl.NumberFormat('en-US');
const ctr = (r: SearchRow) => ((100 * r.clicks) / r.impressions).toFixed(2) + '%';
const button = 'rounded-lg border border-sage-300 px-3 py-2 text-sm disabled:opacity-50';

export default function SearchReview() {
  const projects = useQuery({ queryKey: ['projects'], queryFn: projectsApi.list });
  const projectParam = useSearchParams().get('project_id');
  const [selected, setSelected] = useState('');
  const [selection, setSelection] = useState<Selection>();
  const [notice, setNotice] = useState('');
  const handled = useRef(false);
  useEffect(() => {
    if (handled.current || !projects.data) return;
    const url = new URL(location.href);
    const state = url.searchParams.get('state');
    if (!state) return;
    handled.current = true;
    const code = url.searchParams.get('code');
    history.replaceState(history.state, '', location.pathname);
    const pending = sessionStorage.getItem(pendingKey);
    sessionStorage.removeItem(pendingKey);
    try {
      const flow = JSON.parse(pending || 'null');
      if (
        !flow ||
        !code ||
        flow.state !== state ||
        !['ga4', 'gsc'].includes(flow.provider) ||
        !projects.data.some((p) => p.id === flow.project)
      )
        throw Error();
      setSelected(flow.project);
      setNotice('Checking property access…');
      void api
        .post<Pick<Selection, 'choices' | 'ticket'>>(
          endpoint(flow.project) + '/' + flow.provider + '/exchange',
          { state, code }
        )
        .then((data) => {
          setSelection({ ...data, project: flow.project, provider: flow.provider });
          setNotice('');
        })
        .catch(() => setNotice('Could not load Google properties. Check read permission and start again.'));
    } catch {
      setNotice('Google connection cancelled or expired. Start again.');
    }
  }, [projects.data]);
  const project = projects.data?.find((p) => p.id === (selected || projectParam)) ?? projects.data?.[0];
  return (
    <div className="search-page">
      <div className="search-heading">
        <h1>Search queries</h1>
        {project && (
          <label className="project-choice">
            <Folder size={16} aria-hidden="true" />
            <span className="sr-only">Project</span>
            <select
              value={project.id}
              onChange={(e) => {
                setSelected(e.target.value);
                setSelection(undefined);
                setNotice('');
              }}
            >
              {projects.data?.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
            </select>
            <ChevronDown size={14} aria-hidden="true" />
          </label>
        )}
      </div>
      {notice && <p role="status">{notice}</p>}
      {projects.isError ? (
        <p role="alert">
          Could not load projects.{' '}
          <button className="underline" onClick={() => void projects.refetch()}>
            Retry
          </button>
        </p>
      ) : projects.isLoading ? (
        <p>Loading projects…</p>
      ) : !project ? (
        <Link className="underline" href="/projects">
          Create a project to start a review
        </Link>
      ) : (
        <ProjectReview
          key={project.id}
          project={project}
          selection={selection?.project === project.id ? selection : undefined}
          close={() => setSelection(undefined)}
        />
      )}
    </div>
  );
}

// A query refresh can also switch the active project, without a select event.
function ProjectReview({
  project,
  selection,
  close,
}: {
  project: Project;
  selection?: Selection;
  close: () => void;
}) {
  const projectId = project.id;
  const query = useQuery({
    queryKey: ['connected-report', project.org_id, projectId],
    gcTime: 0,
    staleTime: 0,
    queryFn: () => api.get<Accounts>(endpoint(projectId)),
    refetchInterval: ({ state }) =>
      Object.values(state.data?.links ?? {}).some(
        (link) => link?.enabled && (link.syncing || (link.next && Date.parse(link.next) <= Date.now()))
      )
        ? 3000
        : 60000,
  });
  const accounts = query.data;
  const report = useMemo(() => {
    const links = accounts?.links;
    let rows: SearchRow[] = [];
    const contexts: PageContext[] = [];
    let issue = '';
    try {
      if (typeof links?.gsc?.data === 'string') rows = readQueries(links.gsc.data);
      for (const source of ['ga4', 'wordpress'] as const) {
        const link = links?.[source];
        if (!link?.data) continue;
        const context = readContext(
          JSON.stringify({ format: 'csip.pages.v1', site: link.site, [source]: link.data })
        );
        if (context.period && rows[0]?.period && context.period !== rows[0].period) {
          issue = 'GA4 and Search Console cover different periods. Page traffic is hidden until both sync.';
        } else contexts.push(context);
      }
    } catch {
      issue = 'A connected report could not be read. Sync again or check the source.';
    }
    return { rows, contexts, issue };
  }, [accounts]);
  if (query.isError)
    return (
      <p role="alert">
        Could not load accounts.{' '}
        <button className="underline" onClick={() => void query.refetch()}>
          Retry
        </button>
      </p>
    );
  if (!accounts) return <p>Loading accounts…</p>;
  return (
    <>
      <Connections
        project={projectId}
        accounts={accounts}
        hosts={Array.from(new Set(report.rows.flatMap(row => row.page && URL.canParse(row.page) ? [new URL(row.page).origin] : [])))}
        selection={selection}
        close={close}
        reload={query.refetch}
      />
      {report.issue && (
        <p role="alert" className="text-amber-900">
          {report.issue}
        </p>
      )}
      {report.rows.length ? (
        <Review key={accounts.links.gsc?.target} project={project} rows={report.rows} contexts={report.contexts} />
      ) : (
        <section className="rounded-xl bg-white border border-sage-200 p-6 space-y-3">
          <h2 className="text-xl font-semibold">Review search demand</h2>
          <p>
            {accounts.links.gsc
              ? 'Search queries will appear after the first successful sync.'
              : 'Connect Search Console to see which pages already rank. The experimental GA4 and WordPress connectors add page performance and edit dates.'}
          </p>
          {report.contexts.map((context) => (
            <div key={context.site + context.cms}>
              <h3 className="font-semibold">
                {context.cms ? 'WordPress' : 'GA4'} · {context.site} · {context.entries.size} pages
              </h3>
              {Array.from(context.entries)
                .slice(0, 10)
                .map(([path, value]) => (
                  <p key={path} className="break-all text-sm py-1">
                    {path} · {value.modified || value.traffic?.sessions + ' organic sessions'}
                  </p>
                ))}
            </div>
          ))}
        </section>
      )}
    </>
  );
}


const columns = [
  ['impressions', 'Impressions'], ['clicks', 'Clicks'], ['ctr', 'CTR'], ['position', 'Position'],
] as const;
type Metric = (typeof columns)[number][0];

const metric = (row: SearchRow, key: Metric) =>
  key === 'ctr' ? row.clicks / row.impressions : row[key];

function Review({
  project,
  rows,
  contexts,
}: {
  project: Project;
  rows: SearchRow[];
  contexts: PageContext[];
}) {
  const projectId = project.id;
  const gaps = useQuery({
    queryKey: ['search-review-gaps', projectId],
    enabled: Boolean(projectId),
    queryFn: () => gapsApi.list(projectId, { status: 'open', limit: 100 }),
  });
  const match = useMemo(() => indexGaps(gaps.data?.gaps ?? []), [gaps.data]);
  const [filter, setFilter] = useState('');
  const [range, setRange] = useState(false);
  const [requestedPage, setPage] = useState(0);
  const [focus, setFocus] = useState<Pick<SearchRow, 'query' | 'page'>>();
  const [gapsOnly, setGapsOnly] = useState(false);
  const [sort, setSort] = useState<{key: Metric; ascending: boolean}>({
    key: 'impressions', ascending: false,
  });
  const available = !!gaps.data && !gaps.isError;
  const results = useMemo(() => {
    const term = filter.trim().toLowerCase();
    const included = rows.filter(r =>
      (!range || (r.position >= 4 && r.position <= 15)) &&
      (!term || r.query.toLowerCase().includes(term) || r.page.toLowerCase().includes(term))
    );
    included.sort((a, b) => (sort.ascending ? 1 : -1) * (metric(a, sort.key) - metric(b, sort.key)));
    const withGaps = available ? included.filter(r => match(r.query).length > 0) : [];
    return { included, withGaps };
  }, [rows, filter, range, available, match, sort]);
  const filtered = gapsOnly ? results.withGaps : results.included;
  const maxImpressions = useMemo(() =>
    rows.reduce((largest, r) => Math.max(largest, r.impressions), 1), [rows]);
  function resetPage() {
    setFocus(undefined);
    setPage(0);
  }
  const sheet = useRef<HTMLElement>(null);
  function changePage(next: number) {
    setFocus(undefined);
    setPage(next);
    sheet.current?.focus({preventScroll: true});
    sheet.current?.scrollIntoView({block: 'start'});
  }
  function changeSort(key: Metric) {
    setSort(prev => ({ key, ascending: prev.key === key ? !prev.ascending : key === 'position' }));
    resetPage();
  }
  // Follow the same query and landing page when a sync changes rank or metrics.
  const selectedIndex = focus
    ? filtered.findIndex((row) => row.query === focus.query && row.page === focus.page)
    : -1;
  const page = selectedIndex >= 0
    ? Math.floor(selectedIndex / perPage)
    : Math.min(requestedPage, Math.max(0, Math.ceil(filtered.length / perPage) - 1));
  const shown = filtered.slice(page * perPage, (page + 1) * perPage);
  const active = selectedIndex >= 0 ? filtered[selectedIndex] : undefined;
  const matching = active && !gaps.isError ? match(active.query) : [];

  const facts = active ? contexts.flatMap((context) => pageFacts(context, active.page)) : [];

  const panel = useRef<HTMLElement>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const dismiss = () => {
    setPage(page);
    setFocus(undefined);
    trigger.current?.focus();
  };
  useEffect(() => {
    if (focus && panel.current) {
      panel.current.focus({preventScroll: true});
      panel.current.scrollIntoView({block: 'nearest'});
    }
  }, [focus]);
  function download() {
    if (!active) return;
    const text = [reviewBrief(active, matching, project.name), ...facts].join('\n');
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/plain;charset=utf-8' }));
    link.download = 'content-review.txt';
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 1000);
  }

  return (
    <section ref={sheet} tabIndex={-1} className="search-sheet" aria-label="Search opportunities"
      onKeyDown={event => { if (event.key === 'Escape' && focus) dismiss(); }}>
      <span className="sr-only" id="gap-description">Has a matching open gap</span>
      <div className="query-scope">
        <div className="scope-options" role="group" aria-label="Query scope">
          <button type="button" aria-pressed={!gapsOnly} onClick={() => {setGapsOnly(false);resetPage();}}>
            All results <span>{number.format(results.included.length)}</span>
          </button>
          <button type="button" aria-pressed={gapsOnly} disabled={!available && !gapsOnly}
            onClick={() => {setGapsOnly(true);resetPage();}}>
            With gaps <span>{available ? number.format(results.withGaps.length) : '…'}</span>
          </button>
        </div>
        {rows[0]?.period && (
          <span className="report-period"><CalendarDays size={15} aria-hidden="true" />{displayPeriod(rows[0].period)}</span>
        )}
      </div>
      <div className="query-tools">
        <label className="query-input">
          <Search size={16} aria-hidden="true" />
          <input type="search" aria-label="Filter by query or page" placeholder="Query or URL"
            value={filter} onChange={event => {setFilter(event.target.value);resetPage();}} />
        </label>
        <label className="rank-filter">
          <input className="rank-control" type="checkbox" checked={range}
            onChange={event => {setRange(event.target.checked);resetPage();}} />
          {range ? <Check size={15} aria-hidden="true" /> : <SlidersHorizontal size={15} aria-hidden="true" />}
          Positions 4 to 15
        </label>
        <details className="mobile-sort" onBlur={event => {
          if (!event.currentTarget.contains(event.relatedTarget)) event.currentTarget.open = false;
        }} onKeyDown={event => {
          if (event.key === 'Escape' && event.currentTarget.open) {
            event.stopPropagation();
            event.currentTarget.open = false;
            event.currentTarget.querySelector('summary')?.focus();
          }
        }}>
          <summary aria-label="Sort queries" title="Sort queries"><ArrowUpDown size={16} aria-hidden="true" /></summary>
          <div>
            {columns.map(([key,label]) => (
              <button key={key} type="button" onClick={event => {
                const menu = event.currentTarget.closest('details');
                if (menu) {
                  menu.open = false;
                  menu.querySelector('summary')?.focus();
                }
                changeSort(key);
              }}>
                {label}
                {key === sort.key && (sort.ascending ? <ArrowUp size={14} /> : <ArrowDown size={14} />)}
              </button>
            ))}
          </div>
        </details>
        <span className="result-count" role="status">{number.format(filtered.length)} of {number.format(rows.length)} rows</span>
      </div>
      {focus && !active && <p className="query-warning" role="status">The selected query and page are no longer in these results.</p>}
      {gaps.isError && !active && (
        <p className="query-warning" role="alert">Gap matching unavailable.{' '}
          <button className="underline" onClick={() => void gaps.refetch()}>Retry</button>
        </p>
      )}
      {!filtered.length && (
        <div className="empty-query">
          <p>{gapsOnly ? 'No matching open gaps in these results.' : 'No queries match these filters.'}</p>
          <button onClick={() => {setFilter('');setRange(false);setGapsOnly(false);resetPage();}}>
            Show all queries
          </button>
        </div>
      )}
      {shown.length > 0 && (
        <table className="review-table">
          <caption className="sr-only">Top query and page pairs by clicks. Select a query to open its review.</caption>
          <thead>
            <tr>
              <th scope="col">Query and page</th>
              {columns.map(([key,label]) => (
                <th scope="col" key={key} aria-sort={sort.key !== key ? undefined : sort.ascending ? 'ascending' : 'descending'}>
                  <span className="compact-label">{label}</span>
                  <button type="button" onClick={() => changeSort(key)}>
                    {label}
                    {sort.key === key && (sort.ascending ? <ArrowUp size={13} /> : <ArrowDown size={13} />)}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {shown.map(r => {
              const expanded = active === r;
              const matched = available && match(r.query).length > 0;
              const values = [number.format(r.impressions), number.format(r.clicks), ctr(r), r.position.toFixed(1)];
              return (
                <Fragment key={JSON.stringify([r.query, r.page])}>
                  <tr className={expanded ? 'query-item is-open' : 'query-item'}>
                    <td className="query-name">
                      <div>
                        <button aria-describedby={matched ? "gap-description" : undefined} aria-expanded={expanded} aria-controls={expanded ? 'query-review' : undefined}
                          onClick={event => {
                            trigger.current = event.currentTarget;
                            setFocus(expanded ? undefined : { query: r.query, page: r.page });
                          }}>
                          <ChevronDown size={16} className="query-chevron" aria-hidden="true" />
                          <span>{r.query}</span>
                          {matched && <span title="Matching content gap"><FileText size={14} className="has-gap" aria-hidden="true" /></span>}
                        </button>
                        {r.page && (
                          <a href={r.page} className="page-link" target="_blank" rel="noopener noreferrer"
                            title={r.page}>{r.page.replace(/^https?:\/\//i, '')}<ArrowUpRight size={12} aria-hidden="true" /></a>
                        )}
                      </div>
                    </td>
                    {columns.map(([key,label],j) => (
                      <td className="query-stat" key={key}>
                        <span className="compact-label">{label}</span>
                        <span className="stat-value">
                          {key === 'impressions' && <span className="bar-rail" aria-hidden="true">
                            <span style={{width: (r.impressions / maxImpressions * 100) + '%'}} />
                          </span>}
                          {values[j]}
                        </span>
                      </td>
                    ))}
                  </tr>
                  {expanded && (
                    <tr className="review-row">
                      <td colSpan={5}>
                        <section aria-label="Query review" className="query-detail" id="query-review" tabIndex={-1} ref={panel}>
                          <div className="detail-main">
                            {gaps.isError ? (
                              <p role="alert">Gap matching unavailable.{' '}
                                <button className="underline" onClick={() => void gaps.refetch()}>Retry</button>
                              </p>
                            ) : !gaps.data ? <p>Checking open gaps…</p> : (
                              <>
                                <h2>{matching.length ? (matching.length === 1 ? 'Matching content gap' : 'Matching content gaps')
                                  : gaps.data.total === 0 ? 'No open gaps to compare' : 'No exact match in the gaps checked'}</h2>
                                {matching.map(g => (
                                  <Link className="match-link" key={g.id}
                                    href={'/gaps?project_id=' + encodeURIComponent(projectId) + '&gap_id=' + encodeURIComponent(g.id)}>
                                    {g.topic} <ArrowUpRight size={16} aria-hidden="true" />
                                  </Link>
                                ))}
                                {gaps.data.total > 0 && (
                                  <p className="match-note">Checked topics and sample questions in {number.format(gaps.data.gaps.length)}
                                    {gaps.data.total > gaps.data.gaps.length && ' of ' + number.format(gaps.data.total)}
                                    {gaps.data.total === 1 ? ' open gap.' : ' open gaps.'}</p>
                                )}
                              </>
                            )}
                            {!r.page && <p>Confirm the ranking URL in Search Console before editing.</p>}
                            {facts.map((line,i) => <p className="page-fact" key={i}>{line}</p>)}
                          </div>
                          <button className="download-brief" onClick={download} disabled={gaps.isLoading}>
                            <Download size={16} aria-hidden="true" /> Download review brief
                          </button>
                          <button className="close-query" onClick={dismiss} aria-label="Back to query" title="Back to query (Esc)">
                            <X size={17} aria-hidden="true" />
                          </button>
                        </section>
                      </td>
                    </tr>
                  )}
                </Fragment>
              );
            })}
          </tbody>
        </table>
      )}
      {filtered.length > perPage && (
        <div className="flex flex-wrap gap-4 items-center justify-end p-3 text-sm">
          <button className={button} disabled={!page} onClick={() => changePage(page-1)}>Previous</button>
          <span role="status">Page {page+1} of {Math.ceil(filtered.length / perPage)}</span>
          <button className={button} disabled={(page+1)*perPage >= filtered.length}
            onClick={() => changePage(page+1)}>Next</button>
        </div>
      )}
    </section>
  );
}
