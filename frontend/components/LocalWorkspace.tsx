'use client';
import { createContext, useContext, useId, useState, useEffect, useRef, type FormEvent, type ReactNode } from 'react';
import { ArrowRight, Check, Copy, LockKeyhole, LogOut, UserRound, X } from 'lucide-react';
import { BusinessContact, Scabera } from './Brand';
import { GenerationEnabled } from '@/lib/generation';
import { Providers } from '@/components/providers/Providers';

export type Account = {
  email: string; workspace: string; role: string; ai: boolean;
  generation: string; cloud: boolean; local_embeddings: boolean;
};
export const Workspace = createContext<{ account: Account; update: (state: State) => void } | null>(null);
type State = { account?: Account; setup?: boolean };
type Member = { email: string; role: string; state: string };
const field =
  'mt-1.5 block w-full rounded-xl border border-[#cbcfc9] bg-white px-3.5 py-3 text-base font-normal text-[#0a0f14] focus:outline-none focus:ring-2 focus:ring-[#16954a]';
const primary =
  'flex items-center justify-center gap-2 rounded-xl bg-[#0a0f14] px-5 py-3 text-sm font-semibold text-white hover:bg-[#184832] disabled:opacity-50';
const textButton = 'text-sm font-semibold text-sage-800 underline underline-offset-4';
export async function request<T>(path: string, body?: Record<string, string>): Promise<T> {
  const r = await fetch('/api/v1/account' + path, {
    method: body ? 'POST' : 'GET',
    headers: { 'Content-Type': 'application/json' },
    cache: 'no-store',
    credentials: 'same-origin',
    body: body ? JSON.stringify(body) : undefined,
  });
  const result = await r.json().catch(() => null);
  if (!r.ok || !result)
    throw new Error(
      r.status === 429
        ? 'Too many attempts. Try again in a minute.'
        : typeof result?.detail === 'string'
          ? result.detail
          : 'Workspace unavailable. Check that the API is running.'
    );
  return result;
}
const message = (error: unknown) => (error instanceof Error ? error.message : 'Please try again.');
const values = (form: HTMLFormElement) => Object.fromEntries(new FormData(form)) as Record<string, string>;
function Input({
  label,
  name,
  type = 'text',
  hint = '',
  optional = false,
  auto = 'off',
  action,
}: {
  label: string;
  name: string;
  type?: string;
  hint?: string;
  optional?: boolean;
  auto?: string;
  action?: ReactNode;
}) {
  const id = useId();
  return (
    <div className="text-sm font-semibold">
      <div className="flex flex-wrap items-baseline justify-between gap-x-3">
        <label htmlFor={id}>{label}</label>
        {action}
      </div>
      <input
        id={id}
        aria-describedby={hint ? id + '-hint' : undefined}
        className={field}
        name={name}
        type={type}
        required={!optional}
        autoComplete={auto}
        minLength={auto === 'new-password' ? 15 : undefined}
        maxLength={name === 'workspace' ? 120 : 256}
      />
      {hint && <span id={id + '-hint'} className="mt-1 block text-xs font-normal text-gray-600">{hint}</span>}
    </div>
  );
}
export function LocalWorkspace({ children }: { children: ReactNode }) {
  const [state, set] = useState<State>();
  const [failure, fail] = useState('');
  useEffect(() => {
    let active = true;
    const refresh = () =>
      void request<State>('')
        .then((data) => {
          if (active) {
            set(data);
            fail('');
          }
        })
        .catch((e) => {
          if (active) {
            set(undefined);
            fail(message(e));
          }
        });
    const expired = () => {
      set({});
    };
    refresh();
    const timer = setInterval(refresh, 60000);
    window.addEventListener('csip-signed-out', expired);
    window.addEventListener('focus', refresh);
    return () => {
      active = false;
      clearInterval(timer);
      window.removeEventListener('csip-signed-out', expired);
      window.removeEventListener('focus', refresh);
    };
  }, []);
  if (!state)
    return (
      <main className="grid min-h-screen place-content-center gap-3 text-center">
        {failure || 'Opening your workspace…'}
        {failure && (
          <button className={textButton} onClick={() => location.reload()}>
            Retry
          </button>
        )}
      </main>
    );
  if (!state.account) return <Entry setup={!!state.setup} />;
  const account = state.account;
  return (
    <GenerationEnabled.Provider value={account.ai}>
      <Workspace.Provider value={{ account, update: set }}>
        <Providers key={account.email}>{children}</Providers>
      </Workspace.Provider>
    </GenerationEnabled.Provider>
  );
}

export function AccountButton() {
  const workspace = useContext(Workspace);
  const trigger = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  if (!workspace) return null;
  return (
    <>
      <button ref={trigger} className="account-trigger" aria-label="Account" aria-haspopup="dialog"
        title="Account" onClick={() => setOpen(true)}>
        <UserRound size={17} />
        <span>Account</span>
      </button>
      {open && <Manage account={workspace.account} close={() => {
        setOpen(false);
        requestAnimationFrame(() => trigger.current?.focus());
      }} />}
    </>
  );
}

const recoveryCommand = 'python start.py --recover-owner';

function PasswordHelp({ close }: { close: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const [copy, setCopy] = useState<'ready' | 'copied' | 'manual'>('ready');
  useEffect(() => {
    const el = dialog.current;
    el?.showModal();
    return () => el?.close();
  }, []);

  async function copyCommand() {
    try {
      await navigator.clipboard.writeText(recoveryCommand);
      setCopy('copied');
    } catch {
      setCopy('manual');
    }
  }

  return (
    <dialog
      ref={dialog}
      aria-labelledby="password-help"
      onCancel={close}
      className="max-h-[92dvh] w-[min(94vw,480px)] overflow-auto rounded-2xl bg-white p-5 text-sm leading-6 text-[#0a0f14] shadow-xl backdrop:bg-black/40 sm:p-7"
    >
      <div className="flex items-center justify-between gap-3">
        <h2 id="password-help" className="text-xl font-semibold tracking-tight">Reset your password</h2>
        <button type="button" aria-label="Close" className="rounded-lg p-2 hover:bg-sage-50" onClick={close}>
          <X size={18} />
        </button>
      </div>
      <p className="mt-2 text-gray-600">
        This workspace doesn’t send reset emails.
      </p>
      <h3 className="mt-5 font-semibold">Workspace owner</h3>
      <p className="mt-1">Open the installation folder on the computer running Content Intelligence.</p>
      <p className="mt-3">On Windows, open <strong>scripts</strong> and double-click <strong className="whitespace-nowrap">reset-password.cmd</strong>.</p>
      <p className="mt-3">Or run this from the installation folder in a terminal.</p>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-sage-200 bg-sage-50 p-2 pl-3">
        <code className="select-all break-words text-[13px]">{recoveryCommand}</code>
        <button type="button" className="flex items-center gap-1.5 rounded-md bg-white px-2.5 py-1 font-semibold text-sage-700 ring-1 ring-sage-200 hover:bg-sage-100" onClick={copyCommand}>
          {copy === 'copied' ? <Check size={15} /> : <Copy size={15} />}
          <span aria-live="polite">{copy === 'copied' ? 'Copied' : 'Copy'}</span>
        </button>
      </div>
      {copy === 'manual' && <p role="status">Select the command above and copy it manually.</p>}
      <p className="mt-3">Enter the owner email, then type your new password twice (15 to 256 characters). The reset signs you out on all devices.</p>
      <h3 className="mt-5 border-t border-sage-200 pt-4 font-semibold">Team member</h3>
      <p className="mt-1">Ask the owner for a new invitation. Then choose <strong>Have an invitation code?</strong> at sign-in.</p>
      <button type="button" className={primary + ' mt-5 w-full'} onClick={close}>Back to sign in</button>
    </dialog>
  );
}

function Entry({ setup }: { setup: boolean }) {
  const [step, go] = useState(0);
  const [join, toggle] = useState(false);
  const [help, setHelp] = useState(false);
  const helpButton = useRef<HTMLButtonElement>(null);
  const [busy, wait] = useState(false);
  const [error, fail] = useState('');
  const action = setup ? 'setup' : join ? 'accept' : 'login';
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    fail('');
    if (setup && step === 0) {
      go(1);
      return;
    }
    const body = values(event.currentTarget);
    wait(true);
    try {
      await request('/session', { ...body, action });
      if (setup) location.replace('/search');
      else location.reload();
    } catch (e) {
      fail(message(e));
      wait(false);
      if (setup) go(0);
    }
  }
  return (
    <main className="grid min-h-[100dvh] grid-rows-[auto_1fr] bg-white text-csip-text md:grid-cols-2 md:grid-rows-1">
      <aside className="flex flex-col items-start border-sage-200 bg-csip-bg px-6 py-5 max-md:border-b md:border-r md:px-[5vw] md:py-10">
        <Scabera />
        <div className="my-auto py-4 md:py-8">
          <h1 className="font-bold leading-[1.02] tracking-[-0.055em] text-[clamp(1.7rem,6.6vw,2.4rem)] md:text-[clamp(2.6rem,5vw,5.25rem)]">
            Content{' '}<span className="md:block">Intelligence<span className="text-[#16a34a]">.</span></span>
          </h1>
          <p className="mt-4 hidden max-w-[25rem] text-[17px] leading-7 text-gray-600 md:block">
            Find pages that already rank in search and decide what to update next.
          </p>
          <div className="mt-7 hidden aspect-[464/284] w-full max-w-[26rem] bg-[url('/review.svg')] bg-contain bg-left bg-no-repeat md:block" aria-hidden="true" />
        </div>
        <div className="hidden items-center gap-2 text-sm text-gray-600 md:flex">
          <LockKeyhole size={15} />
          Self-hosted workspace
        </div>
      </aside>
      <div className="flex items-center justify-center px-6 py-8 sm:px-10">
        <section className="w-full max-w-[390px]">
          {setup && (
            <div className="mb-8 flex items-center gap-3 text-xs font-semibold uppercase tracking-widest">
              <span className="rounded-full bg-[#d7f9e3] px-3 py-1.5">{step + 1} of 2</span> First-time setup
            </div>
          )}
          <h2 className="text-3xl font-semibold tracking-tight">
            {setup
              ? step
                ? 'Name your workspace'
                : 'Create your owner account'
              : join
                ? 'Join your team'
                : 'Welcome back'}
          </h2>
          <p className="mb-6 mt-2 text-sm leading-6 text-[#4b5563]">
            {setup
              ? step
                ? 'We’ll create your first project. You can connect accounts later.'
                : 'Copy the code from .csip/setup-code in your installation folder. Only the first owner needs it.'
              : join
                ? 'Use the email and invitation code from your workspace owner.'
                : 'Sign in to your workspace.'}
          </p>
          <form onSubmit={submit} className="space-y-4">
            <div hidden={setup && step === 1} className="space-y-4">
              {(join || setup) && (
                <Input
                  name="code"
                  type="password"
                  auto="one-time-code"
                  label={setup ? 'Setup code' : 'Invitation code'}
                />
              )}
              <Input name="email" type="email" label="Email" auto="username" />
              <Input
                name="password"
                type="password"
                label="Password"
                action={action === 'login' && (
                  <button
                    ref={helpButton}
                    type="button"
                    aria-haspopup="dialog"
                    disabled={busy}
                    className="font-medium text-sage-600 underline-offset-4 hover:underline"
                    onClick={(event) => {
                      const password = event.currentTarget.form?.elements.namedItem('password');
                      if (password instanceof HTMLInputElement) password.value = '';
                      fail('');
                      setHelp(true);
                    }}
                  >
                    Forgot password?
                  </button>
                )}
                auto={join || setup ? 'new-password' : 'current-password'}
                hint={join || setup ? 'Use at least 15 characters. A phrase works well.' : ''}
              />
            </div>
            {setup && step === 1 && (
              <>
                <Input name="workspace" label="Workspace name" hint="For example, My editorial desk" />
                <Input
                  name="site"
                  label="Website (optional)"
                  hint="example.com · Nothing will be crawled automatically."
                  optional
                />
                <div className="flex gap-2 rounded-xl bg-[#edfbf1] p-4 text-sm">
                  <Check size={18} className="shrink-0" />
                  Connect Google Search Console after setup to see your search queries.
                </div>
              </>
            )}
            {error && (
              <p role="alert" className="rounded-xl bg-red-50 p-3 text-sm text-red-800">
                {error}
              </p>
            )}
            <button className={primary + ' w-full'} disabled={busy}>
              {busy
                ? 'Please wait…'
                : setup
                  ? step
                    ? 'Open workspace'
                    : 'Continue'
                  : join
                    ? 'Join workspace'
                    : 'Sign in'}
              <ArrowRight size={17} />
            </button>
          </form>
          {help && action === 'login' && (
            <PasswordHelp close={() => {
              setHelp(false);
              requestAnimationFrame(() => helpButton.current?.focus());
            }} />
          )}
          {setup ? (
            step === 1 && (
              <button className={textButton + ' mt-5'} onClick={() => go(0)}>
                Back to account
              </button>
            )
          ) : (
            <button
              className={textButton + ' mt-5'}
              onClick={() => {
                toggle(!join);
                fail('');
              }}
            >
              {join ? 'Return to sign in' : 'Have an invitation code?'}
            </button>
          )}
          <p className="mt-9 border-t border-sage-200 pt-5 text-[13px] leading-6 text-gray-600">
            For personal use only.{' '}
            <BusinessContact>Business licensing and setup</BusinessContact>
          </p>
        </section>
      </div>
    </main>
  );
}

function Manage({ account, close }: { account: Account; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [error, fail] = useState('');
  const [busy, wait] = useState(false);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => dialog?.close();
  }, []);
  async function logout() {
    wait(true);
    try {
      await request('/logout', {});
      location.replace('/');
    } catch (e) {
      fail(message(e));
      wait(false);
    }
  }
  async function changePassword(body: Record<string, string>) {
    wait(true);
    fail('');
    try {
      await request('/password', body);
      location.replace('/');
    } catch (e) {
      fail(message(e));
      wait(false);
    }
  }
  return (
    <dialog
      aria-label="My account"
      ref={ref}
      onCancel={close}
      className="max-h-[90dvh] w-[min(94vw,530px)] space-y-5 overflow-auto rounded-2xl bg-white p-6 text-[#0a0f14] backdrop:bg-black/40"
    >
      <div className="flex items-center justify-between">
        <h2 className="break-words text-xl font-semibold">{account.workspace}</h2>
        <button aria-label="Close" onClick={close}>
          <X />
        </button>
      </div>
      <p className="break-all text-sm">
        {account.email} · {account.role}
      </p>
      {error && <p role="alert" className="text-sm text-red-800">{error}</p>}
      <details>
        <summary className="cursor-pointer font-semibold">Change password</summary>
        <form
          className="mt-4 space-y-4"
          onSubmit={(e) => {
            e.preventDefault();
            void changePassword(values(e.currentTarget));
          }}
        >
          <Input name="current" label="Current password" type="password" auto="current-password" />
          <Input
            name="password"
            label="New password"
            hint="At least 15 characters"
            type="password"
            auto="new-password"
          />
          <button className={primary} disabled={busy}>
            Save and sign out everywhere
          </button>
        </form>
      </details>
      <div className="flex flex-wrap items-center justify-between gap-4 border-t border-sage-200 pt-4 text-sm">
        <div className="text-xs leading-5">
          <p>Personal use only</p>
          <BusinessContact>Business licensing</BusinessContact>
        </div>
        <button type="button" className="flex items-center gap-2 rounded-lg border px-3 py-2 font-semibold hover:bg-sage-50"
          disabled={busy} onClick={() => void logout()}>
          <LogOut size={15} />Sign out
        </button>
      </div>
    </dialog>
  );
}

export function TeamSettings() {
  const [people, set] = useState<Member[]>([]);
  const [code, save] = useState('');
  const [error, fail] = useState('');
  const [busy, wait] = useState(false);
  const refresh = () => request<Member[]>('/team').then(set);
  useEffect(() => {
    void refresh().catch((e) => fail(message(e)));
  }, []);
  async function send(action: string, body: Record<string, string>) {
    wait(true);
    fail('');
    save('');
    try {
      const result = await request<{ code: string }>('/team', { ...body, action });
      save(result.code || '');
      await refresh();
    } catch (e) {
      fail(message(e));
    } finally {
      wait(false);
    }
  }
  return (
    <section className="ci-panel settings-form">
      <h2>Invite a teammate</h2>
      <p className="settings-note">Sharing a workspace requires written permission from Scabera. <BusinessContact>Request a license</BusinessContact></p>
      <form className="team-invite" onSubmit={(e) => {
        e.preventDefault();
        void send('invite', values(e.currentTarget));
      }}>
        <label>
          Team email
          <input name="email" type="email" required autoComplete="off" maxLength={256} className="ci-control" />
        </label>
        <label>
          Workspace role
          <select name="role" className="ci-control">
            <option value="viewer">Viewer</option>
            <option value="editor">Editor</option>
            <option value="admin">Admin</option>
          </select>
        </label>
        <button className="ci-primary" disabled={busy}>Create invitation</button>
      </form>
      {error && <p role="alert">{error}</p>}
      {code && (
        <div className="team-invitation" role="status">
          Share this code privately. It expires in 24 hours and can be used once.
          <code className="mt-2 block select-all break-all">{code}</code>
        </div>
      )}
      {people.length > 0 && <h3 className="mb-2 mt-6">Workspace access</h3>}
      {people.map((p) => (
        <div key={p.email} className="team-member">
          <div className="min-w-0 flex-1">
            <span className="font-medium">{p.email}</span>
            <p className="settings-note capitalize">{p.role} · {p.state}</p>
          </div>
          {p.state !== 'Inactive' && (
            <button
              disabled={busy}
              className="ci-secondary"
              onClick={() => {
                if (confirm('Disable this person’s access and end their sessions?'))
                  void send('disable', { email: p.email });
              }}
            >
              Disable
            </button>
          )}
        </div>
      ))}
    </section>
  );
}
