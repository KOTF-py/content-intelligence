'use client';

import { useContext, useEffect, useState, type ReactNode } from 'react';
import { useSearchParams } from 'next/navigation';
import Link from 'next/link';
import dynamic from 'next/dynamic';
import { useQuery } from '@tanstack/react-query';
import { RefreshCw } from 'lucide-react';
import { BusinessContact } from './Brand';
import { Workspace, TeamSettings, request, type Account } from './LocalWorkspace';

const Administration = dynamic(() => import('./Administration'));
const SystemPosture = dynamic(() => import('./Administration').then(mod => mod.SystemPosture));
const Billing = dynamic(() => import('./Billing'));

export function WorkspaceSettings({ system }: { system: ReactNode }) {
  const workspace = useContext(Workspace);
  const tab = useSearchParams().get('tab');
  if (!workspace) return null;
  const { account } = workspace;
  const owner = account.role === 'owner';
  const admin = owner || account.role === 'admin';
  const tabs = [
    { id: 'ai', title: 'AI generation', body: <GenerationSettings /> },
    ...(owner ? [{ id: 'team', title: 'Team', body: <TeamSettings /> }] : []),
    ...(admin ? [
      { id: 'activity', title: 'Usage & audit', body: <Administration /> },
      { id: 'billing', title: 'Billing', body: <Billing /> },
      { id: 'system', title: 'System health', body: <>{system}<SystemPosture /></> },
    ] : []),
  ];
  const current = tabs.find(item => item.id === tab) ?? tabs[0];
  return (
    <div className="workspace-settings">
      <h1>Workspace settings</h1>
      <nav aria-label="Workspace settings" className="settings-tabs">
        {tabs.map(item => (
          <Link key={item.id} href={item.id === 'ai' ? '/settings' : '/settings?tab=' + item.id}
            aria-current={current === item ? 'page' : undefined}>
            {item.title}
          </Link>
        ))}
      </nav>
      {current.body}
      <p className="settings-license">
        Personal use only. For business licensing, connector setup or deployment, contact{' '}
        <BusinessContact>reda@scabera.com</BusinessContact>.
      </p>
    </div>
  );
}

function GenerationSettings() {
  const { account, update } = useContext(Workspace)!;
  const owner = account.role === 'owner';
  const current = account.generation;
  const active = current.startsWith('ollama:') ? 'Local · ' + current.slice(7) : current === 'cloud' ? 'Cloud' : 'Off';
  const [mode, setMode] = useState(current.split(':')[0]);
  const [model, setModel] = useState(current.slice(7));
  const [busy, setBusy] = useState(false);
  const [error, fail] = useState('');
  const [success, notify] = useState('');
  useEffect(() => {
    setMode(current.split(':')[0]);
    setModel(current.slice(7));
  }, [current]);
  const local = mode === 'ollama';
  const models = useQuery({
    queryKey: ['installed-ollama-models'],
    queryFn: () => request<{ models: string[] }>('/models'),
    enabled: owner && local,
    retry: false,
    refetchOnWindowFocus: false,
  });
  const available = models.data?.models ?? [];
  const choice = local ? 'ollama:' + model : mode;
  async function save() {
    setBusy(true);
    fail('');
    notify('');
    try {
      const result = await request<{ account: Account }>('/generation', { choice });
      update(result);
      notify(local ? 'Local test passed. The model is ready.' : 'Workspace settings saved.');
    } catch (e) {
      fail(e instanceof Error ? e.message : 'Could not save your selection.');
    } finally {
      setBusy(false);
    }
  }
  const options = [
    { id: 'off', title: 'Off', detail: 'Keep search and content analysis running without generated text.', disabled: false },
    { id: 'ollama', title: 'Local with Ollama', detail: account.local_embeddings
      ? 'Run on your hardware without an API key or cloud fallback.'
      : 'Enable local embeddings on the server to use Ollama.', disabled: !account.local_embeddings },
    { id: 'cloud', title: 'Cloud API', detail: account.cloud
      ? 'Send prompts to your configured provider. Usage may incur charges.'
      : 'Add a provider key on the server to enable cloud generation.', disabled: !account.cloud },
  ];
  return (
    <section className="ci-panel settings-form">
      <header className="settings-heading">
        <h2>Generation provider</h2>
        <span className="settings-active" role="status">Active · {active}</span>
      </header>
      <p className="settings-note">Applies to topic maps and strategy reports. Search Console sync runs independently.</p>
      {!owner ? <p className="mt-4">Only the workspace owner can change this setting.</p> : (
        <>
          <fieldset disabled={busy} className="settings-options">
            <legend className="sr-only">Generation provider</legend>
            {options.map(({ id, title, detail, disabled }) => (
              <label key={id}>
                <input type="radio" name="provider" aria-label={title} aria-describedby={'provider-' + id}
                  checked={mode === id} disabled={disabled}
                  onChange={() => { setMode(id); fail(''); notify(''); }} />
                <span>
                  <span className="block font-medium">{title}</span>
                  <span className="block settings-note" id={'provider-' + id}>{detail}</span>
                </span>
              </label>
            ))}
          </fieldset>
          {local && (
            <div className="mt-5 space-y-2">
              <label className="font-medium" htmlFor="installed-model">Installed model</label>
              <div className="flex flex-wrap gap-2">
                <select id="installed-model" disabled={busy || models.isFetching} value={available.includes(model) ? model : ''}
                  className="ci-control min-w-0 flex-auto basis-52"
                  onChange={e => { setModel(e.target.value); fail(''); notify(''); }}>
                  <option value="">{models.isFetching ? 'Checking Ollama…' : 'Choose a local model'}</option>
                  {available.map(name => <option key={name}>{name}</option>)}
                </select>
                <button className="ci-secondary" disabled={busy || models.isFetching} onClick={() => void models.refetch()}>
                  <RefreshCw size={15} aria-hidden /> Refresh
                </button>
              </div>
              {models.error ? <p role="alert">{models.error.message}</p> :
                !models.isFetching && !available.length ? <p>Run <code>ollama pull qwen3.5:4b</code> on the host, then refresh.</p> : null}
              <p className="settings-note">The test checks a short JSON response without using project data. The first run may take a minute.</p>
            </div>
          )}
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button type="button" onClick={() => void save()} disabled={busy || (local ? !account.local_embeddings || models.isFetching || models.isError || !available.includes(model) : current === choice)}
              className="ci-primary">
              {busy ? local ? 'Testing local model…' : 'Saving…' : local ? 'Test and save' : 'Save changes'}
            </button>
            {error && <p role="alert">{error}</p>}
            {success && <p role="status">{success}</p>}
          </div>
        </>
      )}
    </section>
  );
}
