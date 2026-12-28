'use client';

import '@/components/projects/workspace.css';
import Link from 'next/link';
import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { projectsApi } from '@/lib/api/projects';
import { ApiError } from '@/lib/api/client';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';
import { FolderKanban, Plus, Trash2, Globe, Loader2, ArrowRight } from 'lucide-react';
import { toast } from 'sonner';

interface ProjectDeleteBlocker {
  page_id?: string;
  document_source_id?: string | null;
  url?: string | null;
  title?: string | null;
  reason?: string;
  retention_policy?: string;
  retention_expires_at?: string | null;
  legal_hold?: boolean;
}

function projectDeleteBlockers(error: Error): ProjectDeleteBlocker[] {
  const detail = error instanceof ApiError ? error.detail : undefined;
  if (!detail || typeof detail !== 'object') return [];
  const blockers = (detail as { blockers?: unknown }).blockers;
  if (!Array.isArray(blockers)) return [];
  return blockers.filter((item): item is ProjectDeleteBlocker => Boolean(item) && typeof item === 'object');
}

export default function ProjectsPage() {
  const queryClient = useQueryClient();
  const [showCreate, setShowCreate] = useState(false);
  const closeCreate = () => {
    setShowCreate(false);
    document.getElementById('new-project')?.focus();
  };
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [domainUrl, setDomainUrl] = useState('');
  const [addingDomainFor, setAddingDomainFor] = useState<string | null>(null);
  const [deleteBlock, setDeleteBlock] = useState<{ projectName: string; blockers: ProjectDeleteBlocker[] } | null>(null);

  const {
    data: projects = [],
    isLoading,
    isFetching: isFetchingProjects,
    isError: isProjectsError,
    error: projectsError,
    refetch: refetchProjects,
  } = useQuery({
    queryKey: ['projects'],
    queryFn: projectsApi.list,
  });

  const createMut = useMutation({
    mutationFn: projectsApi.create,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects'] });
      closeCreate();
      setNewName('');
      setNewDesc('');
      toast.success('Project created');
    },
    onError: (error: Error) => toast.error(`Failed to create project: ${error.message}`),
  });

  const deleteMut = useMutation({
    mutationFn: projectsApi.delete,
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['projects'] });
      setDeleteBlock(null);
      toast.success('Project deleted');
    },
    onError: (error: Error, projectId: string) => {
      const blockers = projectDeleteBlockers(error);
      if (blockers.length) {
        setDeleteBlock({
          projectName: projects.find((project) => project.id === projectId)?.name || 'Project',
          blockers,
        });
      }
      toast.error(`Failed to delete project: ${error.message}`);
    },
  });

  const addDomainMut = useMutation({
    mutationFn: ({ projectId, url }: { projectId: string; url: string }) =>
      projectsApi.addDomain(projectId, { url }),
    onSuccess: (_, { projectId }) => {
      queryClient.invalidateQueries({ queryKey: ['projects'] });
      queryClient.invalidateQueries({ queryKey: ['domains', projectId] });
      queryClient.invalidateQueries({ queryKey: ['project', projectId] });
      setAddingDomainFor(null);
      document.getElementById(`domain-${projectId}`)?.focus();
      setDomainUrl('');
      toast.success('Domain added');
    },
    onError: (error: Error) => toast.error(`Failed to add domain: ${error.message}`),
  });

  return (
    <div>
      <div className="ci-title">
        <h1>Projects</h1>
        <button id="new-project" onClick={() => setShowCreate(true)} aria-expanded={showCreate} className="ci-primary">
          <Plus size={16} /> New Project
        </button>
      </div>

      {showCreate && (
        <form className="ci-panel project-create mb-5 p-4" aria-label="Create project"
          onKeyDown={event => { if (event.key === 'Escape' && !createMut.isPending) closeCreate(); }}
          onSubmit={event => {
            event.preventDefault();
            if (newName.trim() && !createMut.isPending) createMut.mutate({ name: newName.trim(), description: newDesc.trim() });
          }}>
          <label className="grid min-w-0 gap-1 text-xs font-medium">Project name
            <input autoFocus required value={newName} onChange={(e) => setNewName(e.target.value)}
              placeholder="Project name" className="ci-control min-w-0" />
          </label>
          <label className="grid min-w-0 gap-1 text-xs font-medium">Description (optional)
            <input value={newDesc} onChange={(e) => setNewDesc(e.target.value)}
              placeholder="Description (optional)" className="ci-control min-w-0" />
          </label>
          <div className="flex gap-2">
            <button type="submit" disabled={!newName.trim() || createMut.isPending} className="ci-primary">
              {createMut.isPending ? 'Creating...' : 'Create'}
            </button>
            <button type="button" onClick={closeCreate} disabled={createMut.isPending} className="ci-secondary">Cancel</button>
          </div>
        </form>
      )}

      {deleteBlock && (
        <div className="mb-6 rounded-xl border border-red-200 bg-red-50 p-4">
          <div className="flex items-start justify-between gap-4">
            <div>
              <p className="text-sm font-semibold text-red-900">Project deletion blocked: {deleteBlock.projectName}</p>
              <div className="mt-2 space-y-2">
                {deleteBlock.blockers.map((blocker, index) => (
                  <div key={`${blocker.page_id || blocker.document_source_id || index}`} className="rounded-lg bg-white/70 px-3 py-2 text-xs text-red-900">
                    <p className="font-medium">{blocker.title || blocker.url || blocker.page_id || 'Protected document'}</p>
                    <p className="mt-0.5 text-red-700">{blocker.reason || 'Retention policy prevents deletion'}</p>
                    <p className="mt-0.5 text-red-600">
                      {blocker.retention_policy || 'standard'}
                      {blocker.legal_hold ? ' - legal hold' : ''}
                      {blocker.retention_expires_at ? ` - expires ${new Date(blocker.retention_expires_at).toLocaleDateString()}` : ''}
                    </p>
                  </div>
                ))}
              </div>
            </div>
            <button
              type="button"
              onClick={() => setDeleteBlock(null)}
              className="rounded-md px-2 py-1 text-xs font-medium text-red-700 hover:bg-red-100"
            >
              Dismiss
            </button>
          </div>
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
      ) : isLoading ? (
        <div className="text-center py-12">
          <Loader2 className="w-8 h-8 animate-spin text-gray-500 mx-auto" />
        </div>
      ) : projects.length === 0 ? (
        <div className="ci-panel text-center px-4 py-10">
          <FolderKanban className="w-7 h-7 text-gray-500 mx-auto mb-3" />
          <p className="text-csip-text font-medium">No projects yet</p>
          <p className="text-sm text-gray-500 mt-1">Create a project and add your domain to start analyzing</p>
        </div>
      ) : (
        <ul className="ci-panel">
          {projects.map((project) => (
            <li key={project.id} className="project-row">
              <div className="project-entry">
                <div>
                  <Link className="project-link" href={`/projects/${encodeURIComponent(project.id)}`}>
                    {project.name} <ArrowRight size={16} className="shrink-0" />
                  </Link>
                  {project.description && <p className="project-meta">{project.description}</p>}
                  <p className="project-meta">
                    <Globe size={14} /> {project.domain_count} domain{project.domain_count !== 1 ? 's' : ''}
                  </p>
                </div>
                <div className="project-actions">
                  <button id={`domain-${project.id}`} aria-expanded={addingDomainFor === project.id}
                    disabled={addDomainMut.isPending}
                    onClick={() => { setDomainUrl(''); setAddingDomainFor(addingDomainFor === project.id ? null : project.id); }}
                    className="ci-secondary">
                    <Plus size={15} /> Add domain
                  </button>
                  <button
                    onClick={() => {
                      if (window.confirm(`Delete project "${project.name}"? This removes project data when retention allows it.`)) {
                        deleteMut.mutate(project.id);
                      }
                    }}
                    disabled={deleteMut.isPending && deleteMut.variables === project.id}
                    className="project-icon-button" title="Delete project"
                    aria-label={`Delete ${project.name}`}
                  >
                    {deleteMut.isPending && deleteMut.variables === project.id ? (
                      <Loader2 className="w-4 h-4 animate-spin" />
                    ) : (
                      <Trash2 className="w-4 h-4" />
                    )}
                  </button>
                </div>
              </div>
              {addingDomainFor === project.id && (
                <form className="project-domain-form"
                  onKeyDown={event => {
                    if (event.key === 'Escape' && !addDomainMut.isPending) {
                      setAddingDomainFor(null);
                      document.getElementById(`domain-${project.id}`)?.focus();
                    }
                  }}
                  onSubmit={event => {
                    event.preventDefault();
                    if (!addDomainMut.isPending) addDomainMut.mutate({ projectId: project.id, url: domainUrl.trim() });
                  }}>
                  <label className="grid gap-1 text-xs font-medium">Website URL
                    <input type="url" required pattern="https?://.+" autoFocus
                      value={domainUrl} onChange={(e) => setDomainUrl(e.target.value)}
                      placeholder="https://example.com" className="ci-control min-w-0" />
                  </label>
                  <button type="submit" disabled={!domainUrl.trim() || addDomainMut.isPending} className="ci-primary">
                    {addDomainMut.isPending ? 'Adding...' : 'Add'}
                  </button>
                  <button type="button" disabled={addDomainMut.isPending} className="ci-secondary" onClick={() => {
                    setAddingDomainFor(null);
                    document.getElementById(`domain-${project.id}`)?.focus();
                  }}>Cancel</button>
                </form>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
