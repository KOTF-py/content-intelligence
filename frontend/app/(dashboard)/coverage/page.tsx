'use client';
import { usePipelineStep } from '@/lib/hooks/usePipelineStep';
import { useContext } from 'react';
import { GenerationEnabled, generationHint } from '@/lib/generation';

import { useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { projectsApi } from '@/lib/api/projects';
import { coverageApi } from '@/lib/api/coverage';
import { CoverageHeatmap } from '@/components/coverage/CoverageHeatmap';
import { Loader2, ListTree } from 'lucide-react';
import Link from 'next/link';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';

export default function CoveragePage() {
  const { data: projects = [], isLoading, error, refetch } = useQuery({ queryKey: ['projects'], queryFn: projectsApi.list });
  const params = useSearchParams();
  const projectId = params.get('project_id') || projects[0]?.id || '';
  const setSelectedProject = (id: string) => window.history.replaceState(null, '', '?project_id=' + encodeURIComponent(id));

  const ai = useContext(GenerationEnabled);
  const genOntology = usePipelineStep({
    mutationFn: () => coverageApi.generateOntology(projectId),
    invalidateKeys: [['ontology', projectId], ['coverage-heatmap', projectId]],
  });

  if (error) {
    return <QueryErrorAlert title="Unable to load projects" error={error}
      onRetry={() => { void refetch(); }} retryLabel="Retry projects" />;
  }
  if (isLoading) return <p role="status">Loading projects…</p>;

  return (
    <div>
      <div className="ci-title">
        <h1>Coverage</h1>
        <div className="flex min-w-0 flex-wrap items-center gap-3">
          {projects.length > 1 && (
            <select
              aria-label="Project" value={projectId}
              onChange={(e) => setSelectedProject(e.target.value)}
              className="ci-control max-w-full"
            >
              {projects.map((p) => (<option key={p.id} value={p.id}>{p.name}</option>))}
            </select>
          )}
          {projectId && (
            <button
              onClick={() => genOntology.run()}
              disabled={!ai || genOntology.isRunning}
              className="ci-secondary"
            >
              {genOntology.isRunning ? <Loader2 className="w-4 h-4 animate-spin" /> : <ListTree className="w-4 h-4" />}
              Generate topics
            </button>
          )}
        </div>
      </div>

      {projectId && !ai && <p className="mb-4 text-sm text-gray-600">{generationHint}</p>}
      {!projectId ? (
        <section className="ci-panel p-6">
          <h2>No projects to analyze</h2>
          <p className="mt-2 mb-5 text-gray-500">Create a project and index its pages to measure topic coverage.</p>
          <Link href="/projects" className="ci-primary">Create project</Link>
        </section>
      ) : (
        <CoverageHeatmap key={projectId} projectId={projectId} />
      )}
    </div>
  );
}
