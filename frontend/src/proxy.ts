import { NextResponse, type NextRequest } from "next/server";

// Content-Security-Policy with a fresh nonce on every page request, following
// the Next.js guide (node_modules/next/dist/docs/01-app/02-guides/content-security-policy.md).
// Next reads the nonce from this header while rendering and stamps it on its
// own scripts and styles, so pages must render per request (see layout.tsx).
export function proxy(request: NextRequest) {
  const nonce = Buffer.from(crypto.randomUUID()).toString("base64");
  const dev = process.env.NODE_ENV === "development";
  const policy = [
    "default-src 'self'",
    // 'strict-dynamic' lets the nonced Next scripts load their own chunks.
    `script-src 'self' 'nonce-${nonce}' 'strict-dynamic'${dev ? " 'unsafe-eval'" : ""}`,
    // `next dev` injects its CSS as un-nonced <style> tags, so dev needs
    // 'unsafe-inline' (a nonce would make browsers ignore it).
    dev ? "style-src 'self' 'unsafe-inline'" : `style-src 'self' 'nonce-${nonce}'`,
    // A nonce cannot cover style="" attributes, which the pages use.
    "style-src-attr 'unsafe-inline'",
    "font-src 'self'",
    "img-src 'self' data: blob:",
    // Hot reload talks over a websocket in `next dev`.
    `connect-src 'self'${dev ? " ws:" : ""}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");

  const headers = new Headers(request.headers);
  headers.set("x-nonce", nonce);
  headers.set("Content-Security-Policy", policy);
  const response = NextResponse.next({ request: { headers } });
  response.headers.set("Content-Security-Policy", policy);
  return response;
}

export const config = {
  matcher: [
    {
      // Pages only: API routes return JSON, and static files need no policy.
      source: "/((?!api|_next/static|_next/image|favicon.ico).*)",
      missing: [
        { type: "header", key: "next-router-prefetch" },
        { type: "header", key: "purpose", value: "prefetch" },
      ],
    },
  ],
};
