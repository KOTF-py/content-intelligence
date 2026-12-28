'use client';

import { useEffect, useState } from 'react';
import { BarChart3, FileText, Search, RefreshCw, Pause, Play, Unplug, Settings2 } from 'lucide-react';
import { api } from '@/lib/api/client';

export type Provider = 'gsc' | 'ga4' | 'wordpress';
export type Google = Exclude<Provider, 'wordpress'>;
export type Selection = {
  project: string;
  provider: Google;
  ticket: string;
  choices: Record<string, string>;
};
type Link = {
  site: string;
  target: string;
  next: string | null;
  synced: string | null;
  syncing: boolean;
  enabled: boolean;
  error: string | null;
  reconnect?: boolean;
  streamMismatch?: boolean;
  data: unknown;
};
export type Accounts = {
  links: Partial<Record<Provider, Link>>;
  google: boolean;
  admin: boolean;
  sites: string[];
  projectSites?: string[];
  scheduler: boolean;
};
export const endpoint = (id: string) => '/api/v1/marketing/' + encodeURIComponent(id);
export const pendingKey = 'csip-google-flow';
export const providers = [
  { id: 'gsc', name: 'Search Console', description: 'Queries, clicks and ranking URLs', icon: Search },
  { id: 'ga4', name: 'Google Analytics 4', description: 'Organic sessions and key events', icon: BarChart3 },
  { id: 'wordpress', name: 'WordPress', description: 'Published URLs and edit dates', icon: FileText },
] as const;

const when = (value: string) =>
  new Date(value).toISOString().slice(0, 16).replace('T', ' ') + ' UTC';
const button =
  'rounded-lg border border-sage-200 px-3 py-2 text-sm font-medium hover:bg-sage-50 disabled:opacity-50';
const primary =
  'rounded-lg bg-[#193f37] text-white px-4 py-2 text-sm font-medium hover:bg-[#265d51] disabled:opacity-50';
const field = 'block w-full min-w-0 px-3 py-2 mt-1 rounded-lg border border-sage-300 bg-white text-gray-900';

export function Connections({
  project,
  accounts,
  hosts,
  selection,
  close,
  reload,
}: {
  project: string;
  accounts: Accounts;
  hosts: string[];
  selection: Selection | undefined;
  close: () => void;
  reload: () => Promise<unknown>;
}) {
  const [busy, setBusy] = useState(false);
  const [expanded, setExpanded] = useState(!accounts.links.gsc?.synced);
  const [property, choose] = useState('');
  const [streams, setStreams] = useState<string[]>();
  const [streamError, setStreamError] = useState(false);
  const [site, setSite] = useState('');
  const [acknowledged, confirmSite] = useState(false);
  const prior = selection && accounts.links[selection.provider];
  const ga = accounts.links.ga4;
  const report = ga?.data as {pages?: unknown[],start:string,end:string,propertyName?:string} | undefined;
  const mismatch = (value: string) => Boolean(value && (
    (hosts.length && !hosts.includes(value)) ||
    (accounts.projectSites?.length && !accounts.projectSites.includes(value))
  ));
  const projectSites = accounts.projectSites ?? [];
  const expected = projectSites.length ? projectSites : hosts;
  const preferred = expected.filter(value => !mismatch(value));
  const matches = streams?.filter(value => preferred.includes(value)) ?? [];
  const selectedStream = site || (matches.length === 1 ? matches[0] : '');
  const open = expanded || !!selection;
  useEffect(() => {
    if (selection?.ticket) setExpanded(true);
    choose('');
    setSite('');
    confirmSite(false);
    setStreams(undefined);
  }, [selection?.ticket]);
  useEffect(() => {
    if (!property || selection?.provider !== 'ga4') return;
    let active = true;
    setStreamError(false);
    void api.post<{sites:string[]}>(endpoint(project) + '/ga4/streams', {ticket:selection.ticket,target:property})
      .then(({sites}) => {
        if (!active) return;
        setStreams(sites);
        setSite('');
      }).catch(() => { if (active) setStreamError(true); });
    return () => {active = false};
  }, [project, selection, property]);
  const [error, setError] = useState('');
  const [wp, showWp] = useState(false);
  const [removing, remove] = useState<Provider>();
  async function send(source: Provider, action: string, body: Record<string, string> = {}) {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const result = await api.post<{ url: string; state: string }>(
        endpoint(project) + '/' + source + '/' + action,
        body
      );
      if (action === 'start') {
        const url = new URL(result.url);
        if (url.origin !== 'https://accounts.google.com' || url.pathname !== '/o/oauth2/v2/auth')
          throw Error();
        sessionStorage.setItem(
          pendingKey,
          JSON.stringify({ state: result.state, project, provider: source })
        );
        location.assign(url.href);
        return;
      }
      if (action === 'connect' || action === 'disconnect') {
        close();
        showWp(false);
        remove(undefined);
      }
      await reload();
    } catch {
      setError(
        action === 'connect'
          ? 'Could not verify the connection. Saved reports are unchanged. Check the property and start again.'
          : 'Could not change the connection. Refresh and retry.'
      );
    } finally {
      setBusy(false);
    }
  }
  return (
    <section aria-label="Connected accounts" className="space-y-3">
      <div className="source-summary">
        <div className="min-w-0 space-y-1">
          {accounts.links.gsc?.synced ? (
            <p className="source-date">
              <RefreshCw size={13} aria-hidden="true" />
              Search Console · Last sync {when(accounts.links.gsc.synced)}
            </p>
          ) : <h2 className="font-semibold">Connected accounts</h2>}
          {providers.map(({id,name}) => {
            const link = accounts.links[id];
            if (!link) return null;
            if (link.streamMismatch) {
              return <p key={id} className="text-amber-900 [overflow-wrap:anywhere]">
                GA4 · The saved property has no stream for {link.site}.{' '}
                {accounts.admin ? 'Reconnect' : 'Ask a project admin to reconnect'}{preferred.length === 1
                  ? ' with the property for ' + preferred[0] + '.' : ' with the correct web stream.'}
              </p>;
            }
            const state = link.reconnect ? 'Reconnect required' : !link.enabled ? 'Paused' : link.error ? 'Retry pending'
              : link.syncing ? 'Syncing' : !link.synced ? 'Waiting for first report' : '';
            return state && <p key={id} className="text-amber-900">{name} · {state}</p>;
          })}
          {ga && !ga.streamMismatch && mismatch(ga.site) && (
            <p className="text-amber-900 [overflow-wrap:anywhere]">
              Saved GA4 host · {ga.site}. {hosts.length > 0 && !hosts.includes(ga.site)
                ? `Search Console uses ${hosts.slice(0, 3).join(', ')}${hosts.length > 3 ? ' and other hosts' : ''}.`
                : 'The project uses a different host.'} Only exact page URLs match.
            </p>
          )}
          {ga?.synced && !ga.streamMismatch && report?.pages?.length === 0 &&
            <p className="break-words">No eligible organic landing pages for {ga.site} from {report.start} to {report.end}. Check data collection and the reporting host.</p>}
          {!accounts.scheduler && <p>Automatic sync is not configured.</p>}
        </div>
        {!selection && <button className={button} aria-expanded={open} aria-controls="source-controls"
          onClick={() => setExpanded(!expanded)}><Settings2 size={15} aria-hidden="true" />{open ? 'Hide sources' : 'Manage sources'}</button>}
      </div>
      <div id="source-controls" hidden={!open} className="space-y-3">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <span className="text-sm text-sage-700">
          {accounts.scheduler
            ? 'Daily sync · Last 28 days, ending 3 days ago'
            : 'Automatic sync is not configured'}
        </span>
      </div>
      <div className="grid gap-3 lg:grid-cols-3">
        {providers.map(({ id, name, description, icon: Icon }) => {
          const link = accounts.links[id];
          const ready =
            accounts.scheduler && (id === 'wordpress' ? !!accounts.sites.length : accounts.google);
          const waiting =
            link?.enabled && (link.syncing || (!!link.next && Date.parse(link.next) <= Date.now()));
          const state = !link
            ? 'Not connected'
            : link.reconnect ? 'Reconnect required' : !link.enabled ? 'Paused' : waiting
              ? 'Syncing'
              : link.error
                ? 'Needs attention'
                : link.synced ? 'Connected' : 'Waiting for first report';
          return (
            <article
              key={id}
              aria-label={name}
              className="flex flex-col gap-3 min-w-0 rounded-2xl border border-sage-200 bg-white p-4"
            >
              <div className="flex justify-between items-center gap-1">
                <span className="rounded-xl p-2 bg-sage-50 text-sage-800">
                  <Icon size={20} />
                </span>
                <span
                  className={
                    'rounded-full px-2.5 py-1 text-xs font-medium ' +
                    (link?.error
                      ? 'bg-amber-50 text-amber-900'
                      : link?.enabled
                        ? 'bg-emerald-50 text-emerald-800'
                        : 'bg-gray-100 text-gray-600')
                  }
                >
                  {state}
                </span>
              </div>
              <div className="flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="font-semibold">{name}</h3>
                  {id !== 'gsc' && <span className="rounded-md bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-900">Experimental</span>}
                </div>
                {id === 'ga4' && link && <p className="text-xs break-words">{report?.propertyName || 'Saved property'}</p>}
                <p className="text-sm text-gray-600 break-words">
                  {link ? (id === 'ga4' ? link.site + ' · ' + link.target : link.target) : description}
                </p>
              </div>
              {link && (
                <div className="text-xs leading-5 text-gray-600">
                  <p>{link.synced ? 'Last sync ' + when(link.synced) : link.reconnect ? 'No report imported' : 'Waiting for first report'}</p>
                  {link.next && !waiting && <p>Next sync {when(link.next)}</p>}
                  {link.error && <p className="text-amber-900">
                    {link.streamMismatch
                      ? 'Choose the Google account that manages this site. Check the property and web stream before replacing the connection.'
                      : !link.enabled && !link.reconnect ? 'Last attempt failed. Resume to retry.' : link.error}
                    {link.synced && ' Showing the last successful report.'}
                  </p>}
                </div>
              )}
              {accounts.admin &&
                (!link ? (
                  <div>
                    {ready ? (
                      <button
                        className={primary}
                        disabled={busy}
                        onClick={() => (id === 'wordpress' ? showWp(true) : void send(id, 'start'))}
                      >
                        Connect {name}
                      </button>
                    ) : (
                      <span className="text-xs text-gray-600">
                        {id === 'wordpress'
                          ? 'Add an approved site in the server settings'
                          : 'Add Google OAuth in the server settings'}
                      </span>
                    )}
                  </div>
                ) : removing === id ? (
                  <div className="text-sm space-y-2">
                    <p>
                      Remove the saved credentials and report from this project? Revoke access separately at
                      the provider.
                    </p>
                    <button
                      disabled={busy}
                      className={button + ' text-red-800'}
                      onClick={() => void send(id, 'disconnect')}
                    >
                      Remove account
                    </button>
                    <button className="ml-3" onClick={() => remove(undefined)}>
                      Cancel
                    </button>
                  </div>
                ) : (
                  <div className="flex flex-wrap gap-1">
                    {link.enabled && (
                      <button
                        className={button + ' flex items-center gap-1'}
                        disabled={busy || waiting || !ready}
                        onClick={() => void send(id, 'refresh')}
                      >
                        <RefreshCw size={14} />
                        Sync now
                      </button>
                    )}
                    {id !== 'wordpress' && ready && (
                      <button className={button} disabled={busy || !!selection || waiting} onClick={() => void send(id, 'start')}>
                        {link.reconnect ? 'Reconnect' : 'Change property'}
                      </button>
                    )}
                    {(!link.reconnect || link.enabled) && (
                      <button
                        className={button}
                        disabled={busy}
                        title={link.enabled ? 'Pause sync' : 'Resume sync'}
                        aria-label={link.enabled ? 'Pause sync' : 'Resume sync'}
                        onClick={() => void send(id, link.enabled ? 'pause' : 'resume')}
                      >
                        {link.enabled ? <Pause size={15} /> : <span className="flex items-center gap-1"><Play size={15} /> Resume</span>}
                      </button>
                    )}
                    <button
                      className={button}
                      title="Disconnect"
                      aria-label="Disconnect"
                      disabled={busy}
                      onClick={() => remove(id)}
                    >
                      <Unplug size={15} />
                    </button>
                  </div>
                ))}
            </article>
          );
        })}
      </div>
      </div>
      {!accounts.admin && <p className="text-sm">A project admin can manage these accounts.</p>}
      {error && (
        <p role="alert" className="text-red-800">
          {error}
        </p>
      )}
      {selection && (
        <form
          className="rounded-xl border bg-white p-5 space-y-3 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            void send(selection.provider, 'connect', {
              ticket: selection.ticket,
              target: String(form.get('target')),
              site: String(form.get('site') || ''),
              ...(prior ? {replace: prior.target, previousSite: prior.site} : {}),
            });
          }}
        >
          <label className="block font-medium">
            Choose a {selection.provider === 'ga4' ? 'GA4 property' : 'Search Console site'}
            <select required name="target" className={field} value={property} onChange={(e) => {
              choose(e.target.value); setSite(''); setStreams(undefined); setStreamError(false); confirmSite(false);
            }}>
              <option disabled value="">
                Select a property
              </option>
              {Object.entries(selection.choices).map(([id, label]) => (
                <option key={id} value={id}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {selection.provider === 'ga4' && (
            <div className="space-y-2 break-words">
              <p>Project sites · {accounts.projectSites?.join(', ') || 'None configured'}</p>
              <p>Search Console hosts · {hosts.join(', ') || 'No report yet'}</p>
              {property && (streamError ? <p role="alert">Could not verify streams. Check Google access and restart setup.</p>
                : !streams ? <p role="status">Checking web streams…</p>
                : streams.length === 0 ? <p role="alert">No web stream found. Choose another property or set up a stream in GA4.</p>
                : <label className="block">GA4 web stream for organic traffic
                    <select className={field} name="site" required value={selectedStream} onChange={e=>{setSite(e.target.value);confirmSite(false)}}>
                      <option disabled value="">Choose a stream</option>
                      {streams.map(value => <option key={value} value={value}>
                        {value}{matches.includes(value) ? ' (exact match)' : ''}
                      </option>)}
                    </select>
                  </label>)}
              {!!streams?.length && expected.length > 0 && !matches.length && !selectedStream && (
                <p role="status" className="text-amber-900">
                  No exact match. Check the property or switch Google accounts to find the stream for your project.
                </p>
              )}
              {mismatch(selectedStream) && <label className="block rounded-lg bg-amber-50 p-3 text-amber-900">
                This host differs from the project or Search Console. Only exact URLs can be joined.
                <span className="block mt-2"><input type="checkbox" required checked={acknowledged}
                  onChange={e=>confirmSite(e.target.checked)} /> I verified this host belongs to this project.</span>
              </label>}
            </div>
          )}
          <p>
            Members of this project will be able to view this report. Your selection expires after 10 minutes.
          </p>
          {prior && <p>After verification, this replaces the saved account and report for this source.</p>}
          <button className={primary} disabled={busy || !property || (selection.provider === 'ga4' && (!selectedStream || (mismatch(selectedStream) && !acknowledged)))}>
            {busy ? 'Verifying…' : prior ? 'Replace and sync' : 'Connect and sync'}
          </button>
          <button type="button" className="ml-4" onClick={close}>
            Cancel
          </button>
        </form>
      )}
      {wp && (
        <form
          className="rounded-xl border bg-white p-5 space-y-3 text-sm"
          autoComplete="off"
          onSubmit={(event) => {
            event.preventDefault();
            const form = new FormData(event.currentTarget);
            event.currentTarget.reset();
            void send('wordpress', 'connect', {
              site: String(form.get('site')),
              username: String(form.get('username')),
              password: String(form.get('password')),
            });
          }}
        >
          <h3 className="font-semibold">Connect a WordPress reader account</h3>
          <p>
            Use a dedicated subscriber account. Create an application password under Users → Profile in
            WordPress. Never enter your normal sign-in password.
          </p>
          <div className="grid gap-3 md:grid-cols-3">
            <label>
              Approved website
              <select className={field} required name="site">
                {accounts.sites.map((s) => (
                  <option key={s}>{s}</option>
                ))}
              </select>
            </label>
            <label>
              Username
              <input className={field} required name="username" />
            </label>
            <label>
              Application password
              <input className={field} required autoComplete="new-password" type="password" name="password" />
            </label>
          </div>
          <button className={primary} disabled={busy}>
            Connect and sync
          </button>
          <button type="button" className="ml-4" onClick={() => showWp(false)}>
            Cancel
          </button>
        </form>
      )}
    </section>
  );
}
