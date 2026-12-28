// Isolate the browser fixtures from Clerk, runtime env files and API rewrites.
// Only dashboard components are copied. Each test supplies its own API responses.
import { cpSync, mkdtempSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const dir = mkdtempSync(join(process.cwd(), '.test-site-'));
for (const name of ['public', 'app/(dashboard)', 'app/globals.css', 'app/poppins.css', 'components', 'lib',
  'tsconfig.json', 'tailwind.config.ts', 'postcss.config.js', 'package.json']) {
  cpSync(name, join(dir, name), {recursive: true});
}
writeFileSync(join(dir, 'app/layout.tsx'), `
import './poppins.css';
import './globals.css';
import { LocalWorkspace } from '@/components/LocalWorkspace';
export default function Layout({ children }: { children: React.ReactNode }) {
  return <html lang="en"><body><LocalWorkspace>{children}</LocalWorkspace></body></html>;
}`);
writeFileSync(join(dir, 'next.config.mjs'), 'export default { devIndicators: false }');
const server = spawn(process.execPath, [require.resolve('next/dist/bin/next'), 'dev',
  '--hostname', '127.0.0.1', '--port', process.env.PLAYWRIGHT_PORT || '3100'],
  {cwd: dir, stdio: 'inherit', env: {...process.env, NEXT_PUBLIC_CSIP_AUTH: 'local', NEXT_PUBLIC_API_URL: '', NEXT_TELEMETRY_DISABLED: '1'}});
server.on('exit', code => process.exit(code ?? 1));
for (const signal of ['SIGINT','SIGTERM']) process.on(signal, () => server.kill(signal));
