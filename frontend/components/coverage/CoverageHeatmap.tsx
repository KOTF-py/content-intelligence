'use client';
import { useState } from 'react';
import Link from 'next/link';
import { usePipelineStep } from '@/lib/hooks/usePipelineStep';

import { useQuery } from '@tanstack/react-query';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { coverageApi, type TopicCoverage } from '@/lib/api/coverage';
import { Loader2, Play, CornerDownRight } from 'lucide-react';

const levels = [
  { label: 'Excellent', min: 0.8, color: 'bg-green-500' },
  { label: 'Good', min: 0.6, color: 'bg-green-300' },
  { label: 'Fair', min: 0.4, color: 'bg-yellow-400' },
  { label: 'Weak', min: 0.2, color: 'bg-orange-400' },
  { label: 'Missing', min: 0, color: 'bg-red-500' },
];

// Display the full tree. Retain detached topics even if the parent is missing.
function topicRows(topics: TopicCoverage[]) {
  const groups = new Map<string | null, TopicCoverage[]>();
  for (const topic of topics) {
    const group = groups.get(topic.parent_id) || [];
    group.push(topic);
    groups.set(topic.parent_id, group);
  }
  const seen = new Set<string>();
  const rows: TopicCoverage[] = [];
  function visit(topic: TopicCoverage) {
    if (seen.has(topic.id)) return;
    seen.add(topic.id);
    rows.push(topic);
    groups.get(topic.id)?.forEach(visit);
  }
  groups.get(null)?.forEach(visit);
  topics.forEach(visit);
  return rows;
}

export function CoverageHeatmap({ projectId }: { projectId: string }) {

  const [query, setQuery] = useState('');
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['coverage-heatmap', projectId],
    queryFn: () => coverageApi.heatmap(projectId),
    enabled: !!projectId,
  });

  const analyzeMut = usePipelineStep({
    mutationFn: () => coverageApi.analyze(projectId),
    invalidateKeys: [['coverage-heatmap', projectId], ['gaps', projectId], ['gap-stats', projectId]],
  });

  const topics = data?.data || [];
  const search = query.trim().toLowerCase();
  const shown = topicRows(topics).filter((topic) => topic.name.toLowerCase().includes(search));

  if (error) return (
    <QueryErrorAlert title="Unable to load coverage heatmap" error={error}
      onRetry={() => { void refetch(); }} retryLabel="Retry heatmap" />
  );
  if (isLoading) return <p role="status">Loading topics…</p>;
  if (!topics.length) return (
    <section className="ci-panel p-6">
      <h2>No topics analyzed yet</h2>
      <p className="mt-2 mb-5 text-gray-500">Generate topics from indexed pages, then analyze how well each topic is covered.</p>
      <Link href="/projects" className="ci-secondary">Check indexed pages</Link>
    </section>
  );

  return (
    <section className="ci-panel">
      <div className="flex flex-wrap items-center justify-between gap-3 p-4 sm:p-5">
        <h2 aria-live="polite">{search && `${shown.length} of `}{topics.length} {topics.length === 1 ? 'topic' : 'topics'}</h2>
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <input type="search" aria-label="Filter topics" placeholder="Filter topics" value={query}
            onChange={(e) => setQuery(e.target.value)} className="ci-control min-w-0 max-w-full" />
          <button onClick={() => analyzeMut.run()} disabled={analyzeMut.isRunning} className="ci-primary">
            {analyzeMut.isRunning ? <Loader2 className="w-4 h-4 animate-spin" /> : <Play className="w-4 h-4" />}
            Analyze
          </button>
        </div>
      </div>
      {analyzeMut.isRunning && <p className="px-5 pb-3" role="status">Analyzing coverage…</p>}
      <table className="topic-scores w-full table-fixed text-left tabular-nums">
        <thead className="bg-[var(--ci-subtle)] text-[var(--ci-muted)] text-xs">
          <tr>
            <th scope="col" className="px-4 py-3 font-medium">Topic</th>
            <th scope="col" className="w-[28%] py-3 text-right font-medium">Content</th>
            <th scope="col" className="w-[32%] pr-4 py-3 text-right font-medium">Score</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((topic) => {
            const level = levels.find(item => topic.coverage_score >= item.min);
            const score = Math.round(topic.coverage_score * 100) + '%';
            return (
              <tr key={topic.id} className="border-b border-[var(--ci-line)] hover:bg-[var(--ci-subtle)]">
                <th scope="row" className="px-4 py-3 text-left font-medium [overflow-wrap:anywhere]">
                  <div className="flex items-start gap-1.5" style={{paddingLeft: Math.min(topic.depth, 2) * 4}}>
                    {topic.parent_id && <CornerDownRight aria-hidden="true" className="mt-1 h-3 w-3 shrink-0 text-gray-400" />}
                    <span className={topic.parent_id ? 'font-normal' : undefined}>{topic.name}</span>
                  </div>
                </th>
                <td className="py-3 text-right text-gray-500 text-xs">{topic.scored === false ? 'Not analyzed' :
                  `${topic.content_count} ${topic.content_count === 1 ? 'passage' : 'passages'}`}</td>
                <td className="py-3 pr-4 pl-2 text-right text-sm font-medium">
                  {topic.scored === false ? 'Pending' : (
                    <div className="flex items-center justify-end gap-2" title={level?.label}>
                      <div className="h-1.5 max-w-36 flex-1 overflow-hidden rounded-full bg-[var(--ci-line)]">
                        <div className={`h-full rounded-full ${level?.color}`} style={{width: score}} />
                      </div>
                      <span className="w-11">{score}</span>
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      {!shown.length && (
        <p role="status" className="p-5">No matching topics. <button onClick={() => setQuery('')} className="underline">Clear filter</button></p>
      )}
      <footer className="p-4 sm:p-5 text-xs text-gray-500">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 mb-3">
          {levels.map((level) => (
            <span key={level.label} className="flex items-center gap-1.5">
              <span className={`w-2 h-2 rounded-full ${level.color}`} />{level.label}
            </span>
          ))}
        </div>
        Passages are sections of your indexed pages. <Link href="/projects" className="underline">Check indexed pages</Link>
      </footer>
    </section>
  );
}
