import { clerkMiddleware } from '@clerk/nextjs/server';
import { NextResponse, type NextRequest } from 'next/server';

const PUBLIC_ROUTE_PREFIXES = ['/sign-in', '/sign-up', '/__clerk', '/_next'];

function isPublicRoute(pathname: string) {
  return pathname === '/favicon.ico' || PUBLIC_ROUTE_PREFIXES.some((prefix) => pathname.startsWith(prefix));
}

const clerkAuthMiddleware = clerkMiddleware(async (auth, req) => {
  if (!isPublicRoute(req.nextUrl.pathname)) {
    await auth.protect();
  }
});

function localBypassMiddleware(req: NextRequest) {
  const requestHeaders = new Headers(req.headers);
  requestHeaders.set('x-clerk-auth-status', 'signed-out');
  requestHeaders.set('x-clerk-auth-token', '');
  requestHeaders.set('x-clerk-auth-signature', '');
  requestHeaders.set('x-clerk-auth-message', '');
  requestHeaders.set('x-clerk-auth-reason', 'local-bypass');
  requestHeaders.set('x-clerk-clerk-url', req.url);

  return NextResponse.next({
    request: {
      headers: requestHeaders,
    },
  });
}

const localPreview = process.env.NODE_ENV === 'development' &&
  process.env.CSIP_BYPASS_CLERK_MIDDLEWARE === 'true';

function localWorkspace(req: NextRequest) {
  if (req.nextUrl.pathname.startsWith('/sign-in') || req.nextUrl.pathname.startsWith('/sign-up')) {
    return NextResponse.redirect(new URL('/',req.url));
  }
  // Protected data only comes from FastAPI, which validates the session on every request.
  return NextResponse.next();
}
export default process.env.NEXT_PUBLIC_CSIP_AUTH === 'local'
  ? localWorkspace : localPreview ? localBypassMiddleware : clerkAuthMiddleware;

export const config = {
  matcher: [
    '/((?!api/v1|api/health|_next|[^?]*\\.(?:html?|css|js(?!on)|jpe?g|webp|png|gif|svg|ttf|woff2?|ico|csv|docx?|xlsx?|zip|webmanifest)).*)',
    '/__clerk/:path*',
  ],
};
