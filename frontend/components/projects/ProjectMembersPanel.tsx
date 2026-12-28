'use client';

import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Loader2, Plus, Save, Trash2 } from 'lucide-react';
import { toast } from 'sonner';

import { projectsApi, type ProjectMember, type ProjectMemberRole } from '@/lib/api/projects';
import { QueryErrorAlert } from '@/components/ui/QueryErrorAlert';

const MEMBER_ROLES: ProjectMemberRole[] = ['viewer', 'contributor', 'editor', 'admin'];

function ProjectMemberRow({
  member,
  isSaving,
  isDeleting,
  onSave,
  onDelete,
}: {
  member: ProjectMember;
  isSaving: boolean;
  isDeleting: boolean;
  onSave: (memberId: string, data: { email?: string | null; display_name?: string | null; role?: ProjectMemberRole }) => void;
  onDelete: () => void;
}) {
  const [displayName, setDisplayName] = useState(member.display_name || '');
  const [email, setEmail] = useState(member.email || '');
  const [role, setRole] = useState<ProjectMemberRole>(member.role);

  return (
    <div className="project-members border-t border-sage-100 pt-3">
      <div className="min-w-0">
        <p className="truncate text-xs font-semibold text-csip-text">{member.user_id}</p>
        <p className="text-[11px] text-gray-500">Added {member.created_at ? new Date(member.created_at).toLocaleDateString() : 'recently'}</p>
      </div>
      <input
        value={displayName}
        onChange={(event) => setDisplayName(event.target.value)}
        placeholder="Display name"
        aria-label={`Display name for ${member.user_id}`}
        className="ci-control min-w-0"
      />
      <input
        value={email}
        onChange={(event) => setEmail(event.target.value)}
        placeholder="Email"
        aria-label={`Email for ${member.user_id}`}
        className="ci-control min-w-0"
      />
      <select
        value={role}
        onChange={(event) => setRole(event.target.value as ProjectMemberRole)}
        aria-label={`Role for ${member.user_id}`}
        className="ci-control min-w-0"
      >
        {MEMBER_ROLES.map((roleOption) => (
          <option key={roleOption} value={roleOption}>{roleOption}</option>
        ))}
      </select>
      <div className="flex justify-end gap-1">
        <button
          onClick={() => onSave(member.id, {
            display_name: displayName.trim() || null,
            email: email.trim() || null,
            role,
          })}
          disabled={isSaving || isDeleting}
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg bg-sage-500 text-white hover:bg-sage-600 disabled:opacity-50"
          title="Save member"
          aria-label={`Save member ${member.user_id}`}
        >
          {isSaving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Save className="h-3.5 w-3.5" />}
        </button>
        <button
          onClick={onDelete}
          disabled={isDeleting || isSaving}
          className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-red-200 text-red-600 hover:bg-red-50 disabled:opacity-50"
          title="Remove member"
          aria-label={`Remove member ${member.user_id}`}
        >
          {isDeleting ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Trash2 className="h-3.5 w-3.5" />}
        </button>
      </div>
    </div>
  );
}

export function ProjectMembersPanel({ projectId }: { projectId: string }) {
  const queryClient = useQueryClient();
  const [userId, setUserId] = useState('');
  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<ProjectMemberRole>('contributor');

  const {
    data: members = [],
    isLoading,
    isFetching: isFetchingMembers,
    isError: isMembersError,
    error: membersError,
    refetch: refetchMembers,
  } = useQuery({
    queryKey: ['project-members', projectId],
    queryFn: () => projectsApi.listMembers(projectId),
    enabled: !!projectId,
  });

  const addMember = useMutation({
    mutationFn: () => projectsApi.addMember(projectId, {
      user_id: userId.trim(),
      display_name: displayName.trim() || null,
      email: email.trim() || null,
      role,
    }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['project-members', projectId] });
      setUserId('');
      setDisplayName('');
      setEmail('');
      setRole('contributor');
      toast.success('Project member added');
    },
    onError: (error: Error) => toast.error(`Failed to add project member: ${error.message}`),
  });

  const updateMember = useMutation({
    mutationFn: ({ memberId, data }: {
      memberId: string;
      data: { email?: string | null; display_name?: string | null; role?: ProjectMemberRole };
    }) => projectsApi.updateMember(projectId, memberId, data),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['project-members', projectId] });
      queryClient.invalidateQueries({ queryKey: ['gaps', projectId] });
      toast.success('Project member updated');
    },
    onError: (error: Error) => toast.error(`Failed to update project member: ${error.message}`),
  });

  const deleteMember = useMutation({
    mutationFn: (memberId: string) => projectsApi.deleteMember(projectId, memberId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['project-members', projectId] });
      queryClient.invalidateQueries({ queryKey: ['gaps', projectId] });
      toast.success('Project member removed');
    },
    onError: (error: Error) => toast.error(`Failed to remove project member: ${error.message}`),
  });

  function confirmDeleteMember(member: ProjectMember) {
    const label = member.display_name || member.email || member.user_id;
    if (!window.confirm(`Remove ${label} from this project?`)) return;
    deleteMember.mutate(member.id);
  }

  return (
    <section id="members" className="ci-panel project-section">
      <header>
        <h2>Project members</h2>
        {isLoading && <Loader2 className="h-4 w-4 animate-spin text-gray-400" />}
        {!isLoading && <p className="text-xs text-gray-500">
          {isMembersError ? 'Member roster unavailable' : `${members.length} member${members.length === 1 ? '' : 's'}`}
        </p>}
      </header>

      {isMembersError ? (
        <QueryErrorAlert
          title="Unable to load project members"
          error={membersError}
          onRetry={() => { void refetchMembers(); }}
          retryLabel="Retry members"
          isRetrying={isFetchingMembers}
          className="mb-4"
        />
      ) : (
        <div className="project-members mb-4">
          <input
            value={userId}
            onChange={(event) => setUserId(event.target.value)}
            placeholder="User ID"
            aria-label="New member user ID"
            className="ci-control min-w-0"
          />
          <input
            value={displayName}
            onChange={(event) => setDisplayName(event.target.value)}
            placeholder="Display name"
            aria-label="New member display name"
            className="ci-control min-w-0"
          />
          <input
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="Email"
            aria-label="New member email"
            className="ci-control min-w-0"
          />
          <select
            value={role}
            onChange={(event) => setRole(event.target.value as ProjectMemberRole)}
            aria-label="New member role"
            className="ci-control min-w-0"
          >
            {MEMBER_ROLES.map((roleOption) => (
              <option key={roleOption} value={roleOption}>{roleOption}</option>
            ))}
          </select>
          <button
            onClick={() => addMember.mutate()}
            disabled={!userId.trim() || addMember.isPending}
            className="ci-primary"
            aria-label="Add project member"
          >
            {addMember.isPending ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
            Add
          </button>
        </div>
      )}

      {isMembersError ? null : members.length === 0 && !isLoading ? (
        <p className="text-xs text-gray-500">No project members yet.</p>
      ) : (
        <div className="space-y-2">
          {members.map((member) => (
            <ProjectMemberRow
              key={member.id}
              member={member}
              isSaving={updateMember.isPending && updateMember.variables?.memberId === member.id}
              isDeleting={deleteMember.isPending && deleteMember.variables === member.id}
              onSave={(memberId, data) => updateMember.mutate({ memberId, data })}
              onDelete={() => confirmDeleteMember(member)}
            />
          ))}
        </div>
      )}
    </section>
  );
}
