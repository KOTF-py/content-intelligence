'use client';

import { Suspense, useEffect, useState } from 'react';
import { useSearchParams } from 'next/navigation';
import { useQuery } from '@tanstack/react-query';
import { projectsApi } from '@/lib/api/projects';
import { GapBacklog } from '@/components/gaps/GapBacklog';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { Loader2 } from 'lucide-react';
import Link from 'next/link';

function GapsPageContent() {
  const searchParams = useSearchParams();
  const linkedProjectId = searchParams.get('project_id') || '';
  const linkedGapId = searchParams.get('gap_id') || '';
  const linkedCommentId = searchParams.get('comment_id') || '';
  const {
    data: projects = [],
    isLoading: isLoadingProjects,
    isFetching: isFetchingProjects,
    isError: isProjectsError,
    error: projectsError,
    refetch: refetchProjects,
  } = useQuery({
    queryKey: ['projects'],
    queryFn: projectsApi.list,
  });

  const [selectedProject, setSelectedProject] = useState<string>(linkedProjectId);
  const projectId = selectedProject || projects[0]?.id || '';

  useEffect(() => {
    if (linkedProjectId) {
      setSelectedProject(linkedProjectId);
    }
  }, [linkedProjectId]);

  return (
    <div>
      <div className="ci-title">
        <h1>Content gaps</h1>
        {!isProjectsError && projects.length > 1 && (
          <select
            aria-label="Project" value={projectId}
            onChange={(e) => setSelectedProject(e.target.value)}
            className="ci-control max-w-full"
          >
            {projects.map((p) => (
              <option key={p.id} value={p.id}>{p.name}</option>
            ))}
          </select>
        )}
      </div>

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
          <p className="mt-2 mb-5 text-gray-500">Create a project and index its pages to find topics that need more detail.</p>
          <Link href="/projects" className="ci-primary">Create project</Link>
        </section>
      ) : (
        <GapBacklog
          key={projectId}
          projectId={projectId}
          initialGapId={projectId === linkedProjectId ? linkedGapId || undefined : undefined}
          initialCommentId={projectId === linkedProjectId ? linkedCommentId || undefined : undefined}
        />
      )}
    </div>
  );
}

export default function GapsPage() {
  return (
    <Suspense fallback={<div className="text-center py-12"><Loader2 className="w-8 h-8 animate-spin text-gray-500 mx-auto" /></div>}>
      <GapsPageContent />
    </Suspense>
  );
}
