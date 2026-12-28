import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const frontendRoot = resolve(dirname(fileURLToPath(import.meta.url)), '..');

function readFrontendFile(path: string): string {
  return readFileSync(resolve(frontendRoot, path), 'utf8');
}

describe('Clerk App Router setup', () => {
  it('uses Clerk proxy middleware with the auto-proxy matcher', () => {
    const source = readFrontendFile('proxy.ts');

    expect(source).toContain("import { clerkMiddleware } from '@clerk/nextjs/server'");
    expect(source).toContain('const clerkAuthMiddleware = clerkMiddleware(');
    expect(source).toContain("process.env.CSIP_BYPASS_CLERK_MIDDLEWARE === 'true'");
    expect(source).toContain('localBypassMiddleware : clerkAuthMiddleware');
    expect(source).toContain("requestHeaders.set('x-clerk-auth-status', 'signed-out')");
    expect(source).toContain("const PUBLIC_ROUTE_PREFIXES = ['/sign-in', '/sign-up', '/__clerk', '/_next']");
    expect(source).toContain('isPublicRoute(req.nextUrl.pathname)');
    expect(source).toContain("await auth.protect()");
    expect(source).toContain('api/v1|api/health');
    expect(source).toContain("'/__clerk/:path*'");
    expect(source).toContain("'/_next'");
    expect(source).not.toContain("'/(api|trpc)(.*)'");
    expect(source).not.toContain('authMiddleware');
  });

  it('keeps a Next 15 middleware bridge to the Clerk proxy setup', () => {
    const source = readFrontendFile('middleware.ts');

    expect(source).toContain("export { default } from './proxy'");
    expect(source).toContain("'/__clerk/:path*'");
    expect(source).not.toContain('authMiddleware');
  });

  it('wraps App Router content in ClerkProvider inside the body', () => {
    const source = readFrontendFile('app/layout.tsx');
    const bodyIndex = source.indexOf('<body');
    const providerIndex = source.indexOf('<ClerkProvider>');

    expect(source).toContain(
      "import { ClerkProvider, SignInButton, SignUpButton, Show, UserButton } from '@clerk/nextjs'"
    );
    expect(bodyIndex).toBeGreaterThan(-1);
    expect(providerIndex).toBeGreaterThan(bodyIndex);
    expect(source).toContain('<Show when="signed-out">');
    expect(source).toContain('<Show when="signed-in">');
    expect(source).toContain('<UserButton />');
    expect(source).not.toContain('SignedIn');
    expect(source).not.toContain('SignedOut');
  });

  it('uses App Router Clerk pages without Pages Router fallbacks', () => {
    const signIn = readFrontendFile('app/sign-in/[[...sign-in]]/page.tsx');
    const signUp = readFrontendFile('app/sign-up/[[...sign-up]]/page.tsx');

    expect(signIn).toContain("import { SignIn } from '@clerk/nextjs'");
    expect(signUp).toContain("import { SignUp } from '@clerk/nextjs'");
    expect(signIn).not.toContain("import('@clerk/nextjs')");
    expect(signUp).not.toContain("import('@clerk/nextjs')");
  });
});
