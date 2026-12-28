import { afterEach, describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { Workspace } from '@/components/LocalWorkspace';
import { WorkspaceSettings } from '@/components/WorkspaceSettings';
import { Connections } from '@/components/Connections';
import { within } from '@testing-library/react';

it('distinguishes paused sync from an expired authorization', () => {
  const link = {site:'https://example.org', target:'123', next:null, synced:null,
    syncing:false, enabled:false, error:'Next sync will retry', data:null};
  const view = (reconnect:boolean) => <Connections project="test" selection={undefined}
    accounts={{admin:true, google:true, sites:[], scheduler:true, links:{ga4:{...link,reconnect}}}}
    hosts={[]} close={() => {}} reload={async()=>{}} />;
  const {rerender} = render(view(false));
  const card = within(screen.getByRole('article', {name:'Google Analytics 4'}));
  expect(card.getByText('Paused')).toBeInTheDocument();
  expect(card.queryByText(/next sync will retry/i)).toBeNull();
  expect(card.getByRole('button',{name:'Resume sync'})).toBeEnabled();
  rerender(view(true));
  expect(card.getByRole('button',{name:'Reconnect'})).toBeEnabled();
  expect(card.queryByRole('button',{name:'Resume sync'})).toBeNull();
  fireEvent.click(screen.getByRole('button',{name:'Hide sources'}));
  expect(screen.queryByRole('article',{name:'Google Analytics 4'})).toBeNull();
});

vi.mock('next/navigation', () => ({ useSearchParams: () => new URLSearchParams() }));

const account = {
  email: 'owner@example.org', workspace: 'Editorial', role: 'owner',
  ai: false, generation: 'off', cloud: false, local_embeddings: true,
};

function openSettings(role: string) {
  const update = vi.fn();
  const client = new QueryClient({ defaultOptions: { queries: { gcTime: 0 } } });
  render(<QueryClientProvider client={client}>
    <Workspace.Provider value={{ account: { ...account, role }, update }}>
      <WorkspaceSettings system={<span>Runtime</span>} />
    </Workspace.Provider>
  </QueryClientProvider>);
  return update;
}

afterEach(() => vi.unstubAllGlobals());

describe('Self-hosted settings', () => {
  it('shows only the active mode to a viewer', () => {
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    openSettings('viewer');
    expect(screen.getByText(/Only the workspace owner/)).toBeInTheDocument();
    expect(screen.queryByRole('radio')).not.toBeInTheDocument();
    expect(screen.queryByRole('link', { name: 'Team' })).not.toBeInTheDocument();
    expect(fetch).not.toHaveBeenCalled();
  });

  it('discovers on demand, tests the model, and keeps the current choice on failure', async () => {
    const fetch = vi.fn()
      .mockResolvedValueOnce(Response.json({ models: ['example:4b'] }))
      .mockResolvedValueOnce(Response.json({ detail: 'Local test failed' }, { status: 503 }))
      .mockResolvedValueOnce(Response.json({ account: { ...account, generation: 'ollama:example:4b', ai: true } }));
    vi.stubGlobal('fetch', fetch);
    const update = openSettings('owner');
    expect(screen.getByRole('radio', { name: 'Cloud API' })).toBeDisabled();
    expect(fetch).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('radio', { name: 'Local with Ollama' }));
    await screen.findByRole('option', { name: 'example:4b' });
    fireEvent.change(screen.getByLabelText('Installed model'), { target: { value: 'example:4b' } });
    fireEvent.click(screen.getByText('Test and save'));
    expect(await screen.findByRole('alert')).toHaveTextContent('Local test failed');
    expect(update).not.toHaveBeenCalled();
    expect(screen.getByRole('status')).toHaveTextContent('Active · Off');
    fireEvent.click(screen.getByText('Test and save'));
    await screen.findByText(/Local test passed/);
    expect(fetch).toHaveBeenLastCalledWith('/api/v1/account/generation', expect.objectContaining({
      body: JSON.stringify({ choice: 'ollama:example:4b' }),
    }));
    expect(update).toHaveBeenCalledTimes(1);
  });
});
